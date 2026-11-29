import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from ehrfire_fhir_r5 import content_hash


@pytest.mark.django_db(transaction=True)
def test_source_rename_and_optional_field_upgrade_preserve_history():
    executor = MigrationExecutor(connection)
    latest = executor.loader.graph.leaf_nodes()
    initial = [("emrfire_fhir_store", "0001_initial")]
    executor.migrate(initial)
    try:
        state = executor.loader.project_state(initial).apps
        tenant = state.get_model("emrfire_tenancy", "Tenant").objects.create(
            slug="upgrade", name="Synthetic"
        )
        resource = state.get_model("emrfire_fhir_store", "FhirResource").objects.create(
            tenant=tenant,
            resource_type="Patient",
            logical_id="synthetic-upgrade",
            current_version=1,
        )
        payload = {"resourceType": "Patient", "id": "synthetic-upgrade", "active": True}
        version = state.get_model("emrfire_fhir_store", "FhirResourceVersion").objects.create(
            resource=resource,
            version=1,
            payload=payload,
            content_hash=content_hash(payload),
            profiles=[],
        )
        executor = MigrationExecutor(connection)
        executor.migrate(latest)
        model = executor.loader.project_state(latest).apps.get_model(
            "emrfire_fhir_store", "FhirResourceVersion"
        )
        retained = model.objects.get(pk=version.pk)
        assert retained.payload == payload
        assert retained.content_hash == content_hash(payload)
        assert retained.resource_id == resource.pk
        assert retained.version == 1
        assert retained.profiles == []
        assert retained.envelope == {}  # No invented authority/retention decisions.
        assert retained.provenance == {}
        assert retained.record_hash == ""
        assert retained.previous_hash == ""
    finally:
        MigrationExecutor(connection).migrate(latest)
