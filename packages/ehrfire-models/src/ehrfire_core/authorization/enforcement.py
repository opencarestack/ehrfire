"""Fail-closed settings loader and repository enforcement, without permit caching."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, PermissionDenied
from django.utils.module_loading import import_string
from ehrfire_fhir_r5.catalog import REPOSITORY_TYPES

from .contracts import (
    SCHEMA_VERSION,
    Action,
    AuthorizationBackend,
    AuthorizationDecision,
    AuthorizationRequest,
    Principal,
    QueryConstraint,
)


class AccessDenied(PermissionDenied):
    def __init__(self) -> None:
        super().__init__("Access is not permitted")


class DenyAllBackend:
    def evaluate(self, request: AuthorizationRequest) -> AuthorizationDecision:
        return AuthorizationDecision(request=request)

    def is_current(self, decision: AuthorizationDecision) -> bool:
        return False


def load_backend() -> AuthorizationBackend:
    """Missing selection denies; malformed/failed selection never falls back to allow."""
    path = getattr(settings, "EHRFIRE_AUTHORIZATION_BACKEND", "")
    if not path:
        return DenyAllBackend()
    try:
        backend = import_string(path)()
        if not isinstance(backend, AuthorizationBackend):
            raise TypeError("Invalid backend interface")
        return backend
    except Exception:
        raise ImproperlyConfigured("EHRFire authorization backend could not load") from None


def validate_request(request: AuthorizationRequest) -> None:
    now = datetime.now(UTC)
    if (
        type(request) is not AuthorizationRequest
        or request.schema_version != SCHEMA_VERSION
        or type(request.principal) is not Principal
        or request.principal.schema_version != SCHEMA_VERSION
        or request.principal.kind != "human"
        or not request.principal.subject
        or type(request.action) is not Action
        or request.resource_type not in REPOSITORY_TYPES
        or request.purpose != "synthetic-demo"
        or request.evaluated_at.tzinfo is None
        or not now - timedelta(seconds=30) <= request.evaluated_at <= now
    ):
        raise AccessDenied()


def evaluate(request: AuthorizationRequest) -> tuple[AuthorizationBackend, AuthorizationDecision]:
    try:
        validate_request(request)
        backend = load_backend()
        decision = backend.evaluate(request)
        constraint = decision.constraint
        if (
            type(decision) is not AuthorizationDecision
            or decision.schema_version != SCHEMA_VERSION
            or decision.request != request
            or decision.permit is not True
            or not decision.policy_version
            or not decision.authority_revision
            or decision.obligations != ()  # No clinical obligation/redaction handler is approved.
            or type(constraint) is not QueryConstraint
            or constraint.schema_version != SCHEMA_VERSION
            or constraint.tenant_id != request.tenant_id
            or constraint.resource_type != request.resource_type
            or (
                constraint.version_ids is not None
                and (
                    type(constraint.version_ids) is not tuple
                    or len(constraint.version_ids) > 100
                    or any(type(value) is not UUID for value in constraint.version_ids)
                    or request.action in {Action.CREATE, Action.UPDATE, Action.DELETE}
                )
            )
            or (
                constraint.logical_ids is not None
                and (
                    type(constraint.logical_ids) is not tuple
                    or any(type(value) is not str or not value for value in constraint.logical_ids)
                )
            )
        ):
            raise AccessDenied()
        if request.action != Action.SEARCH and constraint.logical_ids is not None:
            if request.logical_id is None or request.logical_id not in constraint.logical_ids:
                raise AccessDenied()
        ensure_current(backend, decision)
        return backend, decision
    except Exception:
        # No backend exception, policy input or resource existence in API errors/logs.
        raise AccessDenied() from None


def ensure_current(backend: AuthorizationBackend, decision: AuthorizationDecision) -> None:
    try:
        expiry = decision.expires_at
        now = datetime.now(UTC)
        if (
            expiry is None
            or expiry.tzinfo is None
            or not now < expiry <= decision.request.evaluated_at + timedelta(seconds=30)
            or backend.is_current(decision) is not True
        ):
            raise AccessDenied()
    except Exception:
        raise AccessDenied() from None
