from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("emrfire_fhir_store", "0010_outbox_retry_guards")]

    operations = [
        migrations.RenameIndex(
            model_name="fhirrelationshipindex",
            old_name="ehrfire_relationship_target_idx",
            new_name="ehrfire_rel_target_idx",
        ),
    ]
