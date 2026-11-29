from django.apps import AppConfig


class R5ModelsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "ehrfire_fhir_r5.orm"
    label = "ehrfire_r5_models"
