"""Synthetic operator transitions; SQLite does not prove PostgreSQL races/guards."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import StringIO
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError, connection, connections, transaction
from django.db.models.deletion import ProtectedError
from django.utils import timezone
from ehrfire_core.fhir_store import outbox
from ehrfire_core.fhir_store.models import (
    FhirAuditEvent,
    FhirEventReceipt,
    FhirOutboxEvent,
    FhirOutboxEventQuerySet,
    FhirOutboxRetryReceipt,
    FhirResourceVersion,
)
from ehrfire_core.fhir_store.outbox_retry import (
    POLICY_VERSION,
    RetryConflict,
    RetryDenied,
    receipt_hash,
    require_retry_scope,
)
from ehrfire_core.tenancy.models import Tenant, TenantMembership
from test_kernel_evidence import kernel as kernel

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def retry_case(kernel, settings):
    settings.EHRFIRE_OUTBOX_RETRY_POLICY = POLICY_VERSION
    user = get_user_model().objects.create_user(username="synthetic-operator")
    membership = TenantMembership.objects.create(
        user=user, tenant=kernel.tenant, role="administrator"
    )
    event = kernel.create().outbox_event
    dead_at = timezone.now()
    FhirOutboxEvent.objects.filter(pk=event.pk).update(
        dead_lettered_at=dead_at, attempts=outbox.MAX_ATTEMPTS, last_error="delivery-failed"
    )
    event.refresh_from_db()
    request = {
        "tenant_id": kernel.tenant.pk,
        "operator_user_id": user.pk,
        "request_id": uuid4(),
        "reason": "transport-restored",
        "expected_dead_lettered_at": dead_at,
    }
    return event, user, membership, request


def retry(case, **changes):
    event, _, _, request = case
    return outbox.retry_dead_letter(event.pk, **{**request, **changes})


def assert_unchanged(case):
    event, _, _, request = case
    event.refresh_from_db()
    assert event.dead_lettered_at == request["expected_dead_lettered_at"]
    assert event.attempts == outbox.MAX_ATTEMPTS
    assert not FhirOutboxRetryReceipt.objects.exists()


@pytest.mark.parametrize("policy", ["", None, False, True, {}, "unknown/1", "tenant-administrator"])
def test_default_missing_or_unknown_policy_denies_before_queries(
    retry_case, settings, policy, django_assert_num_queries
):
    settings.EHRFIRE_OUTBOX_RETRY_POLICY = policy
    with django_assert_num_queries(0), pytest.raises(RetryDenied):
        retry(retry_case)
    assert_unchanged(retry_case)


@pytest.mark.parametrize("revocation", ["tenant", "user", "membership", "role", "no-member"])
def test_fresh_authority_required_even_for_replays(retry_case, revocation):
    event, user, membership, _ = retry_case
    assert retry(retry_case)
    if revocation == "tenant":
        Tenant.objects.filter(pk=event.tenant_id).update(is_active=False)
    elif revocation == "user":
        get_user_model().objects.filter(pk=user.pk).update(is_active=False)
    elif revocation == "membership":
        TenantMembership.objects.filter(pk=membership.pk).update(is_active=False)
    elif revocation == "role":
        TenantMembership.objects.filter(pk=membership.pk).update(role="clinician")
    else:
        outsider = get_user_model().objects.create_superuser(
            username="synthetic-superuser", password=None
        )
        retry_case[3]["operator_user_id"] = outsider.pk
    with pytest.raises(RetryDenied):
        retry(retry_case)
    assert FhirOutboxRetryReceipt.objects.count() == 1


def test_cross_tenant_missing_event_and_unknown_user_are_indistinguishable(retry_case):
    event, user, _, request = retry_case
    other = Tenant.objects.create(slug="synthetic-other", name="Synthetic other")
    TenantMembership.objects.create(user=user, tenant=other, role="administrator")
    messages = []
    for event_id, changes in (
        (event.pk, {"tenant_id": other.pk}),
        (uuid4(), {}),
        (event.pk, {"operator_user_id": "invalid"}),
    ):
        with pytest.raises(RetryDenied) as error:
            outbox.retry_dead_letter(event_id, **{**request, **changes})
        messages.append(str(error.value))
    assert len(set(messages)) == 1
    assert_unchanged(retry_case)


@pytest.mark.parametrize("role", ["clinician", "nurse", "reviewer"])
def test_clinical_or_global_privilege_cannot_authorize_initial_retry(retry_case, role):
    _, user, membership, _ = retry_case
    get_user_model().objects.filter(pk=user.pk).update(is_staff=True, is_superuser=True)
    TenantMembership.objects.filter(pk=membership.pk).update(role=role)
    with pytest.raises(RetryDenied):
        retry(retry_case)
    assert_unchanged(retry_case)


def test_old_event_only_signature_is_not_a_compatibility_bypass(retry_case):
    with pytest.raises(TypeError):
        outbox.retry_dead_letter(retry_case[0].pk)
    assert_unchanged(retry_case)


@pytest.mark.parametrize(
    "changes",
    [
        {"reason": "private free text"},
        {"reason": True},
        {"request_id": "not-uuid"},
        {"tenant_id": "not-uuid"},
        {"operator_user_id": True},
        {"expected_dead_lettered_at": "2026-09-16"},
        {"expected_dead_lettered_at": timezone.datetime(2026, 9, 16)},
    ],
)
def test_strict_request_fields_and_no_free_text(retry_case, changes):
    with pytest.raises(RetryConflict):
        retry(retry_case, **changes)
    assert_unchanged(retry_case)


def test_stale_episode_and_live_or_published_event_never_reset(retry_case):
    event, _, _, request = retry_case
    with pytest.raises(RetryConflict):
        retry(
            retry_case,
            expected_dead_lettered_at=request["expected_dead_lettered_at"] - timedelta(seconds=1),
        )
    for field, value in (
        ("published_at", timezone.now()),
        ("lease_token", uuid4()),
        ("lease_until", timezone.now() - timedelta(seconds=1)),
    ):
        FhirOutboxEvent.objects.filter(pk=event.pk).update(**{field: value})
        with pytest.raises(RetryConflict):
            retry(retry_case)
        FhirOutboxEvent.objects.filter(pk=event.pk).update(**{field: None})
    assert_unchanged(retry_case)


def test_retry_atomic_evidence_content_minimization_and_old_replay(retry_case):
    event, user, membership, request = retry_case
    original = outbox.envelope(event)
    FhirEventReceipt.objects.create(
        consumer="synthetic",
        event_id=event.pk,
        tenant_id=event.tenant_id,
        envelope_hash="a" * 64,
    )
    # Legacy exception strings must not be copied to immutable operator evidence.
    FhirOutboxEvent.objects.filter(pk=event.pk).update(last_error="secret or clinical content")
    assert retry(retry_case)
    receipt = FhirOutboxRetryReceipt.objects.get()
    assert receipt.operator_membership_id == membership.pk
    assert receipt.operator_reference == str(user.pk)
    assert receipt.previous_attempts == outbox.MAX_ATTEMPTS
    assert receipt.previous_error_code == "unclassified"
    assert receipt.record_hash == receipt_hash(receipt)
    assert receipt.policy_version == POLICY_VERSION
    assert str(receipt) == "FhirOutboxRetryReceipt"
    event.refresh_from_db()
    assert event.dead_lettered_at is None and event.attempts == 0
    assert outbox.envelope(event) == original
    assert FhirResourceVersion.objects.count() == FhirAuditEvent.objects.count() == 1
    assert FhirEventReceipt.objects.count() == 1
    assert not retry(retry_case)
    with pytest.raises(RetryConflict):
        retry(retry_case, request_id=uuid4())
    # A lost old ACK must not resurrect a subsequent dead-letter episode.
    new_dead_at = request["expected_dead_lettered_at"] + timedelta(seconds=10)
    FhirOutboxEvent.objects.filter(pk=event.pk).update(
        dead_lettered_at=new_dead_at, attempts=outbox.MAX_ATTEMPTS
    )
    assert not retry(retry_case)
    event.refresh_from_db()
    assert event.dead_lettered_at == new_dead_at and event.attempts == outbox.MAX_ATTEMPTS
    assert retry(retry_case, request_id=uuid4(), expected_dead_lettered_at=new_dead_at)
    assert FhirOutboxRetryReceipt.objects.count() == 2


@pytest.mark.parametrize("conflict", ["actor", "reason", "timestamp", "event"])
def test_idempotency_key_is_bound_to_exact_request(retry_case, kernel, conflict):
    event, _, _, request = retry_case
    assert retry(retry_case)
    if conflict == "actor":
        user = get_user_model().objects.create_user(username="synthetic-second-operator")
        TenantMembership.objects.create(user=user, tenant_id=event.tenant_id, role="administrator")
        request["operator_user_id"] = user.pk
    elif conflict == "reason":
        request["reason"] = "operator-reviewed"
    elif conflict == "timestamp":
        request["expected_dead_lettered_at"] += timedelta(seconds=1)
    else:
        event = kernel.create({"resourceType": "Patient", "id": "synthetic-second"}).outbox_event
    with pytest.raises(RetryConflict):
        outbox.retry_dead_letter(event.pk, **request)
    assert FhirOutboxRetryReceipt.objects.count() == 1


def test_membership_reassignment_does_not_rewrite_original_actor(retry_case):
    _, original_user, membership, _ = retry_case
    assert retry(retry_case)
    user = get_user_model().objects.create_user(username="synthetic-reassigned-operator")
    TenantMembership.objects.filter(pk=membership.pk).update(user=user)
    with pytest.raises(RetryConflict):
        retry(retry_case, operator_user_id=user.pk)
    assert FhirOutboxRetryReceipt.objects.get().operator_reference == str(original_user.pk)


@pytest.mark.parametrize("fault", ["receipt", "reset", "conditional-reset"])
def test_any_write_failure_rolls_back_both_and_clears_scope(retry_case, fault):
    if fault == "receipt":
        context = patch.object(FhirOutboxRetryReceipt, "save", side_effect=RuntimeError("injected"))
    elif fault == "reset":
        context = patch.object(
            FhirOutboxEventQuerySet, "update", side_effect=RuntimeError("injected")
        )
    else:
        context = patch.object(FhirOutboxEventQuerySet, "update", return_value=0)
    with context, pytest.raises((RuntimeError, RetryConflict)):
        retry(retry_case)
    assert_unchanged(retry_case)
    with pytest.raises(RetryDenied):
        require_retry_scope(FhirOutboxRetryReceipt())


def test_nested_transaction_cannot_report_commit_success(retry_case):
    with transaction.atomic(), pytest.raises(RuntimeError, match="commit boundary"):
        retry(retry_case)
    assert_unchanged(retry_case)


def test_receipts_are_append_only_and_cannot_be_inserted_outside_service(retry_case):
    with pytest.raises(RetryDenied):
        FhirOutboxRetryReceipt.objects.create()
    with pytest.raises(TypeError):
        FhirOutboxRetryReceipt.objects.bulk_create([])
    assert retry(retry_case)
    receipt = FhirOutboxRetryReceipt.objects.get()
    for action in (
        lambda: receipt.save(),
        lambda: receipt.delete(),
        lambda: FhirOutboxRetryReceipt.objects.update(reason="operator-reviewed"),
        lambda: FhirOutboxRetryReceipt.objects.all().delete(),
        lambda: FhirOutboxRetryReceipt.objects.bulk_update([receipt], ["reason"]),
    ):
        with pytest.raises(TypeError, match="append-only"):
            action()
    with pytest.raises(ProtectedError):
        retry_case[2].delete()


def test_hash_detects_sqlite_tampering_on_replay(retry_case):
    if connection.vendor != "sqlite":
        pytest.skip("PostgreSQL rejects this tamper before replay")
    assert retry(retry_case)
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE emrfire_fhir_store_fhiroutboxretryreceipt SET record_hash = %s", ["0" * 64]
        )
    with pytest.raises(RetryConflict):
        retry(retry_case)


def test_operator_command_requires_context_and_has_safe_replay_output(retry_case):
    event, user, _, request = retry_case
    args = ["--retry", str(event.pk)]
    with pytest.raises(CommandError, match="requires tenant"):
        call_command("ehrfire_outbox", *args)
    with pytest.raises(CommandError, match="require --retry"):
        call_command("ehrfire_outbox", "--status", "--tenant-id", str(event.tenant_id))
    args += [
        "--tenant-id",
        str(event.tenant_id),
        "--operator-user-id",
        str(user.pk),
        "--request-id",
        str(request["request_id"]),
        "--reason",
        request["reason"],
        "--expected-dead-lettered-at",
        request["expected_dead_lettered_at"].isoformat(),
    ]
    output = StringIO()
    call_command("ehrfire_outbox", *args, stdout=output)
    call_command("ehrfire_outbox", *args, stdout=output)
    assert "receipt committed" in output.getvalue()
    assert "delivery state unchanged" in output.getvalue()
    assert str(event.pk) not in output.getvalue()
    assert str(request["request_id"]) not in output.getvalue()
    for invalid in ("private data", "2026-09-16T00:00:00"):
        with pytest.raises(CommandError):
            call_command("ehrfire_outbox", *[*args[:-1], invalid], stdout=output)


def test_postgresql_rejects_unaudited_reset_and_evidence_mutation(retry_case):
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL trigger execution requires PostgreSQL")
    event = retry_case[0]
    with pytest.raises(DatabaseError), transaction.atomic():
        FhirOutboxEvent.objects.filter(pk=event.pk).update(dead_lettered_at=None, attempts=0)
    assert_unchanged(retry_case)
    assert retry(retry_case)
    for sql in (
        "DELETE FROM emrfire_fhir_store_fhiroutboxretryreceipt",
        "UPDATE emrfire_fhir_store_fhiroutboxretryreceipt SET previous_attempts = 0",
    ):
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql)


def test_postgresql_concurrent_retries_commit_one_receipt(retry_case):
    if connection.vendor != "postgresql":
        pytest.skip("Row-lock concurrency acceptance requires PostgreSQL")
    barrier = Barrier(2, timeout=10)

    def run():
        try:
            barrier.wait()
            return retry(retry_case)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: run(), range(2)))
    assert sorted(results) == [False, True]
    assert FhirOutboxRetryReceipt.objects.count() == 1
