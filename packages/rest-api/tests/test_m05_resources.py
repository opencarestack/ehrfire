import copy
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from ehrfire_core.authorization import Action, Obligation, QueryConstraint
from ehrfire_core.authorization.enforcement import AccessDenied
from ehrfire_core.events import validate_event
from ehrfire_core.fhir_store import services
from ehrfire_core.fhir_store.integrity import verify_version
from ehrfire_core.fhir_store.models import (
    FhirAuditEvent,
    FhirOutboxEvent,
    FhirRelationshipIndex,
    FhirResource,
    FhirResourceVersion,
)
from ehrfire_core.fhir_store.outbox import envelope
from ehrfire_core.inspection import inspect_history, inspect_resource
from ehrfire_core.tenancy.models import Tenant
from ehrfire_fhir_r5.catalog import CANDIDATE_TYPES, FOUNDATION_TYPES, REPOSITORY_TYPES
from ehrfire_fhir_r5.profiles import BASE_PROFILES, Binding, Profile, ProfileRegistry
from ehrfire_fhir_r5.registry import InvalidFHIRResource
from ehrfire_fhir_r5.terminology import TerminologyPin, ValidationResult
from rest_framework.test import APIClient
from synthetic_backend import SyntheticBackend
from test_kernel_evidence import kernel as kernel

FIXTURES = json.loads(
    (
        Path(__file__).resolve().parents[3]
        / "packages/ehrfire-models/tests/fixtures/m05-resource-candidates.json"
    ).read_text()
)
BY_TYPE = {item["resourceType"]: item for item in FIXTURES}
pytestmark = pytest.mark.django_db


def graph(kernel):
    return {
        item["resourceType"]: kernel.create(item)
        for item in FIXTURES
        if item["resourceType"] in REPOSITORY_TYPES
    }


@pytest.mark.parametrize("kind", FOUNDATION_TYPES)
def test_foundation_versions_replay_search_and_tombstones(kernel, kind):
    payload = copy.deepcopy(BY_TYPE[kind])
    for field in ("practitioner", "organization", "location", "managingOrganization"):
        payload.pop(field, None)
    if kind == "RelatedPerson":
        kernel.create()
    first = kernel.create(payload)
    assert kernel.create(payload).pk == first.pk
    assert kernel.read(kind, payload["id"]).payload == payload
    updated = copy.deepcopy(payload)
    if kind == "Location":
        updated["status"] = "inactive"
    else:
        updated["active"] = False
    second = kernel.update(updated)
    assert second.version == 2
    assert second.previous_hash == first.record_hash
    assert kernel.read(kind, payload["id"]).payload == updated
    with pytest.raises(services.ResourceConflict):
        kernel.update(updated, expected=1)
    results = services.search_resources(
        tenant=kernel.tenant,
        resource_type=kind,
        parameters={},
        authorization=kernel.auth(Action.SEARCH, kind, None),
    )
    assert [item.pk for item in results] == [second.pk]
    tombstone = kernel.delete(kind, payload["id"], expected=2)
    assert tombstone.payload is None
    assert not services.search_resources(
        tenant=kernel.tenant,
        resource_type=kind,
        parameters={},
        authorization=kernel.auth(Action.SEARCH, kind, None),
    )
    history = services.resource_history(
        tenant=kernel.tenant,
        resource_type=kind,
        logical_id=payload["id"],
        authorization=kernel.auth(Action.HISTORY, kind, payload["id"]),
    )
    assert [item.version for item in history] == [3, 2, 1]
    assert history[-1].payload == payload
    event = envelope(tombstone.outbox_event)
    assert event["schema_version"] == "2.0.0"
    validate_event(event)
    with pytest.raises(ValueError):
        validate_event({**event, "schema_version": "1.0.0"})
    for version in history:
        verify_version(version)


def test_complete_synthetic_foundation_graph_and_native_assertions(kernel):
    versions = graph(kernel)
    for version in versions.values():
        assert (
            kernel.read(version.resource.resource_type, version.resource.logical_id).payload
            == version.payload
        )
        assert version.envelope["validation"]["clinical_approved"] is False
    patient_links = versions["Patient"].relationships.all()
    assert {row.kind for row in patient_links} == {
        "patient-subject",
        "custodian-assertion",
        "care-assertion",
    }
    subject = versions["RelatedPerson"].relationships.get(kind="patient-subject")
    assert subject.target_version_id == versions["Patient"].pk
    assert versions["RelatedPerson"].envelope["subject"] == {"reference": "Patient/patient"}
    assert versions["RelatedPerson"].envelope["compartment"]["status"] == "unassessed"
    role = versions["PractitionerRole"]
    assert role.relationships.count() == 3
    organization = versions["Organization"]
    new_org = kernel.update({**organization.payload, "name": "SYNTHETIC changed"})
    assert (
        role.relationships.get(kind="organization-assertion").target_version_id == organization.pk
    )
    assert new_org.pk != organization.pk
    with pytest.raises(services.ResourceConflict):
        kernel.delete("Organization", "organization", expected=2)


def test_relationship_target_type_and_tenant_checks_are_atomic(kernel):
    kernel.create()
    before = FhirResourceVersion.objects.count()
    bad = {
        "resourceType": "PractitionerRole",
        "id": "bad-role",
        "practitioner": {"reference": "Patient/patient"},
    }
    with pytest.raises(InvalidFHIRResource, match="target type"):
        kernel.create(bad)
    assert FhirResourceVersion.objects.count() == before
    other = Tenant.objects.create(slug="other-foundation", name="Synthetic")
    with pytest.raises(AccessDenied):
        services.read_resource(
            tenant=other,
            resource_type="Patient",
            logical_id="patient",
            authorization=kernel.auth(Action.READ),
        )


def test_relationship_build_failure_rolls_back_source_and_evidence(kernel):
    with (
        patch("ehrfire_core.fhir_store.services.index_relationships", side_effect=RuntimeError),
        pytest.raises(RuntimeError),
    ):
        kernel.create({"resourceType": "Organization", "id": "organization"})
    assert not FhirResourceVersion.objects.exists()
    assert not FhirAuditEvent.objects.exists()
    assert not FhirOutboxEvent.objects.exists()
    assert not FhirRelationshipIndex.objects.exists()


def test_named_and_reference_searches_are_policy_constrained(kernel):
    versions = graph(kernel)
    for kind, parameter, value in (
        ("Organization", "name", "synthetic"),
        ("Organization", "identifier", "urn:example:synthetic|DEMO-ORG"),
        ("Location", "organization", "Organization/organization"),
        ("PractitionerRole", "practitioner", "Practitioner/practitioner"),
        ("RelatedPerson", "patient", "Patient/patient"),
    ):
        result = services.search_resources(
            tenant=kernel.tenant,
            resource_type=kind,
            parameters={parameter: value},
            authorization=kernel.auth(Action.SEARCH, kind, None),
        )
        assert [item.pk for item in result] == [versions[kind].pk]
    original = SyntheticBackend.evaluate

    def deny_target(self, request):
        decision = original(self, request)
        if request.resource_type == "Practitioner":
            decision = replace(
                decision, constraint=QueryConstraint(request.tenant_id, "Practitioner", ())
            )
        return decision

    with patch.object(SyntheticBackend, "evaluate", deny_target), pytest.raises(AccessDenied):
        services.search_resources(
            tenant=kernel.tenant,
            resource_type="PractitionerRole",
            parameters={"practitioner": "Practitioner/practitioner"},
            authorization=kernel.auth(Action.SEARCH, "PractitionerRole", None),
        )


@pytest.mark.parametrize("kind", FOUNDATION_TYPES + CANDIDATE_TYPES)
def test_new_types_are_not_rest_endpoints_even_with_permit_backend(kernel, kind):
    client = APIClient()
    # No actual resource/identity required: disabled routes cannot reveal existence.
    paths = [kind, f"{kind}/unknown", f"{kind}/unknown/_history", f"{kind}/unknown/_history/1"]
    for path in paths:
        assert client.get(f"/fhir/R5/{path}").status_code == 404
    client.force_authenticate(
        user=get_user_model().objects.get(pk=kernel.auth(Action.READ).principal.subject)
    )
    client.credentials(HTTP_X_EHRFIRE_TENANT_ID=str(kernel.tenant.pk))
    for path in paths:
        assert client.get(f"/fhir/R5/{path}").status_code == 404
    assert client.post(f"/fhir/R5/{kind}", BY_TYPE[kind], format="json").status_code == 404
    assert client.put(f"/fhir/R5/{kind}/unknown", BY_TYPE[kind], format="json").status_code == 404
    assert client.delete(f"/fhir/R5/{kind}/unknown").status_code == 404
    metadata = client.get("/fhir/R5/metadata").json()
    assert kind not in {item["type"] for item in metadata["rest"][0]["resource"]}
    if kind in CANDIDATE_TYPES:
        with pytest.raises(AccessDenied):
            kernel.create(BY_TYPE[kind])


def test_read_only_inspection_is_minimal_audited_and_not_identity_proof(kernel, settings):
    versions = graph(kernel)
    kind = "PractitionerRole"
    arguments = {"tenant": kernel.tenant, "resource_type": kind, "logical_id": "role"}
    report = inspect_resource(**arguments, authorization=kernel.auth(Action.READ, kind, "role"))
    assert report["version_id"] == str(versions[kind].pk)
    assert report["clinical_approved"] is False
    assert (
        not {"payload", "name", "actor", "subject", "tenant", "logical_id", "content_hash"}
        & report.keys()
    )
    assert inspect_history(
        **arguments, authorization=kernel.auth(Action.HISTORY, kind, "role")
    ) == [report]
    assert FhirAuditEvent.objects.filter(action="history", resource_type=kind).exists()
    settings.EHRFIRE_AUTHORIZATION_BACKEND = ""
    with pytest.raises(AccessDenied):
        inspect_resource(**arguments, authorization=kernel.auth(Action.READ, kind, "role"))


def test_support_command_is_nonclinical_and_read_only(capsys, django_assert_num_queries):
    with django_assert_num_queries(0):
        call_command("ehrfire_support")
    result = json.loads(capsys.readouterr().out)
    assert result["scope"] == "synthetic-only"
    assert all(not item["clinical_ready"] for item in result["resources"])


def test_postgresql_relationship_evidence_is_append_only(kernel):
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL relationship trigger acceptance requires PostgreSQL")
    graph(kernel)
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("DELETE FROM emrfire_fhir_store_fhirrelationshipindex")


@pytest.fixture
def required_terminology(settings):
    profile = Profile(
        "https://example.invalid/StructureDefinition/synthetic-observation",
        "1",
        "Observation",
        required_paths=("code.coding",),
        bindings=(
            Binding(
                "code.coding",
                "https://example.invalid/ValueSet/synthetic",
                "1",
                TerminologyPin("synthetic-only", "1", "a" * 64, "not-a-clinical-approval"),
            ),
        ),
    )
    settings.EHRFIRE_PROFILE_REGISTRY = ProfileRegistry((*BASE_PROFILES, profile))
    settings.EHRFIRE_REQUIRED_PROFILES = {"Observation": (profile.key,)}
    payload = {
        "resourceType": "Observation",
        "id": "coded-observation",
        "status": "preliminary",
        "code": {
            "text": "SYNTHETIC original",
            "coding": [
                {
                    "system": "urn:example:synthetic",
                    "version": "1",
                    "code": "DEMO",
                    "display": "SYNTHETIC original display",
                }
            ],
        },
    }
    return payload


def synthetic_terminology_provider(settings):
    provider = Mock()
    provider.validate.side_effect = lambda request: ValidationResult(
        request.fingerprint, True, "synthetic/1", datetime.now(UTC) + timedelta(seconds=30)
    )
    settings.EHRFIRE_TERMINOLOGY_PROVIDER = provider
    return provider


def assert_no_chart_effects():
    for model in (
        FhirResource,
        FhirResourceVersion,
        FhirRelationshipIndex,
        FhirAuditEvent,
        FhirOutboxEvent,
    ):
        assert not model.objects.exists()


def test_required_profile_and_unavailable_terminology_prevent_all_write_effects(
    kernel, required_terminology
):
    with pytest.raises(InvalidFHIRResource):
        kernel.create(required_terminology)
    assert_no_chart_effects()
    with pytest.raises(InvalidFHIRResource):
        kernel.create({**required_terminology, "code": {"text": "SYNTHETIC only text"}})
    assert_no_chart_effects()


def test_terminology_evidence_is_transaction_local_and_historical_not_revalidated(
    kernel, settings, required_terminology
):
    provider = synthetic_terminology_provider(settings)
    first = kernel.create(required_terminology)
    assert provider.validate.call_count == 1
    assert first.payload == required_terminology
    assert first.envelope["validation"]["terminology_receipts"]
    assert first.envelope["validation"]["clinical_approved"] is False
    kernel.update({**required_terminology, "status": "final"})
    assert provider.validate.call_count == 2  # No cross-request cache/permission token.
    settings.EHRFIRE_TERMINOLOGY_PROVIDER = None
    assert kernel.read("Observation", "coded-observation").version == 2
    with pytest.raises(InvalidFHIRResource):
        kernel.update({**required_terminology, "status": "amended"}, expected=2)
    assert FhirResourceVersion.objects.count() == 2


def test_terminology_expiring_before_commit_rolls_back_even_after_outbox(
    kernel, settings, required_terminology
):
    synthetic_terminology_provider(settings)
    now = datetime.now(UTC)
    event_written = False
    original = services._record_outbox_event

    def record(*args, **kwargs):
        nonlocal event_written
        result = original(*args, **kwargs)
        event_written = True
        return result

    with (
        patch("ehrfire_core.fhir_store.validation.datetime", wraps=datetime) as clock,
        patch.object(services, "_record_outbox_event", record),
    ):
        clock.now.side_effect = lambda tz: now + timedelta(minutes=1 if event_written else 0)
        with pytest.raises(InvalidFHIRResource, match="stale"):
            kernel.create(required_terminology)
    assert event_written
    assert_no_chart_effects()


def test_contained_resources_cannot_bypass_required_profile_or_terminology(
    kernel, settings, required_terminology
):
    patient = {
        "resourceType": "Patient",
        "id": "patient",
        "contained": [required_terminology],
        "extension": [
            {
                "url": "https://example.invalid/contained",
                "valueReference": {"reference": "#coded-observation"},
            }
        ],
    }
    with pytest.raises(InvalidFHIRResource):
        kernel.create(patient)
    assert_no_chart_effects()
    provider = synthetic_terminology_provider(settings)
    version = kernel.create(patient)
    assert provider.validate.call_count == 1
    report = version.envelope["validation"]
    assert report["contained"][0]["terminology_receipts"] == report["terminology_receipts"]
    verify_version(version)


@pytest.mark.parametrize(
    "required", [[], {"Unsupported": ()}, {"Patient": ["any|1"]}, {"Patient": ("unversioned",)}]
)
def test_invalid_composition_validation_configuration_denies(kernel, settings, required):
    settings.EHRFIRE_REQUIRED_PROFILES = required
    with pytest.raises(ImproperlyConfigured):
        kernel.create()
    assert_no_chart_effects()


@pytest.mark.parametrize("kind", FOUNDATION_TYPES)
def test_foundation_policy_object_property_and_tenant_boundaries(kernel, settings, kind):
    version = graph(kernel)[kind]
    logical_id = version.resource.logical_id
    other = Tenant.objects.create(slug="other", name="SYNTHETIC")
    with pytest.raises(AccessDenied):
        services.read_resource(
            tenant=other,
            resource_type=kind,
            logical_id=logical_id,
            authorization=replace(kernel.auth(Action.READ, kind, logical_id), tenant_id=other.pk),
        )
    evaluate = SyntheticBackend.evaluate

    def hidden(self, request):
        return replace(
            evaluate(self, request), constraint=QueryConstraint(request.tenant_id, kind, ())
        )

    with patch.object(SyntheticBackend, "evaluate", hidden):
        with pytest.raises(AccessDenied):
            kernel.read(kind, logical_id)
        with pytest.raises(AccessDenied):
            services.resource_history(
                tenant=kernel.tenant,
                resource_type=kind,
                logical_id=logical_id,
                authorization=kernel.auth(Action.HISTORY, kind, logical_id),
            )
        assert (
            services.search_resources(
                tenant=kernel.tenant,
                resource_type=kind,
                parameters={},
                authorization=kernel.auth(Action.SEARCH, kind, None),
            )
            == []
        )

    def property_restriction(self, request):
        return replace(evaluate(self, request), obligations=(Obligation("redact-properties", "1"),))

    with patch.object(SyntheticBackend, "evaluate", property_restriction):
        with pytest.raises(AccessDenied):
            kernel.read(kind, logical_id)  # Unsupported redaction cannot return the full record.
        with pytest.raises(AccessDenied):
            kernel.update(version.payload)
    settings.EHRFIRE_AUTHORIZATION_BACKEND = ""
    with pytest.raises(AccessDenied):
        kernel.delete(kind, logical_id)
    assert FhirResourceVersion.objects.filter(resource=version.resource).count() == 1
