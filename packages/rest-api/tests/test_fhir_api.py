from __future__ import annotations

import json

import pytest
from django.contrib.auth import get_user_model
from django.test import override_settings
from ehrfire_core.fhir_store.models import (
    FhirAuditEvent,
    FhirIdempotencyRecord,
    FhirOutboxEvent,
    FhirResource,
    FhirResourceVersion,
)
from ehrfire_core.tenancy.models import Tenant, TenantMembership
from fhir.resources.bundle import Bundle
from fhir.resources.capabilitystatement import CapabilityStatement
from rest_framework.test import APIClient

pytestmark = pytest.mark.django_db
IDEMPOTENCY_HEADER = {"HTTP_IDEMPOTENCY_KEY": "synthetic-create-0001"}


@pytest.fixture(autouse=True)
def explicit_synthetic_backend(settings):
    settings.EHRFIRE_AUTHORIZATION_BACKEND = "synthetic_backend.SyntheticBackend"


def patient(logical_id: str = "synthetic-patient") -> dict[str, object]:
    return {
        "resourceType": "Patient",
        "id": logical_id,
        "active": True,
        "identifier": [{"system": "https://example.invalid/mrn", "value": "SYNTHETIC-001"}],
        "name": [{"family": "Example", "given": ["Synthetic"]}],
    }


@pytest.fixture
def tenant_client() -> tuple[APIClient, Tenant]:
    user = get_user_model().objects.create_user(username="synthetic-clinician")
    tenant = Tenant.objects.create(slug="synthetic-clinic", name="Synthetic Clinic")
    TenantMembership.objects.create(
        user=user,
        tenant=tenant,
        role=TenantMembership.Role.CLINICIAN,
    )
    client = APIClient()
    client.force_login(user)
    client.credentials(HTTP_X_EHRFIRE_TENANT_ID=str(tenant.id))
    return client, tenant


def test_capability_statement_is_public_and_exactly_r5() -> None:
    response = APIClient().get("/fhir/R5/metadata")
    assert response.status_code == 200
    CapabilityStatement.model_validate(response.json())
    assert response.json()["fhirVersion"] == "5.0.0"
    assert {entry["type"] for entry in response.json()["rest"][0]["resource"]} == {
        "Encounter",
        "Observation",
        "Patient",
    }
    assert response.headers["Content-Type"].startswith("application/fhir+json")


@override_settings(EHRFIRE_BRAND_NAME="Synthetic Clinic Record")
def test_capability_statement_supports_white_label_name() -> None:
    response = APIClient().get("/fhir/R5/metadata")
    assert response.status_code == 200
    assert "Synthetic Clinic Record" in response.json()["implementation"]["description"]
    assert response.json()["software"] == {
        "name": "EHRFire",
        "version": "0.1.0",
    }


def test_resource_access_requires_an_active_tenant_membership() -> None:
    response = APIClient().get("/fhir/R5/Patient/synthetic-patient")
    assert response.status_code in {401, 403}
    assert response.json()["resourceType"] == "OperationOutcome"


def test_session_write_requires_csrf() -> None:
    user = get_user_model().objects.create_user(username="csrf-clinician")
    tenant = Tenant.objects.create(slug="csrf-clinic", name="CSRF Clinic")
    TenantMembership.objects.create(
        user=user,
        tenant=tenant,
        role=TenantMembership.Role.CLINICIAN,
    )
    client = APIClient(enforce_csrf_checks=True)
    client.force_login(user)
    client.credentials(HTTP_X_EHRFIRE_TENANT_ID=str(tenant.id))
    response = client.post(
        "/fhir/R5/Patient",
        patient("csrf-denied"),
        format="json",
    )
    assert response.status_code == 403
    assert response.json()["resourceType"] == "OperationOutcome"


def test_fhir_json_media_type_is_accepted(
    tenant_client: tuple[APIClient, Tenant],
) -> None:
    client, _tenant = tenant_client
    response = client.generic(
        "POST",
        "/fhir/R5/Patient",
        json.dumps(patient("fhir-media-type")),
        content_type="application/fhir+json",
        **IDEMPOTENCY_HEADER,
    )
    assert response.status_code == 201
    assert response.headers["Content-Type"].startswith("application/fhir+json")


def test_patient_create_read_search_update_and_history(
    tenant_client: tuple[APIClient, Tenant],
) -> None:
    client, _tenant = tenant_client
    created = client.post("/fhir/R5/Patient", patient(), format="json", **IDEMPOTENCY_HEADER)
    assert created.status_code == 201
    assert created.headers["ETag"] == 'W/"1"'

    read = client.get("/fhir/R5/Patient/synthetic-patient")
    assert read.status_code == 200
    assert {k: v for k, v in read.json().items() if k != "meta"} == patient()
    assert read.json()["meta"]["versionId"] == "1"

    searched = client.post(
        "/fhir/R5/Patient/_search",
        "identifier=https%3A%2F%2Fexample.invalid%2Fmrn%7CSYNTHETIC-001",
        content_type="application/x-www-form-urlencoded",
    )
    assert searched.status_code == 200
    Bundle.model_validate(searched.json())
    assert len(searched.json()["entry"]) == 1
    searched_by_name = client.post(
        "/fhir/R5/Patient/_search", "name=exam", content_type="application/x-www-form-urlencoded"
    )
    assert searched_by_name.status_code == 200
    assert len(searched_by_name.json()["entry"]) == 1

    updated_payload = patient()
    updated_payload["active"] = False
    updated = client.put(
        "/fhir/R5/Patient/synthetic-patient",
        updated_payload,
        format="json",
        HTTP_IF_MATCH='W/"1"',
    )
    assert updated.status_code == 200
    assert updated.headers["ETag"] == 'W/"2"'

    stale = client.put(
        "/fhir/R5/Patient/synthetic-patient",
        patient(),
        format="json",
        HTTP_IF_MATCH='W/"1"',
    )
    assert stale.status_code == 412

    history = client.get("/fhir/R5/Patient/synthetic-patient/_history")
    assert history.status_code == 200
    Bundle.model_validate(history.json())
    assert [entry["resource"]["active"] for entry in history.json()["entry"]] == [
        False,
        True,
    ]
    first_version = client.get("/fhir/R5/Patient/synthetic-patient/_history/1")
    assert first_version.status_code == 200
    assert first_version.json()["active"] is True
    assert set(FhirAuditEvent.objects.values_list("action", flat=True)) == {
        "create",
        "history",
        "read",
        "search",
        "update",
        "vread",
    }


def test_primitive_metadata_and_extensions_round_trip_losslessly(
    tenant_client: tuple[APIClient, Tenant],
) -> None:
    client, _tenant = tenant_client
    resource = patient("lossless-patient")
    resource["birthDate"] = "1980-01-01"
    resource["_birthDate"] = {
        "extension": [
            {
                "url": "https://example.invalid/fhir/StructureDefinition/synthetic-precision",
                "valueCode": "day",
            }
        ]
    }
    resource["extension"] = [
        {
            "url": "https://example.invalid/fhir/StructureDefinition/synthetic-marker",
            "valueBoolean": True,
        }
    ]
    created = client.post(
        "/fhir/R5/Patient",
        resource,
        format="json",
        HTTP_IDEMPOTENCY_KEY="lossless-create-0001",
    )
    assert created.status_code == 201
    assert {k: v for k, v in created.json().items() if k != "meta"} == resource
    assert client.get("/fhir/R5/Patient/lossless-patient").json() == created.json()
    assert client.get("/fhir/R5/Patient/lossless-patient/_history/1").json() == created.json()
    assert FhirResourceVersion.objects.get().payload == resource


def test_resource_versions_are_immutable(
    tenant_client: tuple[APIClient, Tenant],
) -> None:
    client, _tenant = tenant_client
    assert (
        client.post("/fhir/R5/Patient", patient(), format="json", **IDEMPOTENCY_HEADER).status_code
        == 201
    )
    version = FhirResourceVersion.objects.get()
    version.payload = patient("changed")
    with pytest.raises(TypeError, match="append-only"):
        version.save()
    with pytest.raises(TypeError, match="append-only"):
        FhirResourceVersion.objects.all().delete()
    audit_event = FhirAuditEvent.objects.get(action=FhirAuditEvent.Action.CREATE)
    audit_event.action = FhirAuditEvent.Action.READ
    with pytest.raises(TypeError, match="append-only"):
        audit_event.save()
    with pytest.raises(TypeError, match="append-only"):
        FhirAuditEvent.objects.all().delete()
    idempotency = FhirIdempotencyRecord.objects.get()
    idempotency.request_hash = "0" * 64
    with pytest.raises(TypeError, match="append-only"):
        idempotency.save()
    with pytest.raises(TypeError, match="append-only"):
        FhirIdempotencyRecord.objects.all().delete()
    outbox_event = FhirOutboxEvent.objects.get()
    outbox_event.attempts = 1
    outbox_event.save(update_fields=["attempts"])
    outbox_event.refresh_from_db()
    assert outbox_event.attempts == 1
    outbox_event.event_type = FhirOutboxEvent.EventType.UPDATE
    with pytest.raises(TypeError, match="append-only"):
        outbox_event.save()
    with pytest.raises(TypeError, match="cannot be deleted"):
        FhirOutboxEvent.objects.all().delete()


def test_cross_tenant_resource_is_not_disclosed(
    tenant_client: tuple[APIClient, Tenant],
) -> None:
    client, _tenant = tenant_client
    assert (
        client.post("/fhir/R5/Patient", patient(), format="json", **IDEMPOTENCY_HEADER).status_code
        == 201
    )

    other_user = get_user_model().objects.create_user(username="other-clinician")
    other_tenant = Tenant.objects.create(slug="other-clinic", name="Other Clinic")
    TenantMembership.objects.create(
        user=other_user,
        tenant=other_tenant,
        role=TenantMembership.Role.CLINICIAN,
    )
    other_client = APIClient()
    other_client.force_login(other_user)
    other_client.credentials(HTTP_X_EHRFIRE_TENANT_ID=str(other_tenant.id))
    response = other_client.get("/fhir/R5/Patient/synthetic-patient")
    assert response.status_code == 404
    denied_delete = other_client.delete(
        "/fhir/R5/Patient/synthetic-patient",
        HTTP_IF_MATCH='W/"1"',
    )
    assert denied_delete.status_code == 404

    observation = {
        "resourceType": "Observation",
        "id": "cross-tenant-reference",
        "status": "final",
        "code": {"text": "Synthetic observation"},
        "subject": {"reference": "Patient/synthetic-patient"},
    }
    rejected = other_client.post(
        "/fhir/R5/Observation",
        observation,
        format="json",
        HTTP_IDEMPOTENCY_KEY="cross-reference-0001",
    )
    assert rejected.status_code == 400
    assert rejected.json()["resourceType"] == "OperationOutcome"


def test_reviewer_can_read_but_cannot_write() -> None:
    user = get_user_model().objects.create_user(username="synthetic-reviewer")
    tenant = Tenant.objects.create(slug="review-clinic", name="Review Clinic")
    TenantMembership.objects.create(
        user=user,
        tenant=tenant,
        role=TenantMembership.Role.REVIEWER,
    )
    client = APIClient()
    client.force_login(user)
    client.credentials(HTTP_X_EHRFIRE_TENANT_ID=str(tenant.id))
    response = client.post(
        "/fhir/R5/Patient",
        patient("reviewer-write"),
        format="json",
    )
    assert response.status_code == 403
    TenantMembership.objects.create(
        user=user,
        tenant=tenant,
        role=TenantMembership.Role.CLINICIAN,
    )
    allowed = client.post(
        "/fhir/R5/Patient",
        patient("clinician-write"),
        format="json",
        HTTP_IDEMPOTENCY_KEY="clinician-create-0001",
    )
    assert allowed.status_code == 201


def test_create_requires_and_replays_an_idempotency_key(
    tenant_client: tuple[APIClient, Tenant],
) -> None:
    client, _tenant = tenant_client
    missing = client.post("/fhir/R5/Patient", patient(), format="json")
    assert missing.status_code == 400

    created = client.post("/fhir/R5/Patient", patient(), format="json", **IDEMPOTENCY_HEADER)
    replayed = client.post("/fhir/R5/Patient", patient(), format="json", **IDEMPOTENCY_HEADER)
    assert created.status_code == replayed.status_code == 201
    assert created.headers["ETag"] == replayed.headers["ETag"] == 'W/"1"'
    assert created.headers["Location"] == replayed.headers["Location"]
    assert created.headers["Idempotency-Replayed"] == "false"
    assert replayed.headers["Idempotency-Replayed"] == "true"
    assert FhirResource.objects.count() == 1
    assert FhirResourceVersion.objects.count() == 1
    assert FhirAuditEvent.objects.filter(action=FhirAuditEvent.Action.CREATE).count() == 2
    assert FhirOutboxEvent.objects.count() == 1
    record = FhirIdempotencyRecord.objects.get()
    outbox = FhirOutboxEvent.objects.select_related("resource", "version").get()
    assert record.key_hash != IDEMPOTENCY_HEADER["HTTP_IDEMPOTENCY_KEY"]
    assert len(record.key_hash) == len(record.request_hash) == 64
    assert outbox.event_type == FhirOutboxEvent.EventType.CREATE
    assert outbox.resource_id == outbox.version.resource_id
    assert "payload" not in {field.name for field in FhirOutboxEvent._meta.fields}

    conflict = client.post(
        "/fhir/R5/Patient",
        patient("different-patient"),
        format="json",
        **IDEMPOTENCY_HEADER,
    )
    assert conflict.status_code == 409
    assert FhirResource.objects.count() == 1


def test_delete_appends_a_tombstone_and_preserves_history(
    tenant_client: tuple[APIClient, Tenant],
) -> None:
    client, _tenant = tenant_client
    assert (
        client.post("/fhir/R5/Patient", patient(), format="json", **IDEMPOTENCY_HEADER).status_code
        == 201
    )
    missing_precondition = client.delete("/fhir/R5/Patient/synthetic-patient")
    assert missing_precondition.status_code == 400
    assert FhirResourceVersion.objects.count() == 1
    deleted = client.delete(
        "/fhir/R5/Patient/synthetic-patient",
        HTTP_IF_MATCH='W/"1"',
    )
    assert deleted.status_code == 204
    assert deleted.headers["ETag"] == 'W/"2"'

    current = client.get("/fhir/R5/Patient/synthetic-patient")
    assert current.status_code == 410
    assert current.headers["ETag"] == 'W/"2"'
    assert current.json()["issue"][0]["code"] == "deleted"
    assert client.get("/fhir/R5/Patient").json()["entry"] == []
    rejected_reference = client.post(
        "/fhir/R5/Observation",
        {
            "resourceType": "Observation",
            "id": "deleted-subject",
            "status": "final",
            "code": {"text": "Synthetic observation"},
            "subject": {"reference": "Patient/synthetic-patient"},
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="deleted-reference-0001",
    )
    assert rejected_reference.status_code == 400
    assert client.get("/fhir/R5/Patient/synthetic-patient/_history/1").status_code == 200
    tombstone = client.get("/fhir/R5/Patient/synthetic-patient/_history/2")
    assert tombstone.status_code == 410
    stale = client.delete(
        "/fhir/R5/Patient/synthetic-patient",
        HTTP_IF_MATCH='W/"1"',
    )
    assert stale.status_code == 412
    history = client.get("/fhir/R5/Patient/synthetic-patient/_history")
    assert history.status_code == 200
    Bundle.model_validate(history.json())
    assert history.json()["entry"][0]["request"]["method"] == "DELETE"
    assert "resource" not in history.json()["entry"][0]

    repeated = client.delete(
        "/fhir/R5/Patient/synthetic-patient",
        HTTP_IF_MATCH='W/"2"',
    )
    assert repeated.status_code == 204
    assert FhirResourceVersion.objects.count() == 2
    assert FhirOutboxEvent.objects.count() == 2
    assert FhirAuditEvent.objects.filter(action=FhirAuditEvent.Action.DELETE).count() == 2


def test_all_reference_fields_are_tenant_local(
    tenant_client: tuple[APIClient, Tenant],
) -> None:
    client, _tenant = tenant_client
    external_reference = patient("external-reference")
    external_reference["generalPractitioner"] = [
        {"reference": "https://example.invalid/fhir/Practitioner/external"}
    ]
    rejected_external = client.post(
        "/fhir/R5/Patient",
        external_reference,
        format="json",
        HTTP_IDEMPOTENCY_KEY="external-reference-0001",
    )
    assert rejected_external.status_code == 400
    assert "Request validation failed" == rejected_external.json()["issue"][0]["diagnostics"]

    missing_contained = patient("missing-contained")
    missing_contained["managingOrganization"] = {"reference": "#missing"}
    rejected_contained = client.post(
        "/fhir/R5/Patient",
        missing_contained,
        format="json",
        HTTP_IDEMPOTENCY_KEY="contained-reference-0001",
    )
    assert rejected_contained.status_code == 400
    assert rejected_contained.json()["issue"][0]["diagnostics"] == ("Request validation failed")
    assert FhirResource.objects.count() == 0


def test_create_rolls_back_every_record_when_idempotency_write_fails(
    tenant_client: tuple[APIClient, Tenant],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _tenant = tenant_client

    def fail_save(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("synthetic idempotency failure")

    monkeypatch.setattr(FhirIdempotencyRecord, "save", fail_save)
    response = client.post("/fhir/R5/Patient", patient(), format="json", **IDEMPOTENCY_HEADER)
    assert response.status_code == 500
    assert "synthetic idempotency failure" not in response.content.decode()
    assert FhirResource.objects.count() == 0
    assert FhirResourceVersion.objects.count() == 0
    assert FhirAuditEvent.objects.count() == 0
    assert FhirOutboxEvent.objects.count() == 0
    assert FhirIdempotencyRecord.objects.count() == 0
