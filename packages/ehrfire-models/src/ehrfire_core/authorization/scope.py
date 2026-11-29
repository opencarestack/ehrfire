"""Transaction-local policy context; no reusable permit or asynchronous propagation."""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass, field, replace

from django.db import connection

from .contracts import Action, AuthorizationBackend, AuthorizationDecision
from .enforcement import AccessDenied, ensure_current, evaluate


@dataclass
class PolicyScope:
    backend: AuthorizationBackend
    decision: AuthorizationDecision
    references: list[tuple[AuthorizationBackend, AuthorizationDecision]] = field(
        default_factory=list
    )

    validation_reports: dict[str, dict] = field(default_factory=dict)

    def check(self) -> None:
        from ehrfire_core.fhir_store.validation import ensure_reports_current

        ensure_reports_current(self.validation_reports.values())
        ensure_current(self.backend, self.decision)
        for backend, decision in self.references:
            ensure_current(backend, decision)

    def reference(self, resource_type: str, logical_id: str, version: int | None):
        request = replace(
            self.decision.request,
            action=Action.VREAD if version is not None else Action.READ,
            resource_type=resource_type,
            logical_id=logical_id,
            version=version,
        )
        # Evaluate before looking up existence; target policies are never inferred
        # from permission on the source. Recheck all decisions before commit.
        result = evaluate(request)
        self.references.append(result)
        return result[1].constraint


active_scope: ContextVar[PolicyScope | None] = ContextVar("ehrfire_policy_scope", default=None)


def current_scope() -> PolicyScope:
    scope = active_scope.get()
    if scope is None or not connection.in_atomic_block:
        raise AccessDenied()
    return scope
