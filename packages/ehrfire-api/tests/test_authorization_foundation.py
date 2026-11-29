from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from ehrfire_core.authorization import (
    Action,
    AuthorizationRequest,
    Obligation,
    Principal,
    QueryConstraint,
)
from ehrfire_core.authorization.enforcement import AccessDenied, evaluate, load_backend
from ehrfire_core.fhir_store.models import FhirResource
from ehrfire_core.fhir_store.services import create_resource, read_resource, search_resources
from ehrfire_core.tenancy.models import Tenant, TenantMembership
from rest_framework.test import APIClient
from synthetic_backend import SyntheticBackend

pytestmark = pytest.mark.django_db


@pytest.fixture
def context():
    user = get_user_model().objects.create_user(username="m01-synthetic")
    tenant = Tenant.objects.create(slug="m01-synthetic", name="Synthetic")
    TenantMembership.objects.create(user=user, tenant=tenant, role="clinician")
    request = AuthorizationRequest(
        Principal(str(user.pk)), tenant.pk, Action.CREATE, "Patient", "test"
    )
    return user, tenant, request


def test_unconfigured_backend_denies_even_active_clinician(context, settings):
    user, tenant, _ = context
    settings.EHRFIRE_AUTHORIZATION_BACKEND = ""
    client = APIClient()
    client.force_login(user)
    client.credentials(HTTP_X_EHRFIRE_TENANT_ID=str(tenant.pk))
    assert client.get("/healthz").status_code == 200
    assert client.get("/fhir/R5/metadata").status_code == 200
    for path in ["Patient", "Patient/test", "Patient/test/_history", "Patient/test/_history/1"]:
        assert client.get(f"/fhir/R5/{path}").status_code == 403
    assert (
        client.post("/fhir/R5/Patient", {"resourceType": "Patient"}, format="json").status_code
        == 403
    )
    assert FhirResource.objects.count() == 0


@pytest.mark.parametrize("path", ["missing.module.Backend", "synthetic_backend.InvalidBackend"])
def test_invalid_selection_fails_startup(path, settings):
    settings.EHRFIRE_AUTHORIZATION_BACKEND = path
    with pytest.raises(ImproperlyConfigured, match="could not load"):
        load_backend()


def test_backend_errors_are_sanitized(context, settings):
    settings.EHRFIRE_AUTHORIZATION_BACKEND = "synthetic_backend.CrashingBackend"
    with pytest.raises(AccessDenied, match=r"^Access is not permitted$"):
        evaluate(context[2])


def test_repository_calls_cannot_omit_or_forge_decisions(context, settings):
    _, tenant, request = context
    settings.EHRFIRE_AUTHORIZATION_BACKEND = "synthetic_backend.SyntheticBackend"
    assert not hasattr(read_resource, "__wrapped__")
    for authorization in [None, {"permit": True}, SyntheticBackend().evaluate(request)]:
        with pytest.raises(AccessDenied):
            read_resource(
                tenant=tenant,
                resource_type="Patient",
                logical_id="test",
                authorization=authorization,
            )
    other = Tenant.objects.create(slug="other", name="Synthetic Other")
    with pytest.raises(AccessDenied):
        read_resource(
            tenant=other,
            resource_type="Patient",
            logical_id="test",
            authorization=replace(request, action=Action.READ),
        )


@pytest.mark.parametrize(
    "change",
    [
        {"permit": "true"},
        {"schema_version": "2"},
        {"expires_at": datetime.now(UTC) - timedelta(seconds=1)},
        {"obligations": (Obligation("unknown-redaction", "1"),)},
        {"constraint": None},
    ],
)
def test_unknown_or_unenforceable_decisions_deny(context, settings, change):
    settings.EHRFIRE_AUTHORIZATION_BACKEND = "synthetic_backend.SyntheticBackend"
    request = context[2]
    decision = replace(SyntheticBackend().evaluate(request), **change)
    with (
        patch.object(SyntheticBackend, "evaluate", return_value=decision),
        pytest.raises(AccessDenied),
    ):
        evaluate(request)


def test_search_constraints_apply_before_count_and_limit(context, settings):
    _, tenant, request = context
    settings.EHRFIRE_AUTHORIZATION_BACKEND = "synthetic_backend.SyntheticBackend"
    for logical_id in ["a-hidden", "z-allowed"]:
        create_resource(
            tenant=tenant,
            resource_type="Patient",
            payload={"resourceType": "Patient", "id": logical_id},
            idempotency_key=f"synthetic-{logical_id}",
            authorization=replace(request, logical_id=logical_id),
        )
    query = replace(request, action=Action.SEARCH, logical_id=None)
    decision = replace(
        SyntheticBackend().evaluate(query),
        constraint=QueryConstraint(tenant.pk, "Patient", ("z-allowed",)),
    )
    with patch.object(SyntheticBackend, "evaluate", return_value=decision):
        results = search_resources(
            tenant=tenant, resource_type="Patient", parameters={}, limit=1, authorization=query
        )
    assert [v.resource.logical_id for v in results] == ["z-allowed"]


def test_backend_removal_and_revocation_fail_closed(context, settings):
    _, tenant, request = context
    settings.EHRFIRE_AUTHORIZATION_BACKEND = "synthetic_backend.SyntheticBackend"
    with (
        patch.object(SyntheticBackend, "is_current", side_effect=[True, False]),
        pytest.raises(AccessDenied),
    ):
        create_resource(
            tenant=tenant,
            resource_type="Patient",
            payload={"resourceType": "Patient", "id": "test"},
            idempotency_key="synthetic-revoke",
            authorization=request,
        )
    assert FhirResource.objects.count() == 0  # Post-check failure rolls back the mutation.
    settings.EHRFIRE_AUTHORIZATION_BACKEND = ""
    with pytest.raises(AccessDenied):
        evaluate(request)


def test_migration_identities_are_preserved():
    assert FhirResource._meta.app_label == "emrfire_fhir_store"
    assert FhirResource._meta.db_table == "emrfire_fhir_store_fhirresource"
    assert Tenant._meta.app_label == "emrfire_tenancy"
