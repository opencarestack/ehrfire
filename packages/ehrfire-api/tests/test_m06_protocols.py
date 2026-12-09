import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from urllib.parse import urlencode
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from ehrfire_api.fhir import CURSOR_EXTENSION, MAX_BODY_BYTES
from ehrfire_api.logging import SafeHTTPFilter
from ehrfire_core.authorization import Action, Obligation, Principal
from ehrfire_core.fhir_store.models import FhirAuditEvent, FhirOutboxEvent, FhirResourceVersion
from ehrfire_core.snapshots import WorkloadContext
from ehrfire_fhir_r5.registry import content_hash
from fhir.resources.bundle import Bundle
from rest_framework.test import APIClient
from synthetic_backend import SyntheticBackend
from test_kernel_evidence import kernel as kernel

pytestmark = pytest.mark.django_db


@pytest.fixture
def client(kernel):
    instance = APIClient()
    instance.force_authenticate(
        get_user_model().objects.get(pk=kernel.auth(Action.READ).principal.subject)
    )
    instance.credentials(HTTP_X_EHRFIRE_TENANT_ID=str(kernel.tenant.pk))
    return instance


def search(client, **parameters):
    return client.post(
        "/fhir/R5/Patient/_search",
        urlencode(parameters),
        content_type="application/x-www-form-urlencoded",
    )


def test_representation_meta_never_rewrites_history(kernel, client):
    source = {
        "resourceType": "Patient",
        "id": "patient",
        "meta": {
            "versionId": "spoof",
            "lastUpdated": "2000-01-01T00:00:00Z",
            "tag": [{"code": "synthetic"}],
        },
    }
    version = kernel.create(source)
    response = client.get("/fhir/R5/Patient/patient")
    assert response.status_code == 200
    assert response.json()["meta"]["versionId"] == "1"
    assert response.json()["meta"]["tag"] == source["meta"]["tag"]
    assert response.json()["meta"]["lastUpdated"] != source["meta"]["lastUpdated"]
    version.refresh_from_db()
    assert version.payload == source
    assert version.content_hash == content_hash(source)
    assert response["Cache-Control"] == "no-store"


def test_body_search_cursor_is_context_bound_and_policy_rechecked(kernel, client):
    for index in range(3):
        kernel.create(
            {"resourceType": "Patient", "id": f"patient-{index}", "name": [{"family": "SYNTHETIC"}]}
        )
    assert client.get("/fhir/R5/Patient", {"name": "SYNTHETIC"}).status_code == 400
    first = search(client, name="synthetic", _count=1)
    assert first.status_code == 200
    assert "total" not in first.json()
    cursor = first.json()["extension"][0]
    assert cursor["url"] == CURSOR_EXTENSION
    second = search(client, name="synthetic", _count=1, _cursor=cursor["valueString"])
    assert second.status_code == 200
    assert second.json()["entry"][0]["resource"]["id"] != first.json()["entry"][0]["resource"]["id"]
    assert search(client, name="other", _count=1, _cursor=cursor["valueString"]).status_code == 400
    assert (
        search(client, name="synthetic", _count=1, _cursor=cursor["valueString"] + "x").status_code
        == 400
    )
    with patch.object(SyntheticBackend, "is_current", return_value=False):
        assert (
            search(client, name="synthetic", _count=1, _cursor=cursor["valueString"]).status_code
            == 403
        )
    assert "SYNTHETIC" not in cursor["valueString"]


def test_history_is_bounded_and_rejects_unknown_controls(kernel, client):
    first = kernel.create()
    kernel.update({**first.payload, "active": False})
    response = client.get("/fhir/R5/Patient/patient/_history?_count=1")
    assert [item["resource"]["meta"]["versionId"] for item in response.json()["entry"]] == ["2"]
    next_link = next(item["url"] for item in response.json()["link"] if item["relation"] == "next")
    assert client.get(next_link).json()["entry"][0]["resource"]["meta"]["versionId"] == "1"
    assert client.get("/fhir/R5/Patient/patient/_history?_count=101").status_code == 400
    assert client.get("/fhir/R5/Patient/patient/_history?_include=anything").status_code == 400


@pytest.mark.parametrize(
    "body,content_type,status",
    [
        (
            '{"resourceType":"Patient","resourceType":"Observation","secret":"SYNTHETIC private"}',
            "application/fhir+json",
            400,
        ),
        ("SYNTHETIC private", "application/fhir+json", 400),
        ('{"resourceType":"Patient"}', "application/fhir+json; fhirVersion=4.0", 415),
        ("x" * (MAX_BODY_BYTES + 1), "application/fhir+json", 413),
    ],
)
def test_request_limits_media_and_errors_do_not_echo_content(client, body, content_type, status):
    response = client.post("/fhir/R5/Patient", body, content_type=content_type)
    assert response.status_code == status
    assert response.json()["resourceType"] == "OperationOutcome"
    assert "SYNTHETIC private" not in response.content.decode()
    assert response["Cache-Control"] == "no-store"


@pytest.mark.parametrize(
    "path",
    [
        "/fhir/R5/Patient/patient/$everything",
        "/fhir/R5/$export",
        "/fhir/R4/Patient",
        "/fhir/R5/Patient/patient/other",
    ],
)
def test_unsupported_paths_have_safe_outcomes(path):
    response = APIClient().get(path)
    assert response.status_code == 404
    assert response.json()["resourceType"] == "OperationOutcome"
    assert response["Cache-Control"] == "no-store"


def test_http_log_filter_removes_urls_request_objects_and_exceptions():
    record = logging.LogRecord(
        "django.request",
        logging.ERROR,
        "",
        0,
        "SYNTHETIC private %s",
        ("/fhir/Patient/name",),
        (ValueError, ValueError("SYNTHETIC"), None),
    )
    record.request = object()
    record.status_code = 500
    SafeHTTPFilter().filter(record)
    assert record.getMessage() == "EHRFire HTTP response (500)"
    assert record.request is None and record.exc_info is None


def transaction_payload():
    patient, observation = "urn:uuid:" + str(uuid4()), "urn:uuid:" + str(uuid4())
    return {
        "resourceType": "Bundle",
        "type": "transaction",
        "entry": [
            {
                "fullUrl": observation,
                "resource": {
                    "resourceType": "Observation",
                    "id": "observation",
                    "status": "preliminary",
                    "code": {"text": "SYNTHETIC"},
                    "subject": {"reference": patient},
                },
                "request": {"method": "POST", "url": "Observation"},
            },
            {
                "fullUrl": patient,
                "resource": {"resourceType": "Patient", "id": "patient"},
                "request": {"method": "POST", "url": "Patient"},
            },
        ],
    }


def test_bundle_is_disabled_by_default(client):
    assert client.post("/fhir/R5", transaction_payload(), format="json").status_code == 404
    assert "interaction" not in client.get("/fhir/R5/metadata").json()["rest"][0]


def test_transaction_forward_urns_replay_and_stale_updates(kernel, client, settings):
    settings.EHRFIRE_BUNDLES_ENABLED = True
    payload = transaction_payload()
    result = client.post("/fhir/R5", payload, format="json")
    assert result.status_code == 200, result.content
    Bundle.model_validate(result.json())
    assert result.json()["entry"][0]["resource"]["subject"]["reference"] == "Patient/patient"
    assert client.post("/fhir/R5", payload, format="json").status_code == 200
    assert FhirResourceVersion.objects.count() == 2
    updated = {
        "resourceType": "Bundle",
        "type": "transaction",
        "entry": [
            {
                "request": {"method": "PUT", "url": "Patient/patient", "ifMatch": 'W/"1"'},
                "resource": {"resourceType": "Patient", "id": "patient", "active": False},
            }
        ],
    }
    assert client.post("/fhir/R5", updated, format="json").status_code == 200
    assert client.post("/fhir/R5", updated, format="json").status_code == 412
    assert FhirResourceVersion.objects.count() == 3


def test_transaction_failure_and_late_revocation_roll_back_all_entries(kernel, client, settings):
    settings.EHRFIRE_BUNDLES_ENABLED = True
    payload = transaction_payload()
    payload["entry"][0]["resource"]["subject"]["reference"] = "Patient/missing"
    assert client.post("/fhir/R5", payload, format="json").status_code == 400
    assert not FhirResourceVersion.objects.exists()
    # Revoke the earlier Patient decision only once the later Observation exists.
    original = SyntheticBackend.is_current

    def current(self, decision):
        if (
            decision.request.resource_type == "Patient"
            and FhirResourceVersion.objects.filter(resource__resource_type="Observation").exists()
        ):
            return False
        return original(self, decision)

    with patch.object(SyntheticBackend, "is_current", current):
        assert client.post("/fhir/R5", transaction_payload(), format="json").status_code == 403
    assert not FhirResourceVersion.objects.exists()
    assert not FhirAuditEvent.objects.exists()
    assert not FhirOutboxEvent.objects.exists()


def test_batch_failure_does_not_roll_back_independent_success(client, settings):
    settings.EHRFIRE_BUNDLES_ENABLED = True
    payload = transaction_payload()
    payload["type"] = "batch"
    response = client.post("/fhir/R5", payload, format="json")
    assert response.status_code == 200
    assert [entry["response"]["status"] for entry in response.json()["entry"]] == ["400", "201"]
    assert FhirResourceVersion.objects.count() == 1


def test_transaction_tombstone_read_rolls_back_prior_mutation(kernel, client, settings):
    settings.EHRFIRE_BUNDLES_ENABLED = True
    kernel.create()
    payload = {
        "resourceType": "Bundle",
        "type": "transaction",
        "entry": [
            {"request": {"method": "GET", "url": "Patient/patient"}},
            {"request": {"method": "DELETE", "url": "Patient/patient", "ifMatch": 'W/"1"'}},
        ],
    }
    before = FhirAuditEvent.objects.count()
    assert client.post("/fhir/R5", payload, format="json").status_code == 410
    assert FhirResourceVersion.objects.count() == 1
    assert FhirAuditEvent.objects.count() == before
    assert client.get("/fhir/R5/Patient/patient").status_code == 200
    payload["type"] = "batch"
    payload["entry"].pop(0)
    assert (
        client.post("/fhir/R5", payload, format="json").json()["entry"][0]["response"]["status"]
        == "204"
    )
    assert (
        client.post("/fhir/R5", payload, format="json").json()["entry"][0]["response"]["status"]
        == "412"
    )


def test_bundle_mutation_keeps_membership_ceiling(kernel, client, settings):
    from ehrfire_core.tenancy.models import TenantMembership

    settings.EHRFIRE_BUNDLES_ENABLED = True
    TenantMembership.objects.filter(tenant=kernel.tenant).update(role="reviewer")
    assert client.post("/fhir/R5", transaction_payload(), format="json").status_code == 403
    assert not FhirResourceVersion.objects.exists()


@pytest.mark.parametrize("kind", ["batch", "transaction"])
def test_bundle_cross_tenant_and_object_policy_denials(kernel, client, settings, kind):
    from ehrfire_core.authorization import QueryConstraint
    from ehrfire_core.tenancy.models import Tenant

    settings.EHRFIRE_BUNDLES_ENABLED = True
    kernel.create()
    payload = {
        "resourceType": "Bundle",
        "type": kind,
        "entry": [{"request": {"method": "GET", "url": "Patient/patient"}}],
    }
    other = Tenant.objects.create(slug="other-bundle", name="Synthetic other tenant")
    client.credentials(HTTP_X_EHRFIRE_TENANT_ID=str(other.pk))
    assert client.post("/fhir/R5", payload, format="json").status_code == 403
    client.credentials(HTTP_X_EHRFIRE_TENANT_ID=str(kernel.tenant.pk))
    original = SyntheticBackend.evaluate

    def evaluate(self, request):
        return replace(
            original(self, request),
            constraint=QueryConstraint(
                request.tenant_id, request.resource_type, logical_ids=("not-permitted",)
            ),
        )

    with patch.object(SyntheticBackend, "evaluate", evaluate):
        result = client.post("/fhir/R5", payload, format="json")
    assert (
        result.status_code
        if kind == "transaction"
        else int(result.json()["entry"][0]["response"]["status"])
    ) == 403
    assert '"resource":' not in result.content.decode()


@pytest.mark.parametrize("path", ["/fhir/R5", "/fhir/R5/Patient/_search"])
def test_new_browser_posts_require_session_csrf(kernel, settings, path):
    settings.EHRFIRE_BUNDLES_ENABLED = True
    client = APIClient(enforce_csrf_checks=True)
    client.force_login(get_user_model().objects.get(pk=kernel.auth(Action.READ).principal.subject))
    client.credentials(HTTP_X_EHRFIRE_TENANT_ID=str(kernel.tenant.pk))
    assert client.post(path, {}, format="json").status_code == 403


def test_trailing_slash_aliases_do_not_redirect_post_bodies(kernel, client):
    kernel.create()
    assert client.get("/fhir/R5/Patient/patient/").status_code == 200
    response = client.post(
        "/fhir/R5/Patient/_search/", "_count=1", content_type="application/x-www-form-urlencoded"
    )
    assert response.status_code == 200
    assert "Location" not in response


@pytest.mark.parametrize(
    "failure", ["absolute", "conditional", "duplicate", "cycle", "unsupported", "limit"]
)
def test_invalid_transaction_shapes_have_no_effects(client, settings, failure):
    settings.EHRFIRE_BUNDLES_ENABLED = True
    payload = transaction_payload()
    if failure == "absolute":
        payload["entry"][0]["request"]["url"] = "https://example.invalid/Observation"
    elif failure == "conditional":
        payload["entry"][1]["request"]["ifNoneExist"] = "identifier=SYNTHETIC"
    elif failure == "duplicate":
        payload["entry"][0]["fullUrl"] = payload["entry"][1]["fullUrl"]
    elif failure == "unsupported":
        payload["entry"][0]["request"]["method"] = "PATCH"
    elif failure == "limit":
        payload["entry"] *= 11
    else:
        first, second = "urn:uuid:" + str(uuid4()), "urn:uuid:" + str(uuid4())
        payload["entry"] = [
            {
                "fullUrl": own,
                "request": {"method": "POST", "url": "Patient"},
                "resource": {
                    "resourceType": "Patient",
                    "link": [{"other": {"reference": other}, "type": "seealso"}],
                },
            }
            for own, other in ((first, second), (second, first))
        ]
    assert client.post("/fhir/R5", payload, format="json").status_code == 400
    assert not FhirResourceVersion.objects.exists()
    assert not FhirOutboxEvent.objects.exists()


def test_batch_cannot_depend_on_another_entry_via_local_reference(client, settings):
    settings.EHRFIRE_BUNDLES_ENABLED = True
    payload = transaction_payload()
    payload["type"] = "batch"
    payload["entry"][0]["resource"]["subject"]["reference"] = "Patient/patient"
    payload["entry"].reverse()
    result = client.post("/fhir/R5", payload, format="json")
    assert [entry["response"]["status"] for entry in result.json()["entry"]] == ["201", "400"]
    assert FhirResourceVersion.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_postgresql_bundle_commits_with_deferred_evidence_guards(kernel, client, settings):
    from django.db import connection

    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL group commit acceptance requires PostgreSQL")
    settings.EHRFIRE_BUNDLES_ENABLED = True
    result = client.post("/fhir/R5", transaction_payload(), format="json")
    assert result.status_code == 200
    assert FhirOutboxEvent.objects.count() == FhirResourceVersion.objects.count() == 2


class TestWorkloadAuthenticator:
    __test__ = False
    context = None
    active = True

    def authenticate(self, request):
        return self.context

    def is_current(self, context):
        return self.active


@pytest.fixture
def snapshot(kernel, settings):
    kernel.create()
    kernel.create(
        {
            "resourceType": "Encounter",
            "id": "encounter",
            "status": "in-progress",
            "subject": {"reference": "Patient/patient"},
        }
    )
    kernel.create(
        {
            "resourceType": "Observation",
            "id": "observation",
            "status": "preliminary",
            "code": {"text": "SYNTHETIC"},
            "subject": {"reference": "Patient/patient"},
            "encounter": {"reference": "Encounter/encounter"},
        }
    )
    TestWorkloadAuthenticator.context = WorkloadContext(
        "synthetic-workload",
        kernel.tenant.pk,
        Principal(kernel.auth(Action.READ).principal.subject),
        uuid4(),
        datetime.now(UTC) + timedelta(seconds=25),
        ("Patient", "Encounter", "Observation"),
    )
    TestWorkloadAuthenticator.active = True
    settings.EHRFIRE_WORKLOAD_AUTHENTICATOR = "test_m06_protocols.TestWorkloadAuthenticator"
    payload = {
        "schema_version": "1.0.0",
        "patient_id": "patient",
        "encounter_id": "encounter",
        "categories": ["observations"],
        "resources": [{"resource_type": "Observation", "logical_id": "observation", "version": 1}],
    }
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION="Synthetic test-only-workload")
    return client, payload


def test_snapshot_has_exact_versions_and_only_explicit_resources(snapshot):
    client, payload = snapshot
    result = client.post("/internal/v1/clinical-snapshots", payload, format="json")
    assert result.status_code == 200, result.content
    value = result.json()
    assert value["clinical_approved"] is False
    assert len(value["bundle"]["entry"]) == 1
    Bundle.model_validate(value["bundle"])
    assert value["bundle"]["entry"][0]["resource"]["resourceType"] == "Observation"
    assert value["content_hash"] == content_hash(value["bundle"])
    assert value["authority"]["decisions"]
    TestWorkloadAuthenticator.active = False
    assert client.post("/internal/v1/clinical-snapshots", payload, format="json").status_code == 403


def test_generated_contract_and_public_client_match_actual_snapshot(snapshot):
    from ehrfire_api.contracts import openapi
    from ehrfire_client import Client, ClientError, TransportResponse
    from ehrfire_client.validation import SCHEMAS

    assert SCHEMAS == openapi()["components"]["schemas"]
    http, payload = snapshot

    class Transport:
        def request(self, method, path, *, headers, json):
            response = http.post(
                path, json, format="json", HTTP_X_EHRFIRE_TENANT_ID=headers["X-EHRFIRE-Tenant-ID"]
            )
            return TransportResponse(response.status_code, response.json(), dict(response.headers))

    client = Client(Transport(), str(TestWorkloadAuthenticator.context.tenant_id))
    assert client.create_snapshot(payload)["versions"][0]["version"] == 1
    TestWorkloadAuthenticator.active = False
    with pytest.raises(ClientError):
        client.create_snapshot(payload)


def test_snapshot_rechecks_workload_before_commit_and_never_accepts_header_alone(
    snapshot, settings
):
    client, payload = snapshot
    before = FhirAuditEvent.objects.count()
    with patch.object(TestWorkloadAuthenticator, "is_current", side_effect=[True, True, False]):
        assert (
            client.post("/internal/v1/clinical-snapshots", payload, format="json").status_code
            == 403
        )
    assert FhirAuditEvent.objects.count() == before
    settings.EHRFIRE_WORKLOAD_AUTHENTICATOR = ""
    assert client.post("/internal/v1/clinical-snapshots", payload, format="json").status_code == 403
    settings.EHRFIRE_WORKLOAD_AUTHENTICATOR = "test_m06_protocols.TestWorkloadAuthenticator"
    client.credentials()
    assert client.post("/internal/v1/clinical-snapshots", payload, format="json").status_code == 403


def test_openapi_is_public_current_and_documents_inactive_intents():
    from ehrfire_api.contracts import openapi

    response = APIClient().get("/fhir/R5/openapi.json")
    assert response.status_code == 200
    assert response.json() == openapi(include_resource_schemas=True)
    schemas = response.json()["components"]["schemas"]
    assert {"$ref": "#/components/schemas/R5Observation"} in schemas["FHIRResource"]["oneOf"]
    observation = schemas["R5Observation"]
    assert observation["properties"]["resourceType"] == {"const": "Observation"}
    assert {"code", "resourceType"} <= set(observation["required"])
    assert "effectiveDateTime" in observation["properties"]
    assert response.json()["paths"]["/fhir/R5"]["post"]["x-ehrfire-default-disabled"]
    assert not any("grant" in path or "proposed" in path for path in response.json()["paths"])


@pytest.mark.parametrize(
    ("include", "exclude", "expected"),
    [
        (None, ("fhir.resources.observation.Observation",), ["Patient", "Encounter"]),
        (["Patient", "Organization"], (), ["Patient"]),
        ("Patient, Encounter, Observation", "Observation", ["Patient", "Encounter"]),
        ([], (), []),
    ],
)
def test_model_selection_filters_api_contract_and_bundle(
    client, settings, include, exclude, expected
):
    settings.EHRFIRE_R5_INCLUDE_MODELS = include
    settings.EHRFIRE_R5_EXCLUDE_MODELS = exclude
    settings.EHRFIRE_BUNDLES_ENABLED = True

    assert client.get("/fhir/R5/Observation").status_code == 404
    metadata = client.get("/fhir/R5/metadata").json()
    assert {entry["type"] for entry in metadata["rest"][0]["resource"]} == set(expected)
    contract = client.get("/fhir/R5/openapi.json").json()
    assert "R5Observation" not in contract["components"]["schemas"]
    resource_type = contract["paths"]["/fhir/R5/{resource_type}"]["parameters"][0]["schema"]
    assert resource_type == ({"type": "string", "enum": expected} if expected else {"not": {}})

    response = client.post(
        "/fhir/R5",
        {
            "resourceType": "Bundle",
            "type": "transaction",
            "entry": [{"request": {"method": "GET", "url": "Observation/synthetic"}}],
        },
        format="json",
    )
    assert response.status_code == 400


def test_an_updated_resource_schema_changes_live_openapi_and_validation(client, monkeypatch):
    from ehrfire_fhir_r5 import registry
    from pydantic import create_model

    patient = registry.RESOURCE_MODELS["Patient"]
    updated = create_model("Patient", __base__=patient, syntheticField=(str | None, None))
    discovered = registry.registered_schemas() | {updated}
    monkeypatch.setattr(registry, "registered_schemas", lambda: discovered)
    monkeypatch.setitem(registry.RESOURCE_MODELS, "Patient", updated)

    contract = client.get("/fhir/R5/openapi.json").json()
    fields = contract["components"]["schemas"]["R5Patient"]["properties"]
    assert "syntheticField" in fields

    resource = {"resourceType": "Patient", "id": "synthetic-schema", "syntheticField": "example"}
    response = client.post(
        "/fhir/R5/Patient", resource, format="json", HTTP_IDEMPOTENCY_KEY="synthetic-schema"
    )
    assert response.status_code == 201
    assert response.json()["syntheticField"] == "example"


@pytest.mark.parametrize(
    "failure",
    ["absent", "tenant", "expired", "scope", "patient", "encounter", "extra", "cookie", "property"],
)
def test_snapshot_fail_closed_context_and_selection(kernel, snapshot, settings, failure):
    client, payload = snapshot
    if failure == "absent":
        settings.EHRFIRE_WORKLOAD_AUTHENTICATOR = ""
    elif failure == "tenant":
        TestWorkloadAuthenticator.context = replace(
            TestWorkloadAuthenticator.context, tenant_id=uuid4()
        )
    elif failure == "expired":
        TestWorkloadAuthenticator.context = replace(
            TestWorkloadAuthenticator.context, expires_at=datetime.now(UTC) - timedelta(seconds=1)
        )
    elif failure == "scope":
        TestWorkloadAuthenticator.context = replace(
            TestWorkloadAuthenticator.context, allowed_types=("Patient",)
        )
    elif failure in {"patient", "encounter"}:
        payload[failure + "_id"] = "other"
    elif failure == "extra":
        payload["principal"] = "forged"
    elif failure == "cookie":
        client.cookies["sessionid"] = "forged"
    original = SyntheticBackend.evaluate

    def evaluate(self, request):
        result = original(self, request)
        return (
            replace(result, obligations=(Obligation("redact-properties", "1"),))
            if failure == "property"
            else result
        )

    before = FhirAuditEvent.objects.count()
    with patch.object(SyntheticBackend, "evaluate", evaluate):
        result = client.post("/internal/v1/clinical-snapshots", payload, format="json")
    assert result.status_code in {400, 403, 404}
    assert "bundle" not in result.json()
    assert FhirAuditEvent.objects.count() == before
