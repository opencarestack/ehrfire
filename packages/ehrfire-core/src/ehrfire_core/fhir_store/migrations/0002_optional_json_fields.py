from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("emrfire_fhir_store", "0001_initial")]
    operations = [
        migrations.AlterField(
            model_name="fhirresourceversion",
            name="profiles",
            field=models.JSONField(default=list, blank=True),
        ),
        migrations.AlterField(
            model_name="fhirresourceversion",
            name="payload",
            field=models.JSONField(null=True, blank=True),
        ),
    ]
