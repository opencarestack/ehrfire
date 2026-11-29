from __future__ import annotations

import queue
import threading

import pytest
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection
from ehrfire_core.authorization import Action, AuthorizationRequest, Principal
from ehrfire_core.fhir_store.models import FhirOutboxEvent, FhirResourceVersion
from ehrfire_core.fhir_store.services import (
    ResourceConflict,
    create_resource,
    update_resource,
)
from ehrfire_core.tenancy.models import Tenant, TenantMembership
from ehrfire_fhir_r5.registry import InvalidFHIRResource
from test_kernel_evidence import kernel as kernel
from test_kernel_evidence import observation


@pytest.fixture(autouse=True)
def explicit_synthetic_backend(settings):
    settings.EHRFIRE_AUTHORIZATION_BACKEND = "synthetic_backend.SyntheticBackend"


def patient(*, active: bool = True) -> dict[str, object]:
    return {
        "resourceType": "Patient",
        "id": "concurrent-patient",
        "active": active,
        "name": [{"family": "Concurrent", "given": ["Synthetic"]}],
    }


def require_postgresql() -> None:
    if connection.vendor != "postgresql":
        pytest.skip("row-lock concurrency evidence requires PostgreSQL")


@pytest.mark.django_db(transaction=True)
def test_concurrent_create_replay_commits_one_resource_version() -> None:
    require_postgresql()
    tenant = Tenant.objects.create(slug="concurrent-create", name="Concurrent Create")
    user = get_user_model().objects.create_user(username="concurrency-user")
    TenantMembership.objects.create(tenant=tenant, user=user, role="clinician")
    barrier = threading.Barrier(2)
    results: queue.Queue[tuple[bool, str] | Exception] = queue.Queue()

    def create() -> None:
        close_old_connections()
        try:
            local_tenant = Tenant.objects.get(pk=tenant.pk)
            barrier.wait(timeout=10)
            result = create_resource(
                authorization=AuthorizationRequest(
                    Principal(str(user.pk)),
                    tenant.pk,
                    Action.CREATE,
                    "Patient",
                    "concurrent-patient",
                ),
                tenant=local_tenant,
                resource_type="Patient",
                payload=patient(),
                idempotency_key="concurrent-create-0001",
            )
            results.put((result.replayed, str(result.version.id)))
        except Exception as exc:  # pragma: no cover - asserted in the parent thread
            results.put(exc)
        finally:
            close_old_connections()

    threads = [threading.Thread(target=create) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)
        assert not thread.is_alive()

    outcomes = [results.get_nowait(), results.get_nowait()]
    failures = [outcome for outcome in outcomes if isinstance(outcome, Exception)]
    assert failures == []
    successful = [outcome for outcome in outcomes if not isinstance(outcome, Exception)]
    assert {outcome[0] for outcome in successful} == {False, True}
    assert len({outcome[1] for outcome in successful}) == 1
    assert FhirResourceVersion.objects.count() == 1
    assert FhirOutboxEvent.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_updates_allow_only_one_expected_version() -> None:
    require_postgresql()
    tenant = Tenant.objects.create(slug="concurrent-update", name="Concurrent Update")
    user = get_user_model().objects.create_user(username="concurrency-user")
    TenantMembership.objects.create(tenant=tenant, user=user, role="clinician")
    create_resource(
        authorization=AuthorizationRequest(
            Principal(str(user.pk)), tenant.pk, Action.CREATE, "Patient", "concurrent-patient"
        ),
        tenant=tenant,
        resource_type="Patient",
        payload=patient(),
        idempotency_key="concurrent-update-0001",
    )
    barrier = threading.Barrier(2)
    results: queue.Queue[str | Exception] = queue.Queue()

    def update(active: bool) -> None:
        close_old_connections()
        try:
            local_tenant = Tenant.objects.get(pk=tenant.pk)
            barrier.wait(timeout=10)
            version = update_resource(
                authorization=AuthorizationRequest(
                    Principal(str(user.pk)),
                    tenant.pk,
                    Action.UPDATE,
                    "Patient",
                    "concurrent-patient",
                ),
                tenant=local_tenant,
                resource_type="Patient",
                logical_id="concurrent-patient",
                payload=patient(active=active),
                expected_version=1,
            )
            results.put(f"updated:{version.version}")
        except ResourceConflict:
            results.put("conflict")
        except Exception as exc:  # pragma: no cover - asserted in the parent thread
            results.put(exc)
        finally:
            close_old_connections()

    threads = [
        threading.Thread(target=update, args=(False,)),
        threading.Thread(target=update, args=(True,)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)
        assert not thread.is_alive()

    outcomes = [results.get_nowait(), results.get_nowait()]
    failures = [outcome for outcome in outcomes if isinstance(outcome, Exception)]
    assert failures == []
    assert sorted(outcomes) == ["conflict", "updated:2"]
    assert FhirResourceVersion.objects.count() == 2
    assert FhirOutboxEvent.objects.count() == 2


@pytest.mark.django_db(transaction=True)
def test_concurrent_reference_and_delete_are_serialized(kernel):
    require_postgresql()
    kernel.create()
    barrier = threading.Barrier(2)
    results = queue.Queue()

    def run(operation):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            operation()
            results.put("committed")
        except ResourceConflict, InvalidFHIRResource:
            results.put("denied")
        except Exception as exc:
            results.put(exc)
        finally:
            close_old_connections()

    threads = [
        threading.Thread(target=run, args=(lambda: kernel.create(observation()),)),
        threading.Thread(target=run, args=(kernel.delete,)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)
        assert not thread.is_alive()
    outcomes = [results.get_nowait(), results.get_nowait()]
    assert not any(isinstance(value, Exception) for value in outcomes)
    assert sorted(outcomes) == ["committed", "denied"]


@pytest.mark.django_db(transaction=True)
def test_concurrent_outbox_claim_has_one_owner(kernel):
    from ehrfire_core.fhir_store.outbox import claim

    require_postgresql()
    kernel.create()
    barrier = threading.Barrier(2)
    results = queue.Queue()

    def run():
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            results.put(claim())
        except Exception as exc:
            results.put(exc)
        finally:
            close_old_connections()

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)
        assert not thread.is_alive()
    outcomes = [results.get_nowait(), results.get_nowait()]
    assert not any(isinstance(value, Exception) for value in outcomes)
    assert sum(value is not None for value in outcomes) == 1
