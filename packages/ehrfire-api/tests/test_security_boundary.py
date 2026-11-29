import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, override_settings
from ehrfire_security.sessions import terminate_sessions

pytestmark = pytest.mark.django_db(transaction=True)


def test_ehrfire_infrastructure_failures_keep_outcome_and_session_isolation():
    user = get_user_model().objects.create_user(username="synthetic-security")
    client = Client()
    client.force_login(user)
    assert client.get("/fhir/R5/metadata").status_code == 200
    terminate_sessions(user_id=user.pk, reason="incident")
    response = client.get("/fhir/R5/metadata", HTTP_AUTHORIZATION="Bearer forged")
    assert response.status_code == 401
    assert response["Content-Type"].startswith("application/fhir+json")
    assert response.json()["resourceType"] == "OperationOutcome"
    assert response["Cache-Control"] == "no-store"


def test_ehrfire_rate_and_request_limits_are_not_bypassed_by_tenant_headers():
    cache.clear()
    with override_settings(EHRFIRE_SECURITY={"service_id": "ehrfire", "requests_per_window": 2}):
        client = Client()
        for value in ("one", "two"):
            assert (
                client.get("/fhir/R5/metadata", HTTP_X_EHRFIRE_TENANT_ID=value).status_code == 200
            )
        response = client.get("/fhir/R5/metadata", HTTP_X_EHRFIRE_TENANT_ID="another")
        assert response.status_code == 429
        assert response.json()["issue"][0]["code"] == "throttled"
    response = Client().post(
        "/fhir/R5/Patient", b"x" * 1_048_577, content_type="application/fhir+json"
    )
    assert response.status_code == 413
    assert response.json()["resourceType"] == "OperationOutcome"
