from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Protocol, runtime_checkable
from uuid import UUID, uuid4

SCHEMA_VERSION = "1.1.0"


class Action(StrEnum):
    CREATE = "create"
    READ = "read"
    VREAD = "vread"
    HISTORY = "history"
    SEARCH = "search"
    UPDATE = "update"
    DELETE = "delete"


@dataclass(frozen=True)
class Principal:
    """Server-verified local identity, never deserialized from a client body."""

    subject: str
    kind: str = "human"
    schema_version: str = SCHEMA_VERSION


@dataclass(frozen=True)
class AuthorizationRequest:
    principal: Principal
    tenant_id: UUID
    action: Action
    resource_type: str
    logical_id: str | None = None
    version: int | None = None
    purpose: str = "synthetic-demo"
    correlation_id: UUID = field(default_factory=uuid4)
    evaluated_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    schema_version: str = SCHEMA_VERSION


@dataclass(frozen=True)
class QueryConstraint:
    """Bound tenant/type and optional exact IDs; no SQL or executable predicates.

    None means all IDs *within* this tenant/type; empty tuple means no rows.
    More expressive policies must add a versioned compiler, not silently drop filters.
    """

    tenant_id: UUID
    resource_type: str
    logical_ids: tuple[str, ...] | None = None
    schema_version: str = SCHEMA_VERSION
    # Applied in SQL before materialization. None retains the v1.0 behavior;
    # an empty tuple allows no versions. Version-bound constraints are read-only.
    version_ids: tuple[UUID, ...] | None = None


@dataclass(frozen=True)
class Obligation:
    kind: str
    handler_version: str
    schema_version: str = SCHEMA_VERSION


@dataclass(frozen=True)
class AuthorizationDecision:
    request: AuthorizationRequest
    permit: bool = False
    constraint: QueryConstraint | None = None
    obligations: tuple[Obligation, ...] = ()
    policy_version: str = "deny-all/1"
    authority_revision: str = "0"
    reason_code: str = "denied"
    decision_id: UUID = field(default_factory=uuid4)
    expires_at: datetime | None = None
    schema_version: str = SCHEMA_VERSION


@runtime_checkable
class AuthorizationBackend(Protocol):
    def evaluate(self, request: AuthorizationRequest) -> AuthorizationDecision: ...

    def is_current(self, decision: AuthorizationDecision) -> bool: ...
