"""Add retry-evidence guards; never invent receipts for historical retries."""

from django.db import migrations

SQL = """
CREATE TRIGGER ehrfire_immutable BEFORE UPDATE OR DELETE
ON emrfire_fhir_store_fhiroutboxretryreceipt
FOR EACH ROW EXECUTE FUNCTION ehrfire_reject_evidence_change();

CREATE FUNCTION ehrfire_guard_outbox_retry() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.dead_lettered_at IS NOT NULL AND NEW.dead_lettered_at IS NULL THEN
    IF OLD.published_at IS NOT NULL OR NEW.published_at IS NOT NULL
       OR NEW.attempts <> 0 OR NEW.lease_token IS NOT NULL OR NEW.lease_until IS NOT NULL
       OR OLD.lease_token IS NOT NULL OR OLD.lease_until IS NOT NULL
       OR NOT EXISTS (
         SELECT 1 FROM emrfire_fhir_store_fhiroutboxretryreceipt r
         WHERE r.event_id = OLD.id AND r.tenant_id = OLD.tenant_id
           AND r.previous_dead_lettered_at = OLD.dead_lettered_at
           AND r.previous_attempts = OLD.attempts
       ) THEN
      RAISE EXCEPTION 'EHRFire retry requires matching operator evidence'
        USING ERRCODE = '23514';
    END IF;
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER ehrfire_outbox_retry BEFORE UPDATE
ON emrfire_fhir_store_fhiroutboxevent
FOR EACH ROW EXECUTE FUNCTION ehrfire_guard_outbox_retry();
"""


def forwards(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(SQL)


def backwards(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(
            "DROP TRIGGER ehrfire_outbox_retry ON emrfire_fhir_store_fhiroutboxevent;"
            "DROP FUNCTION ehrfire_guard_outbox_retry();"
            "DROP TRIGGER ehrfire_immutable ON emrfire_fhir_store_fhiroutboxretryreceipt;"
        )


class Migration(migrations.Migration):
    dependencies = [("emrfire_fhir_store", "0009_outbox_retry_receipt")]
    operations = [migrations.RunPython(forwards, backwards)]
