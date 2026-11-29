"""Tenant-scoped, audited operator retry, never a clinical authorization grant.

Only trusted administrative callers may supply a user ID. This module does not
authenticate a shell operator, accept HTTP requests, or configure a transport.
"""

from __future__ import annotations

from contextvars import ContextVar
from datetime import UTC, datetime
from uuid import UUID

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.utils import timezone

from ehrfire_core.tenancy.models import Tenant, TenantMembership

from .integrity import digest
from .models import FhirOutboxEvent, FhirOutboxRetryReceipt

POLICY_VERSION = "tenant-administrator/1.0.0"
_retry_scope = ContextVar("ehrfire_outbox_retry_scope", default=None)
_ERROR_CODES = frozenset({"delivery-failed", "attempts-exhausted", "invalid-envelope"})


class RetryDenied(PermissionError):
    def __init__(self) -> None:
        super().__init__("Outbox retry is unavailable or not authorized")


class RetryConflict(ValueError):
    def __init__(self) -> None:
        super().__init__("Outbox retry conflicts with current state or prior evidence")


def require_retry_scope(receipt: FhirOutboxRetryReceipt) -> None:
    if not connection.in_atomic_block or _retry_scope.get() != (
        receipt.tenant_id,
        receipt.event_id,
        receipt.request_id,
        receipt.operator_membership_id,
    ):
        raise RetryDenied()


def receipt_hash(receipt: FhirOutboxRetryReceipt) -> str:
    """Versioned local integrity checksum; not a signature or independent checkpoint."""
    return digest(
        {
            "schema_version": "ehrfire.outbox-retry/1.0.0",
            "id": str(receipt.pk),
            "tenant_id": str(receipt.tenant_id),
            "event_id": str(receipt.event_id),
            "operator_membership_id": str(receipt.operator_membership_id),
            "operator_reference": receipt.operator_reference,
            "request_id": str(receipt.request_id),
            "reason": receipt.reason,
            "policy_version": receipt.policy_version,
            "previous_dead_lettered_at": receipt.previous_dead_lettered_at.astimezone(
                UTC
            ).isoformat(),
            "previous_attempts": receipt.previous_attempts,
            "previous_error_code": receipt.previous_error_code,
            "recorded_at": receipt.recorded_at.astimezone(UTC).isoformat(),
        }
    )


def retry_dead_letter(
    event_id: UUID,
    *,
    tenant_id: UUID,
    operator_user_id: str | int | UUID,
    request_id: UUID,
    reason: str,
    expected_dead_lettered_at: datetime,
) -> bool:
    """True = committed reset + receipt; False = identical authorized replay.

    All requests, including replays, require fresh active user/tenant/admin
    membership. Locks serialize retry requests and ordinary updates to these
    rows on PostgreSQL. The caller must not wrap this in another transaction.
    No cached user/permission object, superuser shortcut or tenant inference.
    """
    if getattr(settings, "EHRFIRE_OUTBOX_RETRY_POLICY", "") != POLICY_VERSION:
        raise RetryDenied()
    if connection.in_atomic_block:
        raise RuntimeError("Outbox retry requires its own commit boundary")
    if (
        any(type(value) is not UUID for value in (event_id, tenant_id, request_id))
        or type(operator_user_id) is bool
        or type(reason) is not str
        or reason not in FhirOutboxRetryReceipt.Reason.values
        or type(expected_dead_lettered_at) is not datetime
        or timezone.is_naive(expected_dead_lettered_at)
    ):
        raise RetryConflict()
    with transaction.atomic():
        tenant = Tenant.objects.select_for_update().filter(pk=tenant_id, is_active=True).first()
        if tenant is None:
            raise RetryDenied()
        try:
            user = get_user_model().objects.select_for_update().get(pk=operator_user_id)
        except get_user_model().DoesNotExist, ValueError, TypeError, ValidationError:
            raise RetryDenied() from None
        if not user.is_active:
            raise RetryDenied()
        membership = (
            TenantMembership.objects.select_for_update()
            .filter(
                user=user,
                tenant=tenant,
                is_active=True,
                role=TenantMembership.Role.ADMINISTRATOR,
            )
            .first()
        )
        if membership is None:
            raise RetryDenied()
        # Bind tenant before resolving the target: no cross-tenant existence oracle.
        event = (
            FhirOutboxEvent.objects.select_for_update().filter(pk=event_id, tenant=tenant).first()
        )
        if event is None:
            raise RetryDenied()
        receipt = FhirOutboxRetryReceipt.objects.filter(
            tenant=tenant, request_id=request_id
        ).first()
        if receipt is not None:
            if (
                receipt.event_id != event_id
                or receipt.operator_membership_id != membership.pk
                or receipt.operator_reference != str(user.pk)
                or receipt.reason != reason
                or receipt.previous_dead_lettered_at != expected_dead_lettered_at
                or receipt.policy_version != POLICY_VERSION
                or receipt.record_hash != receipt_hash(receipt)
            ):
                raise RetryConflict()
            return False  # Never reset a later dead-letter episode on old-request replay.
        if (
            event.dead_lettered_at != expected_dead_lettered_at
            or event.published_at is not None
            or event.lease_token is not None
            or event.lease_until is not None
            or event.retries.filter(previous_dead_lettered_at=expected_dead_lettered_at).exists()
        ):
            raise RetryConflict()
        receipt = FhirOutboxRetryReceipt(
            tenant=tenant,
            event=event,
            operator_membership=membership,
            operator_reference=str(user.pk),
            request_id=request_id,
            reason=reason,
            policy_version=POLICY_VERSION,
            previous_dead_lettered_at=event.dead_lettered_at,
            previous_attempts=event.attempts,
            # Never propagate legacy exception text into immutable audit evidence.
            previous_error_code=event.last_error
            if event.last_error in _ERROR_CODES
            else "unclassified",
        )
        receipt.record_hash = receipt_hash(receipt)
        token = _retry_scope.set((tenant_id, event_id, request_id, membership.pk))
        try:
            receipt.save(force_insert=True)
            changed = FhirOutboxEvent.objects.filter(
                pk=event_id,
                tenant=tenant,
                dead_lettered_at=expected_dead_lettered_at,
                attempts=receipt.previous_attempts,
                published_at__isnull=True,
                lease_token__isnull=True,
                lease_until__isnull=True,
            ).update(
                dead_lettered_at=None,
                attempts=0,
                next_attempt_at=timezone.now(),
                lease_token=None,
                lease_until=None,
                last_error="operator-retry",
            )
            if changed != 1:
                raise RetryConflict()
        finally:
            _retry_scope.reset(token)
    return True
