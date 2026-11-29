from django.apps import AppConfig


class FhirStoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "ehrfire_core.fhir_store"
    label = "emrfire_fhir_store"
    verbose_name = "EHRFire FHIR R5 store"

    def ready(self) -> None:
        from ehrfire_core.authorization.enforcement import load_backend

        load_backend()  # A misconfigured backend must fail startup, never allow data.
