"""Additive PostgreSQL guards; no data rewrites or retained-data attestation.

Not a sandbox for table owners, superusers, disabled triggers or TRUNCATE.
Runtime/migration role separation remains an operator acceptance gate.
"""

from django.db import migrations

APPEND_ONLY = (
    "fhirresourceversion",
    "fhirauditevent",
    "fhiridempotencyrecord",
    "fhirreferenceindex",
    "fhireventreceipt",
)

SQL = """
CREATE FUNCTION ehrfire_reject_evidence_change() RETURNS trigger
LANGUAGE plpgsql AS $$ BEGIN
  RAISE EXCEPTION 'EHRFire evidence is append-only' USING ERRCODE = '23514';
END $$;

CREATE FUNCTION ehrfire_guard_version_insert() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE current_number bigint;
BEGIN
  SELECT current_version INTO current_number
    FROM emrfire_fhir_store_fhirresource WHERE id = NEW.resource_id FOR UPDATE;
  IF current_number IS NULL OR NEW.version <> current_number + 1
     OR NEW.record_hash = '' OR NEW.envelope = '{}'::jsonb
     OR NEW.provenance->>'resourceType' IS DISTINCT FROM 'Provenance' THEN
    RAISE EXCEPTION 'Invalid EHRFire version append' USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER ehrfire_version_insert BEFORE INSERT
ON emrfire_fhir_store_fhirresourceversion
FOR EACH ROW EXECUTE FUNCTION ehrfire_guard_version_insert();

CREATE FUNCTION ehrfire_guard_resource_pointer() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE tombstone boolean;
BEGIN
  IF (NEW.id, NEW.tenant_id, NEW.resource_type, NEW.logical_id, NEW.created_at)
     IS DISTINCT FROM (OLD.id, OLD.tenant_id, OLD.resource_type, OLD.logical_id, OLD.created_at)
     OR NEW.current_version NOT IN (OLD.current_version, OLD.current_version + 1) THEN
    RAISE EXCEPTION 'Invalid EHRFire identity change' USING ERRCODE = '23514';
  END IF;
  IF NEW.current_version = OLD.current_version THEN
    IF NEW.deleted_at IS DISTINCT FROM OLD.deleted_at THEN
      RAISE EXCEPTION 'Invalid EHRFire deletion change' USING ERRCODE = '23514';
    END IF;
  ELSE
    SELECT is_deleted INTO tombstone FROM emrfire_fhir_store_fhirresourceversion
      WHERE resource_id = NEW.id AND version = NEW.current_version;
    IF tombstone IS NULL OR tombstone <> (NEW.deleted_at IS NOT NULL)
       OR OLD.deleted_at IS NOT NULL THEN
      RAISE EXCEPTION 'Invalid EHRFire version pointer' USING ERRCODE = '23514';
    END IF;
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER ehrfire_resource_pointer BEFORE UPDATE
ON emrfire_fhir_store_fhirresource
FOR EACH ROW EXECUTE FUNCTION ehrfire_guard_resource_pointer();

CREATE FUNCTION ehrfire_guard_outbox_identity() RETURNS trigger
LANGUAGE plpgsql AS $$ BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'EHRFire outbox cannot be deleted' USING ERRCODE = '23514';
  END IF;
  IF (to_jsonb(NEW) - ARRAY['attempts','last_error','published_at','lease_token',
      'lease_until','next_attempt_at','dead_lettered_at']) IS DISTINCT FROM
     (to_jsonb(OLD) - ARRAY['attempts','last_error','published_at','lease_token',
      'lease_until','next_attempt_at','dead_lettered_at']) THEN
    RAISE EXCEPTION 'EHRFire event identity is immutable' USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER ehrfire_outbox_identity BEFORE UPDATE OR DELETE
ON emrfire_fhir_store_fhiroutboxevent
FOR EACH ROW EXECUTE FUNCTION ehrfire_guard_outbox_identity();

CREATE FUNCTION ehrfire_require_mutation_evidence() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE kind text;
BEGIN
  kind := CASE WHEN NEW.is_deleted THEN 'delete' WHEN NEW.version = 1 THEN 'create' ELSE 'update' END;
  IF NOT EXISTS (
    SELECT 1 FROM emrfire_fhir_store_fhirresource r
    JOIN emrfire_fhir_store_fhiroutboxevent o ON o.resource_id = r.id
    JOIN emrfire_fhir_store_fhirauditevent a ON a.version_id = NEW.id
    WHERE r.id = NEW.resource_id AND r.current_version >= NEW.version
      AND o.version_id = NEW.id AND o.tenant_id = r.tenant_id AND o.event_type = kind
      AND a.tenant_id = r.tenant_id AND a.action = kind AND a.record_hash <> ''
  ) THEN
    RAISE EXCEPTION 'Incomplete EHRFire mutation evidence' USING ERRCODE = '23514';
  END IF;
  RETURN NULL;
END $$;

CREATE CONSTRAINT TRIGGER ehrfire_mutation_evidence
AFTER INSERT ON emrfire_fhir_store_fhirresourceversion
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION ehrfire_require_mutation_evidence();
"""


def forwards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(SQL)
    for table in APPEND_ONLY:
        schema_editor.execute(
            f"CREATE TRIGGER ehrfire_immutable BEFORE UPDATE OR DELETE ON "
            f"emrfire_fhir_store_{table} FOR EACH ROW "
            "EXECUTE FUNCTION ehrfire_reject_evidence_change();"
        )


def backwards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for table in APPEND_ONLY:
        schema_editor.execute(f"DROP TRIGGER ehrfire_immutable ON emrfire_fhir_store_{table};")
    for table, trigger in (
        ("fhirresourceversion", "ehrfire_version_insert"),
        ("fhirresourceversion", "ehrfire_mutation_evidence"),
        ("fhirresource", "ehrfire_resource_pointer"),
        ("fhiroutboxevent", "ehrfire_outbox_identity"),
    ):
        schema_editor.execute(f"DROP TRIGGER {trigger} ON emrfire_fhir_store_{table};")
    for function in (
        "ehrfire_require_mutation_evidence",
        "ehrfire_guard_outbox_identity",
        "ehrfire_guard_resource_pointer",
        "ehrfire_guard_version_insert",
        "ehrfire_reject_evidence_change",
    ):
        schema_editor.execute(f"DROP FUNCTION {function}();")


class Migration(migrations.Migration):
    dependencies = [("emrfire_fhir_store", "0003_kernel_evidence_and_delivery")]
    operations = [migrations.RunPython(forwards, backwards)]
