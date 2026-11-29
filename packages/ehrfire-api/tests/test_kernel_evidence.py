"""Synthetic kernel evidence. SQLite diagnostics are not PostgreSQL acceptance."""

from dataclasses import replace
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.db import DatabaseError, connection, transaction
from ehrfire_core.authorization import Action, AuthorizationRequest, Principal, QueryConstraint
from ehrfire_core.authorization.enforcement import AccessDenied
from ehrfire_core.authorization.scope import current_scope
from ehrfire_core.fhir_store import services
from ehrfire_core.fhir_store.integrity import (
    IntegrityFailure,
    verify_audit_chain,
    verify_version,
    version_digest,
)
from ehrfire_core.fhir_store.models import (
    FhirAuditEvent,
    FhirIdempotencyRecord,
    FhirOutboxEvent,
    FhirReferenceIndex,
    FhirResource,
    FhirResourceVersion,
    FhirSearchString,
    FhirSearchToken,
)
from ehrfire_core.fhir_store.services import ResourceConflict, UnsupportedSearch
from ehrfire_core.tenancy.models import Tenant, TenantMembership
from ehrfire_fhir_r5.registry import InvalidFHIRResource
from fhir.resources.auditevent import AuditEvent
from fhir.resources.provenance import Provenance
from synthetic_backend import SyntheticBackend

pytestmark = pytest.mark.django_db


@pytest.fixture
def kernel(settings):
    settings.EHRFIRE_AUTHORIZATION_BACKEND = "synthetic_backend.SyntheticBackend"
    user = get_user_model().objects.create_user(username="m04-synthetic")
    tenant = Tenant.objects.create(slug="m04-synthetic", name="Synthetic")
    TenantMembership.objects.create(user=user, tenant=tenant, role="clinician")

    class Kernel:
        def auth(self, action, kind="Patient", logical_id="patient", version=None):
            return AuthorizationRequest(
                Principal(str(user.pk)), tenant.pk, action, kind, logical_id, version
            )

        def create(self, payload=None, key=None):
            payload = payload or {"resourceType": "Patient", "id": "patient"}
            return services.create_resource(
                tenant=tenant,
                resource_type=payload["resourceType"],
                payload=payload,
                idempotency_key=key or "synthetic-" + payload["id"],
                authorization=self.auth(Action.CREATE, payload["resourceType"], payload["id"]),
            ).version

        def read(self, kind="Patient", logical_id="patient"):
            return services.read_resource(
                tenant=tenant,
                resource_type=kind,
                logical_id=logical_id,
                authorization=self.auth(Action.READ, kind, logical_id),
            )

        def update(self, payload, expected=1):
            return services.update_resource(
                tenant=tenant,
                resource_type=payload["resourceType"],
                logical_id=payload["id"],
                payload=payload,
                expected_version=expected,
                authorization=self.auth(Action.UPDATE, payload["resourceType"], payload["id"]),
            )

        def delete(self, kind="Patient", logical_id="patient", expected=1):
            return services.delete_resource(
                tenant=tenant,
                resource_type=kind,
                logical_id=logical_id,
                expected_version=expected,
                authorization=self.auth(Action.DELETE, kind, logical_id),
            )

    instance = Kernel()
    instance.tenant = tenant
    return instance


def observation(subject="Patient/patient"):
    return {
        "resourceType": "Observation",
        "id": "observation",
        "status": "final",
        "code": {"text": "Synthetic observation"},
        "subject": {"reference": subject},
    }


def test_lifecycle_metadata_provenance_and_audit_chain(kernel):
    first = kernel.create()
    second = kernel.update({**first.payload, "active": False})
    third = kernel.delete(expected=2)
    for version, operation in zip(
        (first, second, third), ("create", "update", "delete"), strict=True
    ):
        verify_version(version)
        Provenance.model_validate(version.provenance)
        assert version.envelope["operation"] == operation
        assert version.envelope["fhir_release"] == "5.0.0"
        assert version.envelope["jurisdiction"] is None
        assert version.envelope["custodian"] is None
        assert version.envelope["authority"]["status"] == "unassessed"
        assert version.envelope["retention"]["disposal_enabled"] is False
        assert version.envelope["policy"]["policy_version"] == "synthetic-test/1"
        assert version.envelope["projection"] == "not-activated"
    assert third.payload is None
    assert third.envelope["subject"] is None
    assert second.previous_hash == first.record_hash
    assert third.previous_hash == second.record_hash
    assert FhirResourceVersion.objects.get(pk=first.pk).payload == first.payload
    assert third.provenance["entity"][0]["role"] == "removal"
    head = verify_audit_chain(kernel.tenant.pk)
    assert head[0] == 3
    assert verify_audit_chain(kernel.tenant.pk, checkpoint=head) == head
    with pytest.raises(IntegrityFailure):
        verify_audit_chain(kernel.tenant.pk, checkpoint=(4, "0" * 64))
    for event in FhirAuditEvent.objects.all():
        AuditEvent.model_validate(event.fhir)
        assert "query" not in str(event.fhir)
        assert "patient" not in str(event.fhir)
    with pytest.raises(AccessDenied):
        current_scope()  # No policy context survives the transaction.


def test_no_restore_or_unverified_provenance(kernel):
    first = kernel.create()
    kernel.delete()
    with pytest.raises(services.ResourceNotFound):
        kernel.update(first.payload, expected=2)
    with pytest.raises(InvalidFHIRResource, match="provenance"):
        services.create_resource(
            tenant=kernel.tenant,
            resource_type="Patient",
            payload={"resourceType": "Patient", "id": "new"},
            idempotency_key="synthetic-provenance",
            provenance_reference="Provenance/forged",
            authorization=kernel.auth(Action.CREATE, logical_id="new"),
        )


@pytest.mark.parametrize(
    "step",
    [
        "ehrfire_core.fhir_store.integrity.metadata",
        "ehrfire_core.fhir_store.integrity.provenance",
        "ehrfire_core.fhir_store.services.index_references",
        "ehrfire_core.fhir_store.services._index_version",
        "ehrfire_core.fhir_store.services.FhirSearchString.objects.create",
        "ehrfire_core.fhir_store.services.record_audit_event",
        "ehrfire_core.fhir_store.services._record_outbox_event",
        "ehrfire_core.fhir_store.services.FhirIdempotencyRecord.objects.create",
    ],
)
def test_each_new_create_step_rolls_back_all_effects(kernel, step):
    with patch(step, side_effect=RuntimeError("injected")), pytest.raises(RuntimeError):
        kernel.create(
            {
                "resourceType": "Patient",
                "id": "patient",
                "identifier": [{"value": "SYNTHETIC"}],
                "name": [{"family": "Synthetic"}],
                "link": [{"other": {"reference": "Patient/patient"}, "type": "seealso"}],
            }
        )
    for model in (
        FhirResource,
        FhirResourceVersion,
        FhirAuditEvent,
        FhirReferenceIndex,
        FhirOutboxEvent,
        FhirIdempotencyRecord,
        FhirSearchToken,
        FhirSearchString,
    ):
        assert model.objects.count() == 0
    with pytest.raises(AccessDenied):
        current_scope()


@pytest.mark.parametrize("operation", ["update", "delete"])
@pytest.mark.parametrize("step", ["seal_version", "record_audit_event", "_record_outbox_event"])
def test_update_delete_faults_preserve_prior_state(kernel, operation, step):
    first = kernel.create()
    with (
        patch(f"ehrfire_core.fhir_store.services.{step}", side_effect=RuntimeError),
        pytest.raises(RuntimeError),
    ):
        if operation == "delete":
            kernel.delete()
        else:
            kernel.update({**first.payload, "active": False})
    first.resource.refresh_from_db()
    assert first.resource.current_version == 1
    assert first.resource.deleted_at is None
    assert FhirResourceVersion.objects.count() == FhirOutboxEvent.objects.count() == 1
    assert FhirAuditEvent.objects.count() == 1


def test_enabling_retired_projections_rejects_mutations(kernel, settings):
    settings.EHRFIRE_PROJECTIONS_ENABLED = True
    with pytest.raises(ImproperlyConfigured, match="retired"):
        kernel.create()
    assert not FhirResource.objects.exists()


def test_retired_projection_bindings_still_fail_integrity_verification(kernel):
    version = kernel.create()
    version.envelope["projection"] = {"id": "synthetic", "source_version": str(version.pk)}
    version.record_hash = version_digest(version)
    with pytest.raises(IntegrityFailure):
        verify_version(version)


def test_path_version_index_hidden_targets_and_revoke(kernel):
    patient = kernel.create()
    source = kernel.create(observation())
    row = FhirReferenceIndex.objects.get(version=source)
    assert row.source_path == "Observation.subject"
    assert row.original == {"reference": "Patient/patient"}
    assert row.resolved_version_id == patient.pk
    assert row.resolution == "resolved-at-write"
    kernel.update({**patient.payload, "active": False})
    row.refresh_from_db()
    assert row.resolved_version_id == patient.pk  # Historical evidence doesn't drift.
    with pytest.raises(ResourceConflict):
        kernel.delete(expected=2)
    kernel.delete("Observation", "observation")
    kernel.delete(expected=2)


def test_hidden_and_revoked_reference_permissions_fail_before_commit(kernel):
    kernel.create()
    original = SyntheticBackend.evaluate

    def evaluate(self, request):
        decision = original(self, request)
        if request.resource_type == "Patient":
            return replace(decision, constraint=QueryConstraint(request.tenant_id, "Patient", ()))
        return decision

    with patch.object(SyntheticBackend, "evaluate", evaluate), pytest.raises(AccessDenied):
        kernel.create(observation())
    assert FhirResourceVersion.objects.count() == 1
    with (
        patch.object(SyntheticBackend, "is_current", side_effect=[True, True, True, False]),
        pytest.raises(AccessDenied),
    ):
        kernel.create(observation())
    assert FhirResourceVersion.objects.count() == 1
    assert FhirReferenceIndex.objects.count() == 0


def test_contained_logical_and_versioned_references(kernel):
    patient = kernel.create()
    source = kernel.create(observation("Patient/patient/_history/1"))
    assert source.references.get().target_version == "1"
    assert source.references.get().resolved_version_id == patient.pk
    contained = {
        "resourceType": "Patient",
        "id": "other",
        "contained": [{"resourceType": "Patient", "id": "inside"}],
        "link": [{"other": {"reference": "#inside"}, "type": "seealso"}],
    }
    version = kernel.create(contained)
    assert version.references.get().resolution == "contained"
    version = kernel.create(
        {
            "resourceType": "Patient",
            "id": "logical",
            "managingOrganization": {
                "identifier": {"system": "urn:synthetic", "value": "synthetic-org"}
            },
        }
    )
    assert version.references.get().resolution == "unresolved"
    assert version.references.get().resolved_version_id is None


def test_token_semantics_reindex_and_search_restrictions(kernel):
    first = kernel.create(
        {
            "resourceType": "Patient",
            "id": "patient",
            "identifier": [{"system": "urn:synthetic", "value": "ONLY"}, {"value": "BARE"}],
        }
    )

    def search(parameters):
        return services.search_resources(
            tenant=kernel.tenant,
            resource_type="Patient",
            parameters=parameters,
            authorization=kernel.auth(Action.SEARCH, logical_id=None),
        )

    assert search({"identifier": "ONLY"})
    assert not search({"identifier": "|ONLY"})
    assert search({"identifier": "|BARE"})
    FhirSearchToken.objects.filter(version=first).delete()
    assert not search({"identifier": "ONLY"})
    repaired = services.rebuild_search_indexes(
        tenant=kernel.tenant,
        resource_type="Patient",
        logical_id="patient",
        expected_version=1,
        authorization=kernel.auth(Action.UPDATE),
    )
    assert repaired.pk == first.pk
    assert search({"identifier": "ONLY"})
    assert FhirResourceVersion.objects.count() == 1
    assert FhirOutboxEvent.objects.count() == 1  # Reindex isn't a clinical mutation.
    assert FhirAuditEvent.objects.filter(action="reindex").count() == 1
    for query in ({"identifier:exact": "ONLY"}, {"identifier": "ONLY,BARE"}, {"name": "a$b"}):
        with pytest.raises(UnsupportedSearch):
            search(query)
    second = kernel.update({"resourceType": "Patient", "id": "patient"})
    assert second.version == 2
    assert not search({"identifier": "ONLY"})


def test_mutated_evidence_is_detected_without_exporting_content(kernel):
    first = kernel.create()
    first.envelope["jurisdiction"] = "forged"
    with pytest.raises(IntegrityFailure, match=r"^Repository integrity verification failed$"):
        verify_version(first)
    first.refresh_from_db()
    first.payload["active"] = False
    with pytest.raises(IntegrityFailure):
        verify_version(first)


@pytest.mark.parametrize(
    "table",
    [
        "fhirresourceversion",
        "fhirauditevent",
        "fhiridempotencyrecord",
        "fhirreferenceindex",
        "fhiroutboxevent",
    ],
)
def test_postgresql_rejects_raw_evidence_mutation(kernel, table):
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL trigger/role acceptance is unavailable")
    kernel.create()
    kernel.create(observation())
    # Fixed test table identifiers; no caller-controlled SQL.
    sql = f"DELETE FROM emrfire_fhir_store_{table}"  # noqa: S608
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(sql)


@pytest.mark.django_db(transaction=True)
def test_postgresql_requires_outbox_at_commit(kernel):
    if connection.vendor != "postgresql":
        pytest.skip("Deferred evidence constraint requires PostgreSQL")
    with (
        patch("ehrfire_core.fhir_store.services._record_outbox_event"),
        pytest.raises(DatabaseError),
    ):
        kernel.create()
    assert FhirResource.objects.count() == 0
    assert FhirAuditEvent.objects.count() == 0


def test_database_guard_check_never_accepts_sqlite(kernel):
    from django.core.management import call_command
    from django.core.management.base import CommandError

    if connection.vendor == "postgresql":
        pytest.skip("SQLite rejection diagnostic only")
    with pytest.raises(CommandError, match="requires PostgreSQL"):
        call_command("ehrfire_check_database_guards")


def test_reference_inventory_order_is_stable_past_nine_items(kernel):
    kernel.create()
    repeated = {
        "resourceType": "Patient",
        "id": "repeated",
        "link": [{"other": {"reference": "Patient/patient"}, "type": "seealso"} for _ in range(12)],
    }
    version = kernel.create(repeated)
    assert version.references.count() == 12
    verify_version(kernel.read(logical_id="repeated"))


def test_search_rebuild_failure_preserves_previous_indexes(kernel):
    first = kernel.create(
        {"resourceType": "Patient", "id": "patient", "identifier": [{"value": "SYNTHETIC"}]}
    )
    with (
        patch("ehrfire_core.fhir_store.services._index_version", side_effect=RuntimeError),
        pytest.raises(RuntimeError),
    ):
        services.rebuild_search_indexes(
            tenant=kernel.tenant,
            resource_type="Patient",
            logical_id="patient",
            expected_version=1,
            authorization=kernel.auth(Action.UPDATE),
        )
    assert FhirSearchToken.objects.get(version=first).code == "SYNTHETIC"
    assert FhirAuditEvent.objects.count() == 1


def test_reference_index_tampering_is_detected_in_sqlite_diagnostic(kernel):
    if connection.vendor != "sqlite":
        pytest.skip("PostgreSQL guards reject this mutation before read")
    kernel.create()
    version = kernel.create(observation())
    with connection.cursor() as cursor:
        cursor.execute("UPDATE emrfire_fhir_store_fhirreferenceindex SET resolution = 'forged'")
    with pytest.raises(IntegrityFailure):
        kernel.read("Observation", "observation")
    assert FhirAuditEvent.objects.count() == 2
    assert FhirResourceVersion.objects.get(pk=version.pk).record_hash == version.record_hash


def test_direct_model_write_requires_repository_scope(kernel):
    with pytest.raises(AccessDenied):
        FhirResource.objects.create(
            tenant=kernel.tenant, resource_type="Patient", logical_id="bypass"
        )
    first = kernel.create()
    with pytest.raises(AccessDenied):
        first.resource.save()
    with pytest.raises(TypeError, match="authorized repository"):
        FhirResource.objects.filter(pk=first.resource_id).update(current_version=9)
    assert kernel.read().version == 1
