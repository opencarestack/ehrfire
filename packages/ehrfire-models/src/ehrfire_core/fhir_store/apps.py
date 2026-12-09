from django.apps import AppConfig


class FhirStoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "ehrfire_core.fhir_store"
    label = "emrfire_fhir_store"
    verbose_name = "EHRFire FHIR R5 store"

    def ready(self) -> None:
        from ehrfire_fhir_r5.discovery import schema_exclusions

        from ehrfire_core.authorization.enforcement import load_backend

        load_backend()  # A misconfigured backend must fail startup, never allow data.
        schema_exclusions()  # Validate model selectors even when the optional ORM app is disabled.
