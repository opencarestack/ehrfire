from django.apps import AppConfig


class TenancyConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "ehrfire_core.tenancy"
    label = "emrfire_tenancy"
    verbose_name = "EHRFire tenancy"
