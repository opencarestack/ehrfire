from django.apps import AppConfig


class R5ProjectionConfig(AppConfig):
    name = "ehrfire_fhir_r5.generated"
    label = "ehrfire_r5_projection"
    default_auto_field = "django.db.models.BigAutoField"
    verbose_name = "Experimental R5 projections (not a clinical chart)"
