import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.test import override_settings
from ehrfire_fhir_r5.discovery import registered_schemas
from test_fhir_api import IDEMPOTENCY_HEADER, explicit_synthetic_backend, patient, tenant_client

__all__ = ["explicit_synthetic_backend", "tenant_client"]


@pytest.mark.parametrize("name", ["Pateint", "fhir.resources.R4B.patient.Patient"])
def test_include_rejects_unknown_r5_models(settings, name):
    settings.EHRFIRE_R5_INCLUDE_MODELS = [name]
    with pytest.raises(ImproperlyConfigured, match="EHRFIRE_R5_INCLUDE_MODELS") as exc:
        registered_schemas()
    assert name in str(exc.value)


def test_standalone_settings_read_model_selection_from_environment():
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import django
django.setup()
from ehrfire_fhir_r5.discovery import registered_schemas
from ehrfire_fhir_r5.registry import rest_resource_models
schemas = {model.__name__ for model in registered_schemas()}
assert {"Patient", "PatientContact"} <= schemas
assert "Observation" not in schemas
assert set(rest_resource_models()) == {"Patient"}
""",
        ],
        env={
            **os.environ,
            "DJANGO_SETTINGS_MODULE": "ehrfire_api.settings",
            "EHRFIRE_R5_INCLUDE_MODELS": "fhir.resources.patient, Observation",
            "EHRFIRE_R5_EXCLUDE_MODELS": "Observation",
        },
        check=True,
        timeout=60,
    )


def test_independent_host_loads_models_migrations_and_routes():
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import django
from django.contrib.auth import get_user_model
from django.core.management import call_command

django.setup()
from ehrfire_core.tenancy.models import Tenant, TenantMembership
from rest_framework.test import APIClient

call_command("makemigrations", check=True, dry_run=True, interactive=False, verbosity=0)
call_command("migrate", interactive=False, verbosity=0)

client = APIClient()
assert client.get("/records/fhir/R5/metadata").json()["software"]["name"] == "EHRFire"
assert client.get("/records/fhir/R5/Patient/example").status_code == 401
bundle = client.post("/records/fhir/R5", data="{}", content_type="application/json")
assert bundle.status_code == 404
assert client.get("/records/internal/v1/clinical-snapshots").status_code == 404

contract = client.get("/records/fhir/R5/openapi.json").json()
assert contract["servers"] == [{"url": "/records"}]
assert contract["components"]["securitySchemes"]["browserSession"]["name"] == "host_session"
assert "/internal/v1/clinical-snapshots" not in contract["paths"]

user = get_user_model().objects.create_user(username="synthetic")
tenant = Tenant.objects.create(slug="synthetic-tenant", name="Synthetic tenant")
TenantMembership.objects.create(user=user, tenant=tenant, role=TenantMembership.Role.CLINICIAN)
client.force_authenticate(user=user)
client.credentials(HTTP_X_EHRFIRE_TENANT_ID=str(tenant.pk))
assert client.get("/records/fhir/R5/Patient/example").status_code == 403
""",
        ],
        cwd=Path(__file__).resolve().parent,
        env={**os.environ, "DJANGO_SETTINGS_MODULE": "embedded_settings"},
        check=True,
        timeout=60,
    )


@pytest.mark.django_db
@override_settings(ROOT_URLCONF="embedded_urls")
def test_embedded_resource_links_use_the_selected_instance(tenant_client):
    client, _ = tenant_client
    first_mount = "/alternate/fhir/R5/Patient"
    created = client.post(first_mount + "/", patient(), format="json", **IDEMPOTENCY_HEADER)
    assert created.status_code == 201
    detail = first_mount + "/synthetic-patient"
    assert created.headers["Location"] == detail + "/_history/1"
    assert client.get(created.headers["Location"]).status_code == 200

    second_mount = "/records/fhir/R5/Patient"
    expected = "http://testserver" + second_mount + "/synthetic-patient"
    for path in (second_mount, second_mount + "/synthetic-patient/_history"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.json()["entry"][0]["fullUrl"] == expected
