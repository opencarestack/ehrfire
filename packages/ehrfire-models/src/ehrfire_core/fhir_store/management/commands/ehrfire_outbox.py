"""Private operator-only, bounded polling; never expose as an HTTP endpoint."""

import json
from datetime import datetime
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError

from ehrfire_core.fhir_store.models import FhirOutboxRetryReceipt
from ehrfire_core.fhir_store.outbox import (
    dispatch_once,
    health,
    load_transport,
    reconcile,
    retry_dead_letter,
)
from ehrfire_core.fhir_store.outbox_retry import RetryConflict, RetryDenied


class Command(BaseCommand):
    help = "Inspect/reconcile EHRFire outbox; delivery requires a reviewed transport."

    def add_arguments(self, parser):
        modes = parser.add_mutually_exclusive_group(required=True)
        modes.add_argument("--status", action="store_true")
        modes.add_argument("--dispatch", action="store_true")
        modes.add_argument("--retry", type=UUID, metavar="EVENT_UUID")
        parser.add_argument("--tenant-id", type=UUID)
        parser.add_argument("--operator-user-id")
        parser.add_argument("--request-id", type=UUID)
        parser.add_argument("--reason", choices=FhirOutboxRetryReceipt.Reason.values)
        parser.add_argument("--expected-dead-lettered-at")
        parser.add_argument("--limit", type=int, default=100)

    def handle(self, *args, **options):
        context = (
            "tenant_id",
            "operator_user_id",
            "request_id",
            "reason",
            "expected_dead_lettered_at",
        )
        if not options["retry"] and any(options[key] is not None for key in context):
            raise CommandError("Operator retry arguments require --retry")
        if options["status"]:
            result = {**health(), "missing_events": reconcile()}
            self.stdout.write(json.dumps(result, default=str, sort_keys=True))
            if result["missing_events"]:
                raise CommandError("Outbox evidence requires reviewed recovery")
        elif options["retry"]:
            if any(options[key] is None for key in context):
                raise CommandError("Retry requires tenant, operator, request, reason and timestamp")
            try:
                observed = datetime.fromisoformat(options["expected_dead_lettered_at"])
            except ValueError, TypeError:
                raise CommandError(
                    "Retry requires an aware ISO-8601 dead-letter timestamp"
                ) from None
            try:
                created = retry_dead_letter(
                    options["retry"],
                    tenant_id=options["tenant_id"],
                    operator_user_id=options["operator_user_id"],
                    request_id=options["request_id"],
                    reason=options["reason"],
                    expected_dead_lettered_at=observed,
                )
            except (RetryDenied, RetryConflict) as exc:
                raise CommandError(str(exc)) from None
            self.stdout.write(
                "Dead letter scheduled for retry; operator receipt committed."
                if created
                else "Retry already recorded; delivery state unchanged."
            )
        else:
            if not 1 <= options["limit"] <= 1000:
                raise CommandError("Limit must be between 1 and 1000")
            transport = load_transport()  # No null/log-only success transport.
            count = 0
            for _ in range(options["limit"]):
                if not dispatch_once(transport):
                    break
                count += 1
            self.stdout.write(f"Delivery attempts: {count}")
