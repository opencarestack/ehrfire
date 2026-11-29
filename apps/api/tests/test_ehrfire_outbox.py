"""Crash/replay state-machine diagnostics, with no network success stand-in."""

import copy
import json
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.db import transaction
from django.utils import timezone
from ehrfire_core import events
from ehrfire_core.fhir_store import outbox
from ehrfire_core.fhir_store.models import FhirEventReceipt, FhirOutboxEvent
from ehrfire_core.fhir_store.outbox_retry import POLICY_VERSION
from ehrfire_core.tenancy.models import TenantMembership
from test_kernel_evidence import kernel as kernel

pytestmark = pytest.mark.django_db(transaction=True)


def test_generated_contract_is_current_and_content_free(kernel):
    version = kernel.create()
    event = version.outbox_event
    value = outbox.envelope(event)
    events.validate_event(value)
    assert set(value) == set(events.event_schema()["required"])
    assert value["version_id"] == str(version.pk)
    assert value["event_type"] == "EhrResourceCreated"
    assert (
        not {"logical_id", "patient", "payload", "token", "actor", "source", "url"} & value.keys()
    )
    path = Path(events.__file__).with_name("schemas") / "resource-change-v1.json"
    assert path.read_text() == json.dumps(events.event_schema(), indent=2, sort_keys=True) + "\n"
    for change in (
        {"schema_version": "2"},
        {"version": True},
        {"version": 2},
        {"clinical_content": "forbidden"},
        {"tenant_id": "not-uuid"},
        {"occurred_at": "2026-09-15"},
        {"event_type": "ConsentChanged"},
    ):
        with pytest.raises(ValueError, match="Invalid EHRFire"):
            events.validate_event({**value, **change})


def test_unconfigured_transport_and_uncommitted_delivery_fail_closed(kernel, settings):
    settings.EHRFIRE_EVENT_TRANSPORT = ""
    with pytest.raises(ImproperlyConfigured):
        outbox.load_transport()
    settings.EHRFIRE_EVENT_TRANSPORT = "missing.module.Transport"
    with pytest.raises(ImproperlyConfigured, match="not configured or invalid"):
        outbox.load_transport()
    transport = Mock()
    with pytest.raises(RuntimeError, match="committed"), transaction.atomic():
        kernel.create()
        outbox.dispatch_once(transport)
    assert not transport.publish.called
    assert not FhirOutboxEvent.objects.exists()


def test_expired_lease_is_reclaimed_and_stale_owner_cannot_ack(kernel):
    kernel.create()
    first = outbox.claim()
    assert first is not None
    assert outbox.claim() is None
    FhirOutboxEvent.objects.filter(pk=first.event_id).update(
        lease_until=timezone.now() - timedelta(seconds=1)
    )
    second = outbox.claim()
    assert second is not None
    assert first.envelope == second.envelope
    assert first.lease_token != second.lease_token
    assert not outbox.finish(first, accepted=True)
    assert outbox.finish(second, accepted=True)
    assert outbox.claim() is None
    event = FhirOutboxEvent.objects.get(pk=second.event_id)
    assert event.attempts == 2
    assert event.published_at is not None
    assert event.lease_token is None


def test_failure_backoff_dead_letter_safe_errors_and_operator_retry(kernel, settings):
    settings.EHRFIRE_OUTBOX_RETRY_POLICY = POLICY_VERSION
    operator = get_user_model().objects.create_user(username="synthetic-outbox-operator")
    TenantMembership.objects.create(tenant=kernel.tenant, user=operator, role="administrator")
    kernel.create()
    transport = Mock()
    transport.publish.side_effect = RuntimeError(
        "secret-token clinical content must never be stored"
    )
    for attempt in range(1, outbox.MAX_ATTEMPTS + 1):
        assert outbox.dispatch_once(transport)
        event = FhirOutboxEvent.objects.get()
        assert event.attempts == attempt
        assert event.last_error == "delivery-failed"
        if attempt < outbox.MAX_ATTEMPTS:
            assert event.next_attempt_at > timezone.now()
            assert outbox.claim() is None
            FhirOutboxEvent.objects.filter(pk=event.pk).update(next_attempt_at=timezone.now())
    assert event.dead_lettered_at is not None
    assert outbox.health()["dead_letters"] == 1
    request = {
        "tenant_id": kernel.tenant.pk,
        "operator_user_id": operator.pk,
        "request_id": uuid4(),
        "reason": "transport-restored",
        "expected_dead_lettered_at": event.dead_lettered_at,
    }
    assert outbox.retry_dead_letter(event.pk, **request)
    assert not outbox.retry_dead_letter(event.pk, **request)
    original = outbox.envelope(event)
    retry = outbox.claim()
    assert retry.envelope == original
    assert outbox.finish(retry, accepted=True)


def test_crashed_final_attempt_is_dead_lettered_on_reconciliation(kernel):
    kernel.create()
    event = FhirOutboxEvent.objects.get()
    FhirOutboxEvent.objects.filter(pk=event.pk).update(attempts=outbox.MAX_ATTEMPTS - 1)
    assert outbox.claim()
    FhirOutboxEvent.objects.filter(pk=event.pk).update(
        lease_until=timezone.now() - timedelta(seconds=1)
    )
    assert outbox.claim() is None
    event.refresh_from_db()
    assert event.dead_lettered_at is not None
    assert event.last_error == "attempts-exhausted"


def test_lost_ack_redelivery_commits_one_consumer_effect(kernel):
    kernel.create()
    first = outbox.claim()
    handler = Mock()
    assert outbox.consume_event(
        first.envelope, tenant_id=kernel.tenant.pk, consumer="synthetic", handler=handler
    )
    # Consumer committed, but publisher process died before recording the ACK.
    FhirOutboxEvent.objects.filter(pk=first.event_id).update(
        lease_until=timezone.now() - timedelta(seconds=1)
    )
    replay = outbox.claim()
    assert not outbox.consume_event(
        replay.envelope, tenant_id=kernel.tenant.pk, consumer="synthetic", handler=handler
    )
    assert handler.call_count == 1
    assert FhirEventReceipt.objects.count() == 1
    assert outbox.finish(replay, accepted=True)
    assert outbox.reconcile() == 0


def test_receipt_handler_rollback_conflict_and_tenant_binding(kernel):
    kernel.create()
    value = outbox.claim().envelope
    handler = Mock(side_effect=RuntimeError("injected"))
    with pytest.raises(RuntimeError):
        outbox.consume_event(
            value, tenant_id=kernel.tenant.pk, consumer="synthetic", handler=handler
        )
    assert not FhirEventReceipt.objects.exists()
    handler.side_effect = None
    with pytest.raises(ValueError, match="context"):
        outbox.consume_event(value, tenant_id=uuid4(), consumer="synthetic", handler=handler)
    assert not FhirEventReceipt.objects.exists()
    assert outbox.consume_event(
        value, tenant_id=kernel.tenant.pk, consumer="synthetic", handler=handler
    )
    changed = copy.deepcopy(value)
    changed["resource_id"] = str(uuid4())
    with pytest.raises(ValueError, match="Conflicting"):
        outbox.consume_event(
            changed, tenant_id=kernel.tenant.pk, consumer="synthetic", handler=handler
        )
    with pytest.raises(RuntimeError, match="commit boundary"), transaction.atomic():
        outbox.consume_event(value, tenant_id=kernel.tenant.pk, consumer="second", handler=handler)


def test_only_exact_durable_ack_counts_and_status_is_aggregate(kernel, capsys):
    kernel.create()
    transport = Mock()
    transport.publish.return_value = "yes"
    assert outbox.dispatch_once(transport)
    assert FhirOutboxEvent.objects.get().published_at is None
    call_command("ehrfire_outbox", "--status")
    report = json.loads(capsys.readouterr().out)
    assert report["pending"] == 1
    assert report["missing_events"] == 0
    assert "tenant_id" not in report
