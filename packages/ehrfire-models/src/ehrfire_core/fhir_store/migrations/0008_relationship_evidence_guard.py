"""Extend PostgreSQL append-only protection without rewriting retained rows."""

from django.db import migrations


def forwards(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(
            "CREATE TRIGGER ehrfire_immutable BEFORE UPDATE OR DELETE ON "
            "emrfire_fhir_store_fhirrelationshipindex FOR EACH ROW "
            "EXECUTE FUNCTION ehrfire_reject_evidence_change()"
        )


def backwards(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(
            "DROP TRIGGER ehrfire_immutable ON emrfire_fhir_store_fhirrelationshipindex"
        )


class Migration(migrations.Migration):
    dependencies = [("emrfire_fhir_store", "0007_native_relationship_assertions")]
    operations = [migrations.RunPython(forwards, backwards)]
