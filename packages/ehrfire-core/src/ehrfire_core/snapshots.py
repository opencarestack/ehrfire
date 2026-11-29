"""Bounded, non-persistent synthetic snapshots. No authentication provider shipped."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol, runtime_checkable
from uuid import UUID, uuid4

from ehrfire_fhir_r5.registry import InvalidFHIRResource, canonical_json, content_hash

from .authorization import Action, AuthorizationRequest, Principal
from .authorization.enforcement import AccessDenied
from .fhir_store.services import read_resource, read_resource_version
from .representation import resource_json
from .transactions import atomic_repository

ID = re.compile(r"[A-Za-z0-9.-]{1,64}\Z")
CATEGORIES = {"Patient": "demographics", "Encounter": "encounter", "Observation": "observations"}


@dataclass(frozen=True)
class WorkloadContext:
    """Verified by a configured authenticator, never deserialized from a request."""

    workload_id: str
    tenant_id: UUID
    principal: Principal
    delegation_id: UUID
    expires_at: datetime
    allowed_types: tuple[str, ...] = ()
    purpose: str = "synthetic-demo"
    schema_version: str = "1.0.0"


@runtime_checkable
class WorkloadAuthenticator(Protocol):
    def authenticate(self, request) -> WorkloadContext: ...
    def is_current(self, context: WorkloadContext) -> bool: ...


def current(authenticator, context):
    try:
        now = datetime.now(UTC)
        if (
            type(context) is not WorkloadContext
            or context.schema_version != "1.0.0"
            or type(context.tenant_id) is not UUID
            or type(context.delegation_id) is not UUID
            or type(context.principal) is not Principal
            or not isinstance(context.workload_id, str)
            or not 1 <= len(context.workload_id) <= 256
            or context.purpose != "synthetic-demo"
            or type(context.allowed_types) is not tuple
            or not context.allowed_types
            or not set(context.allowed_types) <= set(CATEGORIES)
            or context.expires_at.tzinfo is None
            or not now < context.expires_at <= now + timedelta(seconds=30)
            or authenticator.is_current(context) is not True
        ):
            raise AccessDenied()
        return True
    except Exception:
        raise AccessDenied() from None


def validate_request(payload):
    try:
        if (
            type(payload) is not dict
            or not {"schema_version", "patient_id", "categories", "resources"} <= payload.keys()
            or payload.keys()
            - {"schema_version", "patient_id", "encounter_id", "categories", "resources"}
            or payload["schema_version"] != "1.0.0"
            or type(payload["patient_id"]) is not str
            or ID.fullmatch(payload["patient_id"]) is None
            or (
                "encounter_id" in payload
                and (
                    type(payload["encounter_id"]) is not str
                    or ID.fullmatch(payload["encounter_id"]) is None
                )
            )
            or type(payload["categories"]) is not list
            or not payload["categories"]
            or len(payload["categories"]) != len(set(payload["categories"]))
            or not set(payload["categories"]) <= set(CATEGORIES.values())
            or type(payload["resources"]) is not list
            or not 1 <= len(payload["resources"]) <= 20
        ):
            raise ValueError
        seen = set()
        for ref in payload["resources"]:
            if (
                type(ref) is not dict
                or set(ref) != {"resource_type", "logical_id", "version"}
                or ref["resource_type"] not in CATEGORIES
                or CATEGORIES[ref["resource_type"]] not in payload["categories"]
                or type(ref["logical_id"]) is not str
                or ID.fullmatch(ref["logical_id"]) is None
                or type(ref["version"]) is not int
                or not 1 <= ref["version"] <= 2147483647
            ):
                raise ValueError
            key = (ref["resource_type"], ref["logical_id"])
            if key in seen:
                raise ValueError
            seen.add(key)
    except KeyError, TypeError, ValueError:
        raise InvalidFHIRResource("Invalid bounded snapshot request") from None


def _points_to(payload, field, kind, logical_id):
    target = payload.get(field)
    value = target.get("reference") if isinstance(target, dict) else None
    return (
        isinstance(value, str)
        and re.fullmatch(re.escape(f"{kind}/{logical_id}") + r"(?:/_history/[1-9][0-9]*)?", value)
        is not None
    )


def create_snapshot(*, tenant, payload, context, authenticator, correlation_id):
    current(authenticator, context)
    if tenant.pk != context.tenant_id or type(correlation_id) is not UUID:
        raise AccessDenied()
    validate_request(payload)
    if any(ref["resource_type"] not in context.allowed_types for ref in payload["resources"]):
        raise AccessDenied()

    def read(kind, logical_id, version=None):
        if kind not in context.allowed_types:
            raise AccessDenied()
        auth = AuthorizationRequest(
            principal=context.principal,
            tenant_id=context.tenant_id,
            action=Action.READ if version is None else Action.VREAD,
            resource_type=kind,
            logical_id=logical_id,
            version=version,
            purpose=context.purpose,
            correlation_id=correlation_id,
        )
        arguments = {
            "tenant": tenant,
            "resource_type": kind,
            "logical_id": logical_id,
            "authorization": auth,
        }
        stored = (
            read_resource(**arguments)
            if version is None
            else read_resource_version(**arguments, version=version)
        )
        if stored.is_deleted:
            raise AccessDenied()
        return stored

    with atomic_repository() as group:
        group.require_current(lambda: current(authenticator, context))
        read("Patient", payload["patient_id"])  # Authorized anchor, not automatically disclosed.
        encounter = payload.get("encounter_id")
        if encounter and not _points_to(
            read("Encounter", encounter).payload, "subject", "Patient", payload["patient_id"]
        ):
            raise AccessDenied()
        entries, versions = [], []
        for ref in payload["resources"]:
            kind, logical_id = ref["resource_type"], ref["logical_id"]
            stored = read(kind, logical_id, ref["version"])
            if kind == "Patient":
                if logical_id != payload["patient_id"]:
                    raise AccessDenied()
            elif not _points_to(stored.payload, "subject", "Patient", payload["patient_id"]):
                raise AccessDenied()
            if encounter and (
                (kind == "Encounter" and logical_id != encounter)
                or (
                    kind == "Observation"
                    and not _points_to(stored.payload, "encounter", "Encounter", encounter)
                )
            ):
                raise AccessDenied()
            entries.append(
                {"fullUrl": f"urn:uuid:{stored.resource_id}", "resource": resource_json(stored)}
            )
            versions.append({**ref, "content_hash": stored.content_hash})
        bundle = {"resourceType": "Bundle", "type": "collection", "entry": entries}
        decisions = group.decision_evidence()
        if any(
            type(decision[key]) is not str or not 1 <= len(decision[key]) <= 256
            for decision in decisions
            for key in ("policy_version", "authority_revision")
        ):
            raise AccessDenied()
        result = {
            "schema_version": "1.0.0",
            "snapshot_id": str(uuid4()),
            "tenant_id": str(tenant.pk),
            "purpose": context.purpose,
            "correlation_id": str(correlation_id),
            "captured_at": datetime.now(UTC).isoformat(),
            "clinical_approved": False,
            "bundle": bundle,
            "content_hash": content_hash(bundle),
            "versions": versions,
            "authority": {
                "workload_id": context.workload_id,
                "delegation_id": str(context.delegation_id),
                "decisions": decisions,
            },
        }
        if len(canonical_json(result).encode()) > 1_048_576:
            raise InvalidFHIRResource("Snapshot exceeds the response limit")
    return result
