"""EHR-owned polling delivery with fenced leases and at-least-once semantics.

No broker, HTTP route or Pipeline task is implicitly selected. A reviewed private
transport must acknowledge durable acceptance and authenticate its own peer.
Publish outside the DB transaction. Lost acknowledgements cause safe redelivery,
not silent loss; consumers deduplicate event IDs in their local transaction.
"""

from __future__ import annotations

import copy
import re
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol, runtime_checkable

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import connection, transaction
from django.db.models import Count, F, Min, Q
from django.utils import timezone
from django.utils.module_loading import import_string

from ehrfire_core.events import EVENT_TYPES, schema_version_for, validate_event

from .integrity import digest
from .models import FhirEventReceipt, FhirOutboxEvent, FhirResourceVersion
from .outbox_retry import retry_dead_letter as retry_dead_letter

MAX_ATTEMPTS = 8
LEASE_SECONDS = 60


@runtime_checkable
class EventTransport(Protocol):
    def publish(self, envelope: dict, *, timeout_seconds: int) -> bool:
        """Return exactly True only after durable authenticated acceptance."""
        ...


def load_transport() -> EventTransport:
    try:
        selected = getattr(settings, "EHRFIRE_EVENT_TRANSPORT", "")
        if not selected:
            raise ValueError
        transport = import_string(selected)()
        if not isinstance(transport, EventTransport) or not callable(transport.publish):
            raise ValueError
        return transport
    except Exception:
        raise ImproperlyConfigured("EHRFire event transport is not configured or invalid") from None


def envelope(event: FhirOutboxEvent) -> dict:
    # Do not load JSON payloads, patient logical IDs, actor or policy into delivery.
    version = FhirResourceVersion.objects.values(
        "resource_id",
        "version",
        "is_deleted",
        "request_id",
        "resource__tenant_id",
        "resource__resource_type",
    ).get(pk=event.version_id)
    expected = (
        "delete" if version["is_deleted"] else "create" if version["version"] == 1 else "update"
    )
    if (
        version["resource_id"] != event.resource_id
        or version["resource__tenant_id"] != event.tenant_id
        or event.event_type != expected
    ):
        raise ValueError("Inconsistent outbox identity")
    value = {
        "schema_version": schema_version_for(version["resource__resource_type"]),
        "event_type": dict(zip(("create", "update", "delete"), EVENT_TYPES, strict=True))[
            event.event_type
        ],
        "event_id": str(event.pk),
        "tenant_id": str(event.tenant_id),
        "resource_id": str(event.resource_id),
        "version_id": str(event.version_id),
        "correlation_id": str(version["request_id"]),
        "resource_type": version["resource__resource_type"],
        "version": version["version"],
        "occurred_at": event.occurred_at.isoformat(),
        "classification": "restricted-identifiers",
    }
    validate_event(value)
    return value


@dataclass(frozen=True)
class Claim:
    event_id: uuid.UUID
    lease_token: uuid.UUID
    envelope: dict


def claim() -> Claim | None:
    if connection.in_atomic_block:
        raise RuntimeError("Outbox claims require a committed transaction boundary")
    now = timezone.now()
    with transaction.atomic():
        candidates = FhirOutboxEvent.objects.filter(
            published_at__isnull=True,
            dead_lettered_at__isnull=True,
            next_attempt_at__lte=now,
        ).filter(Q(lease_until__isnull=True) | Q(lease_until__lte=now))
        # A worker can crash on its last attempt before recording failure.
        candidates.filter(attempts__gte=MAX_ATTEMPTS).update(
            dead_lettered_at=now,
            lease_token=None,
            lease_until=None,
            last_error="attempts-exhausted",
        )
        candidates = candidates.filter(attempts__lt=MAX_ATTEMPTS)
        candidates = candidates.select_for_update(
            skip_locked=connection.features.has_select_for_update_skip_locked
        )
        event = candidates.order_by("occurred_at", "pk").first()
        if event is None:
            return None
        token = uuid.uuid4()
        # Conditional update also fences SQLite diagnostics (not race evidence).
        updated = candidates.filter(pk=event.pk, attempts=event.attempts).update(
            lease_token=token,
            lease_until=now + timedelta(seconds=LEASE_SECONDS),
            attempts=F("attempts") + 1,
        )
        if updated != 1:
            return None
        try:
            value = envelope(event)
        except ValueError, TypeError, KeyError, AttributeError:
            FhirOutboxEvent.objects.filter(pk=event.pk).update(
                dead_lettered_at=now,
                lease_token=None,
                lease_until=None,
                last_error="invalid-envelope",
            )
            return None
        return Claim(event.pk, token, value)


def finish(claimed: Claim, *, accepted: bool) -> bool:
    now = timezone.now()
    with transaction.atomic():
        event = (
            FhirOutboxEvent.objects.select_for_update()
            .filter(
                pk=claimed.event_id,
                lease_token=claimed.lease_token,
                lease_until__gt=now,
                published_at__isnull=True,
                dead_lettered_at__isnull=True,
            )
            .first()
        )
        if event is None:
            return False
        changes = {"lease_token": None, "lease_until": None}
        if accepted is True:
            changes.update(published_at=now, last_error="")
        else:
            changes["last_error"] = "delivery-failed"  # Never store exception/response text.
            if event.attempts >= MAX_ATTEMPTS:
                changes["dead_lettered_at"] = now
            else:
                changes["next_attempt_at"] = now + timedelta(seconds=min(2**event.attempts, 300))
        FhirOutboxEvent.objects.filter(pk=event.pk, lease_token=claimed.lease_token).update(
            **changes
        )
        return True


def dispatch_once(transport: EventTransport) -> bool:
    claimed = claim()
    if claimed is None:
        return False
    try:
        accepted = transport.publish(copy.deepcopy(claimed.envelope), timeout_seconds=20) is True
    except Exception:
        accepted = False
    finish(claimed, accepted=accepted)
    return True


def health() -> dict:
    """Aggregate counts/times only, suitable for a private operator monitor."""
    return FhirOutboxEvent.objects.aggregate(
        pending=Count("pk", filter=Q(published_at__isnull=True, dead_lettered_at__isnull=True)),
        dead_letters=Count("pk", filter=Q(dead_lettered_at__isnull=False)),
        published=Count("pk", filter=Q(published_at__isnull=False)),
        expired_leases=Count(
            "pk", filter=Q(lease_until__lte=timezone.now(), published_at__isnull=True)
        ),
        oldest_pending=Min("occurred_at", filter=Q(published_at__isnull=True)),
    )


def reconcile() -> int:
    """Report missing required events without inventing lost historical event IDs.

    Resource/outbox creation is atomic. A missing row indicates privileged damage
    or unreviewed legacy state; fail health and recover from reviewed backups.
    """
    return FhirResourceVersion.objects.filter(outbox_event__isnull=True).count()


def consume_event(value: dict, *, tenant_id: uuid.UUID, consumer: str, handler) -> bool:
    """Internal authenticated adapter only; True=new local commit, False=replay.

    Caller must authenticate the producer and bind tenant independently of the
    body. Handler effects and receipt use this same DB; do not do network I/O.
    Event receipt is not a grant to fetch or mutate clinical content.
    """
    if connection.in_atomic_block:
        raise RuntimeError("Consumer acknowledgement requires its own commit boundary")
    validate_event(value)
    if (
        type(tenant_id) is not uuid.UUID
        or type(consumer) is not str
        or not callable(handler)
        or str(tenant_id) != value["tenant_id"]
        or re.fullmatch(r"[a-z][a-z0-9._-]{0,79}", consumer) is None
    ):
        raise ValueError("Invalid event consumer context")
    copied = copy.deepcopy(value)
    envelope_hash = digest(copied)
    with transaction.atomic():
        receipt, created = FhirEventReceipt.objects.get_or_create(
            consumer=consumer,
            event_id=value["event_id"],
            defaults={"tenant_id": tenant_id, "envelope_hash": envelope_hash},
        )
        if receipt.tenant_id != tenant_id or receipt.envelope_hash != envelope_hash:
            raise ValueError("Conflicting event receipt")
        if created:
            handler(copied)
        return created
