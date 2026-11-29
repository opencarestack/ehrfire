from __future__ import annotations

import copy
import hashlib
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from django.db import IntegrityError, models, transaction
from django.db.models import F
from django.utils import timezone
from ehrfire_fhir_r5 import (
    canonical_json,
    content_hash,
    extract_search_values,
)
from ehrfire_fhir_r5.catalog import REPOSITORY_TYPES, SEARCH_PARAMETERS
from ehrfire_fhir_r5.registry import InvalidFHIRResource, profile_canonicals

from ehrfire_core.authorization import Action, QueryConstraint
from ehrfire_core.authorization.repository import protected
from ehrfire_core.authorization.scope import current_scope
from ehrfire_core.fhir_store.integrity import (
    GENESIS,
    audit_digest,
    audit_resource,
    policy_evidence,
    seal_version,
    verify_version,
)
from ehrfire_core.fhir_store.models import (
    DELETION_CONTENT_HASH,
    FhirAuditEvent,
    FhirIdempotencyRecord,
    FhirOutboxEvent,
    FhirResource,
    FhirResourceVersion,
    FhirSearchDate,
    FhirSearchReference,
    FhirSearchString,
    FhirSearchToken,
)
from ehrfire_core.fhir_store.references import ensure_no_incoming, index_references, resolve
from ehrfire_core.fhir_store.relationships import index_relationships
from ehrfire_core.fhir_store.validation import validate_resource
from ehrfire_core.tenancy.models import Tenant

SUPPORTED_SEARCH_PARAMETERS = {
    kind: frozenset(parameters) for kind, parameters in SEARCH_PARAMETERS.items()
}
LOCAL_REFERENCE_PATTERN = re.compile(
    r"^(?P<resource_type>" + "|".join(REPOSITORY_TYPES) + r")/"
    r"(?P<logical_id>[A-Za-z0-9\-.]{1,64})"
    r"(?:/_history/(?P<version>[1-9][0-9]*))?$"
)
FHIR_ID_PATTERN = re.compile(r"^[A-Za-z0-9\-.]{1,64}$")
IDEMPOTENCY_KEY_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:~\-]{7,127}$")


class ResourceNotFound(LookupError):
    pass


class ResourceConflict(RuntimeError):
    pass


class VersionConflict(ResourceConflict):
    """An If-Match precondition failed, distinct from an identity/replay conflict."""


class UnsupportedSearch(ValueError):
    pass


@dataclass(frozen=True)
class CreateResourceResult:
    version: FhirResourceVersion
    replayed: bool


def _actor_reference(actor: object | None) -> str:
    if actor is None:
        return ""
    actor_id = getattr(actor, "pk", None)
    return f"User/{actor_id}" if actor_id is not None else ""


def _prepare_payload(
    payload: Mapping[str, Any], *, resource_type: str, logical_id: str | None
) -> tuple[str, dict[str, Any]]:
    prepared = copy.deepcopy(dict(payload))
    prepared_id = logical_id or prepared.get("id") or str(uuid.uuid4())
    if not isinstance(prepared_id, str) or FHIR_ID_PATTERN.fullmatch(prepared_id) is None:
        raise InvalidFHIRResource("FHIR resource id is invalid")
    prepared["id"] = prepared_id
    return prepared_id, validate_resource(
        prepared,
        expected_type=resource_type,
        expected_id=prepared_id,
    )


def _index_version(version: FhirResourceVersion) -> None:
    for value in extract_search_values(version.payload):
        if value.kind == "token":
            FhirSearchToken.objects.create(
                version=version,
                parameter=value.parameter,
                system=value.system,
                code=value.value,
            )
        elif value.kind == "string":
            FhirSearchString.objects.create(
                version=version,
                parameter=value.parameter,
                value=value.value,
            )
        elif value.kind == "reference":
            FhirSearchReference.objects.create(
                version=version,
                parameter=value.parameter,
                reference=value.value,
            )
        elif value.kind == "date":
            FhirSearchDate.objects.create(
                version=version,
                parameter=value.parameter,
                start_value=value.value,
                end_value=value.end_value,
            )


def _contained_ids(payload: Mapping[str, Any]) -> set[str]:
    contained = payload.get("contained", [])
    if not isinstance(contained, list):
        return set()
    identifiers: set[str] = set()
    for resource in contained:
        if not isinstance(resource, Mapping):
            continue
        logical_id = resource.get("id")
        if not isinstance(logical_id, str) or FHIR_ID_PATTERN.fullmatch(logical_id) is None:
            raise InvalidFHIRResource("Contained resources require a valid id")
        if logical_id in identifiers:
            raise InvalidFHIRResource("Contained resource ids must be unique")
        identifiers.add(logical_id)
    return identifiers


def _record_outbox_event(
    resource: FhirResource,
    version: FhirResourceVersion,
    event_type: str,
) -> FhirOutboxEvent:
    """Write a payload-free event in the resource mutation transaction."""
    return FhirOutboxEvent.objects.create(
        tenant=resource.tenant,
        resource=resource,
        version=version,
        event_type=event_type,
    )


def _append_version(
    resource: FhirResource,
    payload: Mapping[str, Any],
    *,
    actor: object | None,
    request_id: uuid.UUID | None,
    provenance_reference: str,
    resolutions: list,
) -> FhirResourceVersion:
    next_version = resource.current_version + 1
    effective_request_id = request_id or uuid.uuid4()
    version = FhirResourceVersion(
        resource=resource,
        version=next_version,
        payload=dict(payload),
        profiles=list(profile_canonicals(payload)),
        content_hash=content_hash(payload),
        actor_reference=_actor_reference(actor),
        request_id=effective_request_id,
        provenance_reference=provenance_reference,
    )
    seal_version(version, resolutions)
    version.save(force_insert=True)
    index_references(version, resolutions)
    index_relationships(version, resolutions)
    _index_version(version)
    resource.current_version = next_version
    resource.save(update_fields=["current_version", "updated_at"])
    record_audit_event(
        tenant=resource.tenant,
        action=(
            FhirAuditEvent.Action.CREATE if next_version == 1 else FhirAuditEvent.Action.UPDATE
        ),
        resource_type=resource.resource_type,
        version=version,
        actor=actor,
        request_id=effective_request_id,
    )
    _record_outbox_event(
        resource,
        version,
        (
            FhirOutboxEvent.EventType.CREATE
            if next_version == 1
            else FhirOutboxEvent.EventType.UPDATE
        ),
    )
    return version


def record_audit_event(
    *,
    tenant: Tenant,
    action: str,
    resource_type: str,
    version: FhirResourceVersion | None = None,
    actor: object | None = None,
    request_id: uuid.UUID | None = None,
) -> FhirAuditEvent:
    """Append an audit event without copying clinical payload content."""
    scope = current_scope()
    if scope.decision.request.tenant_id != tenant.pk:
        from ehrfire_core.authorization.enforcement import AccessDenied

        raise AccessDenied()
    previous = (
        FhirAuditEvent.objects.filter(tenant=tenant, sequence__gt=0).order_by("-sequence").first()
    )
    if previous is not None and audit_digest(previous) != previous.record_hash:
        from ehrfire_core.fhir_store.integrity import IntegrityFailure

        raise IntegrityFailure()
    event = FhirAuditEvent(
        tenant=tenant,
        action=action,
        resource_type=resource_type,
        logical_id=version.resource.logical_id if version is not None else "",
        version=version,
        actor_reference=_actor_reference(actor),
        request_id=request_id or uuid.uuid4(),
        sequence=previous.sequence + 1 if previous is not None else 1,
        previous_hash=previous.record_hash if previous is not None else GENESIS,
        policy=policy_evidence(),
    )
    event.fhir = audit_resource(event)
    event.record_hash = audit_digest(event)
    event.save(force_insert=True)
    return event


@protected(Action.CREATE)
def create_resource(
    *,
    tenant: Tenant,
    resource_type: str,
    payload: Mapping[str, Any],
    idempotency_key: str,
    actor: object | None = None,
    request_id: uuid.UUID | None = None,
    provenance_reference: str = "",
) -> CreateResourceResult:
    """Idempotently create the first immutable version of a supported resource."""
    if provenance_reference:
        raise InvalidFHIRResource("External provenance assertions are not enabled")
    if IDEMPOTENCY_KEY_PATTERN.fullmatch(idempotency_key) is None:
        raise InvalidFHIRResource("Idempotency-Key must be 8-128 safe ASCII characters")
    key_hash = hashlib.sha256(idempotency_key.encode()).hexdigest()
    request_hash = hashlib.sha256(
        canonical_json(
            {
                "operation": FhirIdempotencyRecord.Operation.CREATE,
                "resourceType": resource_type,
                "payload": dict(payload),
            }
        ).encode()
    ).hexdigest()
    with transaction.atomic():
        locked_tenant = Tenant.objects.select_for_update().get(pk=tenant.pk)
        existing = (
            FhirIdempotencyRecord.objects.select_related("version__resource")
            .filter(tenant=locked_tenant, key_hash=key_hash)
            .first()
        )
        if existing is not None:
            if (
                existing.operation != FhirIdempotencyRecord.Operation.CREATE
                or existing.resource_type != resource_type
                or existing.request_hash != request_hash
            ):
                raise ResourceConflict("Idempotency-Key was already used for another request")
            verify_version(existing.version)
            record_audit_event(
                tenant=locked_tenant,
                action=FhirAuditEvent.Action.CREATE,
                resource_type=resource_type,
                version=existing.version,
                actor=actor,
                request_id=request_id,
            )
            return CreateResourceResult(version=existing.version, replayed=True)

        logical_id, prepared = _prepare_payload(
            payload, resource_type=resource_type, logical_id=None
        )
        resolutions = resolve(
            locked_tenant,
            prepared,
            self_reference=(resource_type, logical_id),
        )
        try:
            resource = FhirResource.objects.create(
                tenant=locked_tenant,
                resource_type=resource_type,
                logical_id=logical_id,
            )
        except IntegrityError as exc:
            raise ResourceConflict("A resource with this logical id already exists") from exc
        version = _append_version(
            resource,
            prepared,
            actor=actor,
            request_id=request_id,
            provenance_reference=provenance_reference,
            resolutions=resolutions,
        )
        FhirIdempotencyRecord.objects.create(
            tenant=locked_tenant,
            key_hash=key_hash,
            request_hash=request_hash,
            operation=FhirIdempotencyRecord.Operation.CREATE,
            resource_type=resource_type,
            version=version,
        )
        return CreateResourceResult(version=version, replayed=False)


@protected(Action.UPDATE)
def update_resource(
    *,
    tenant: Tenant,
    resource_type: str,
    logical_id: str,
    payload: Mapping[str, Any],
    expected_version: int,
    actor: object | None = None,
    request_id: uuid.UUID | None = None,
    provenance_reference: str = "",
) -> FhirResourceVersion:
    """Append a resource version under an optimistic-concurrency lock."""
    if provenance_reference:
        raise InvalidFHIRResource("External provenance assertions are not enabled")
    _, prepared = _prepare_payload(payload, resource_type=resource_type, logical_id=logical_id)
    with transaction.atomic():
        try:
            resource = FhirResource.objects.select_for_update().get(
                tenant=tenant,
                resource_type=resource_type,
                logical_id=logical_id,
                deleted_at__isnull=True,
            )
        except FhirResource.DoesNotExist as exc:
            raise ResourceNotFound("FHIR resource was not found") from exc
        if resource.current_version != expected_version:
            raise VersionConflict("FHIR resource version does not match If-Match")
        resolutions = resolve(
            tenant,
            prepared,
            self_reference=(resource_type, logical_id),
        )
        return _append_version(
            resource,
            prepared,
            actor=actor,
            request_id=request_id,
            provenance_reference=provenance_reference,
            resolutions=resolutions,
        )


@protected(Action.DELETE)
def delete_resource(
    *,
    tenant: Tenant,
    resource_type: str,
    logical_id: str,
    expected_version: int,
    actor: object | None = None,
    request_id: uuid.UUID | None = None,
) -> FhirResourceVersion:
    """Append a deletion tombstone under an optimistic-concurrency lock."""
    with transaction.atomic():
        try:
            resource = FhirResource.objects.select_for_update().get(
                tenant=tenant,
                resource_type=resource_type,
                logical_id=logical_id,
            )
        except FhirResource.DoesNotExist as exc:
            raise ResourceNotFound("FHIR resource was not found") from exc
        if resource.current_version != expected_version:
            raise VersionConflict("FHIR resource version does not match If-Match")
        if resource.deleted_at is not None:
            version = resource.versions.get(version=resource.current_version)
            record_audit_event(
                tenant=tenant,
                action=FhirAuditEvent.Action.DELETE,
                resource_type=resource_type,
                version=version,
                actor=actor,
                request_id=request_id,
            )
            return version

        ensure_no_incoming(resource)
        effective_request_id = request_id or uuid.uuid4()
        next_version = resource.current_version + 1
        version = FhirResourceVersion(
            resource=resource,
            version=next_version,
            payload=None,
            is_deleted=True,
            profiles=[],
            content_hash=DELETION_CONTENT_HASH,
            actor_reference=_actor_reference(actor),
            request_id=effective_request_id,
        )
        seal_version(version)
        version.save(force_insert=True)
        resource.current_version = next_version
        resource.deleted_at = timezone.now()
        resource.save(update_fields=["current_version", "deleted_at", "updated_at"])
        record_audit_event(
            tenant=tenant,
            action=FhirAuditEvent.Action.DELETE,
            resource_type=resource_type,
            version=version,
            actor=actor,
            request_id=effective_request_id,
        )
        _record_outbox_event(resource, version, FhirOutboxEvent.EventType.DELETE)
        return version


@protected(Action.READ)
def read_resource(*, tenant: Tenant, resource_type: str, logical_id: str) -> FhirResourceVersion:
    try:
        resource = FhirResource.objects.get(
            tenant=tenant,
            resource_type=resource_type,
            logical_id=logical_id,
        )
        return authorized_versions(resource.versions.all()).get(version=resource.current_version)
    except (FhirResource.DoesNotExist, FhirResourceVersion.DoesNotExist) as exc:
        raise ResourceNotFound("FHIR resource was not found") from exc


@protected(Action.VREAD)
def read_resource_version(
    *, tenant: Tenant, resource_type: str, logical_id: str, version: int
) -> FhirResourceVersion:
    try:
        return authorized_versions(FhirResourceVersion.objects.select_related("resource")).get(
            resource__tenant=tenant,
            resource__resource_type=resource_type,
            resource__logical_id=logical_id,
            version=version,
        )
    except FhirResourceVersion.DoesNotExist as exc:
        raise ResourceNotFound("FHIR resource version was not found") from exc


@protected(Action.HISTORY)
def resource_history(
    *,
    tenant: Tenant,
    resource_type: str,
    logical_id: str,
    limit: int = 100,
    before: int | None = None,
) -> list[FhirResourceVersion]:
    if type(limit) is not int or not 1 <= limit <= 100:
        raise UnsupportedSearch("History count must be between 1 and 100")
    if before is not None and (type(before) is not int or before < 1):
        raise UnsupportedSearch("Invalid history position")
    resource = FhirResource.objects.filter(
        tenant=tenant,
        resource_type=resource_type,
        logical_id=logical_id,
    ).first()
    if resource is None:
        raise ResourceNotFound("FHIR resource was not found")
    query = authorized_versions(resource.versions.select_related("resource")).order_by("-version")
    if before is not None:
        query = query.filter(version__lt=before)
    return list(query[:limit])


def _current_index_query(model: type[models.Model], tenant: Tenant, resource_type: str):
    return model.objects.filter(
        version__resource__tenant=tenant,
        version__resource__resource_type=resource_type,
        version__resource__deleted_at__isnull=True,
        version__version=F("version__resource__current_version"),
    )


def authorized_versions(query, constraint=None):
    """Public-policy constraint applied before fetching any version payload."""
    constraint = constraint or current_scope().decision.constraint
    if constraint.version_ids is not None:
        query = query.filter(pk__in=constraint.version_ids)
    return query


@protected(Action.SEARCH)
def search_resources(
    *,
    tenant: Tenant,
    resource_type: str,
    parameters: Mapping[str, str],
    limit: int = 50,
    after: uuid.UUID | None = None,
    _constraint: QueryConstraint,
) -> list[FhirResourceVersion]:
    """Search current versions using only the first explicitly supported indexes."""
    if type(limit) is not int or limit < 1 or limit > 100:
        raise UnsupportedSearch("Search count must be between 1 and 100")
    supported = SUPPORTED_SEARCH_PARAMETERS.get(resource_type)
    if supported is None:
        raise UnsupportedSearch("Resource type does not support search")
    unknown = set(parameters) - supported
    if unknown:
        raise UnsupportedSearch("Unsupported search parameter")

    resources = FhirResource.objects.filter(
        tenant=tenant,
        resource_type=resource_type,
        deleted_at__isnull=True,
    )
    if _constraint.logical_ids is not None:
        resources = resources.filter(logical_id__in=_constraint.logical_ids)
    if after is not None:
        if type(after) is not uuid.UUID:
            raise UnsupportedSearch("Invalid search position")
        resources = resources.filter(pk__gt=after)
    for parameter, value in sorted(parameters.items()):
        if not value:
            raise UnsupportedSearch("Search values cannot be empty")
        if "," in value or "$" in value:
            raise UnsupportedSearch("OR and composite search are not enabled")
        if parameter in {"identifier", "code"}:
            system, separator, code = value.partition("|")
            if not separator:
                code = system
                system = ""
            if not code:
                raise UnsupportedSearch("Token search requires a code")
            matches = _current_index_query(FhirSearchToken, tenant, resource_type).filter(
                parameter=parameter,
                code=code,
            )
            if separator:
                matches = matches.filter(system=system)
        elif parameter == "name":
            from ehrfire_fhir_r5.search import normalize_string

            matches = _current_index_query(FhirSearchString, tenant, resource_type).filter(
                parameter=parameter,
                value__startswith=normalize_string(value),
            )
        elif SEARCH_PARAMETERS[resource_type][parameter] == "reference":
            match = LOCAL_REFERENCE_PATTERN.fullmatch(value)
            if match is None:
                raise UnsupportedSearch("Only local references are searchable")
            target_constraint = current_scope().reference(
                match["resource_type"],
                match["logical_id"],
                int(match["version"]) if match["version"] else None,
            )
            if target_constraint.version_ids is not None:
                target = authorized_versions(
                    FhirResourceVersion.objects.filter(
                        resource__tenant=tenant,
                        resource__resource_type=match["resource_type"],
                        resource__logical_id=match["logical_id"],
                        version=int(match["version"])
                        if match["version"]
                        else F("resource__current_version"),
                        is_deleted=False,
                    ),
                    target_constraint,
                )
                if not target.exists():
                    from ehrfire_core.authorization.enforcement import AccessDenied

                    raise AccessDenied()
            matches = _current_index_query(FhirSearchReference, tenant, resource_type).filter(
                parameter=parameter,
                reference=value,
            )
        elif parameter == "date":
            if re.fullmatch(r"\d{4}(?:-\d{2}(?:-\d{2}(?:T[0-9:.+Z-]+)?)?)?", value) is None:
                raise UnsupportedSearch("Only exact stored date lexemes are supported")
            matches = _current_index_query(FhirSearchDate, tenant, resource_type).filter(
                parameter=parameter,
                start_value=value,
            )
        else:  # pragma: no cover - guarded by the support table
            raise UnsupportedSearch(f"Unsupported search parameter: {parameter}")
        resources = resources.filter(id__in=matches.values("version__resource_id"))

    return list(
        authorized_versions(
            FhirResourceVersion.objects.filter(
                resource__in=resources,
                version=F("resource__current_version"),
            )
        )
        .select_related("resource")
        .order_by("resource_id")[:limit]
    )


@protected(Action.UPDATE)
def rebuild_search_indexes(
    *,
    tenant: Tenant,
    resource_type: str,
    logical_id: str,
    expected_version: int,
    actor: object | None = None,
    request_id: uuid.UUID | None = None,
) -> FhirResourceVersion:
    """Explicit policy/ETag-bound repair of current derived indexes, not history."""
    resource = (
        FhirResource.objects.select_for_update()
        .filter(
            tenant=tenant,
            resource_type=resource_type,
            logical_id=logical_id,
        )
        .first()
    )
    if resource is None:
        raise ResourceNotFound("FHIR resource was not found")
    if resource.current_version != expected_version:
        raise VersionConflict("FHIR resource version does not match If-Match")
    version = resource.versions.get(version=resource.current_version)
    verify_version(version)
    for model in (FhirSearchToken, FhirSearchString, FhirSearchReference, FhirSearchDate):
        model.objects.filter(version=version).delete()
    if not version.is_deleted:
        _index_version(version)
    record_audit_event(
        tenant=tenant,
        action=FhirAuditEvent.Action.REINDEX,
        resource_type=resource_type,
        version=version,
        actor=actor,
        request_id=request_id,
    )
    return version
