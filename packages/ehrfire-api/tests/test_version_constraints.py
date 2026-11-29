"""Public v1.1 predicate tests without depending on the concrete access extension."""

from dataclasses import replace
from unittest.mock import patch
from uuid import uuid4

import pytest
from ehrfire_core.authorization import Action
from ehrfire_core.authorization.enforcement import AccessDenied
from ehrfire_core.fhir_store import services
from ehrfire_fhir_r5.registry import InvalidFHIRResource
from synthetic_backend import SyntheticBackend
from test_kernel_evidence import kernel as kernel

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("values", [("not-a-uuid",), [uuid4()], tuple(uuid4() for _ in range(101))])
def test_invalid_version_predicates_deny_before_repository_materialization(kernel, values):
    kernel.create()
    original = SyntheticBackend.evaluate

    def evaluate(self, request):
        decision = original(self, request)
        return replace(decision, constraint=replace(decision.constraint, version_ids=values))

    with patch.object(SyntheticBackend, "evaluate", evaluate), pytest.raises(AccessDenied):
        kernel.read()


def test_version_predicate_cannot_authorize_mutation(kernel):
    version = kernel.create()
    original = SyntheticBackend.evaluate

    def evaluate(self, request):
        decision = original(self, request)
        return replace(decision, constraint=replace(decision.constraint, version_ids=(version.pk,)))

    with patch.object(SyntheticBackend, "evaluate", evaluate), pytest.raises(AccessDenied):
        kernel.update({**version.payload, "active": False})


def test_reference_resolution_and_reference_search_apply_target_version_predicates(kernel):
    first = kernel.create()
    kernel.update({**first.payload, "active": False})
    original = SyntheticBackend.evaluate

    def evaluate(self, request):
        decision = original(self, request)
        if request.resource_type == "Patient" and request.action in {Action.READ, Action.VREAD}:
            return replace(
                decision, constraint=replace(decision.constraint, version_ids=(first.pk,))
            )
        return decision

    with patch.object(SyntheticBackend, "evaluate", evaluate):
        with pytest.raises(InvalidFHIRResource):
            kernel.create(
                {
                    "resourceType": "Observation",
                    "id": "observation",
                    "status": "preliminary",
                    "code": {"text": "SYNTHETIC"},
                    "subject": {"reference": "Patient/patient"},
                }
            )
        with pytest.raises(AccessDenied):
            services.search_resources(
                tenant=kernel.tenant,
                resource_type="Observation",
                parameters={"subject": "Patient/patient"},
                authorization=kernel.auth(Action.SEARCH, "Observation", None),
            )
        assert (
            services.read_resource_version(
                tenant=kernel.tenant,
                resource_type="Patient",
                logical_id="patient",
                version=1,
                authorization=kernel.auth(Action.VREAD, "Patient", "patient", 1),
            ).pk
            == first.pk
        )
