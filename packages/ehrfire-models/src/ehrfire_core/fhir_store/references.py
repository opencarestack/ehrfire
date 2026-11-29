"""Policy-bound resolution and immutable source-version/path evidence.

All mutations hold the tenant lock before any resource locks. This deliberately
serializes the small synthetic kernel, including reference/create/delete races.
External/URN resolution, cross-tenant access and network lookups remain disabled.
"""

from __future__ import annotations

from django.db.models import F
from ehrfire_fhir_r5.hybrid.policy import reference_inventory
from ehrfire_fhir_r5.registry import InvalidFHIRResource

from ehrfire_core.authorization.scope import current_scope

from .models import FhirReferenceIndex, FhirResourceVersion


def resolve(tenant, payload, *, self_reference):
    from .services import LOCAL_REFERENCE_PATTERN, _contained_ids

    scope = current_scope()
    contained = _contained_ids(payload)
    resolutions = []
    for reference in reference_inventory(payload):
        text = reference.original.get("reference", "")
        target = None
        status = "unresolved"
        if reference.form == "logical":
            # Identifiers are preserved but are not interpreted as an existing target.
            pass
        elif reference.form == "contained":
            if reference.logical_id not in contained:
                raise InvalidFHIRResource("Contained reference is unavailable")
            status = "contained"
        elif match := LOCAL_REFERENCE_PATTERN.fullmatch(text):
            key = (match["resource_type"], match["logical_id"])
            number = int(match["version"]) if match["version"] else None
            if key == self_reference and number is None:
                constraint = scope.reference(*key, None)
                if constraint.version_ids is not None:
                    raise InvalidFHIRResource("Referenced resource is unavailable")
                status = "self"
            else:
                constraint = scope.reference(*key, number)
                query = FhirResourceVersion.objects.filter(
                    resource__tenant=tenant,
                    resource__resource_type=key[0],
                    resource__logical_id=key[1],
                    resource__deleted_at__isnull=True,
                    is_deleted=False,
                    version=number if number is not None else F("resource__current_version"),
                )
                from .services import authorized_versions

                target = authorized_versions(query, constraint).first()
                if target is None:
                    raise InvalidFHIRResource("Referenced resource is unavailable")
                from .integrity import verify_version

                verify_version(target)
                status = "resolved-at-write"
        else:
            raise InvalidFHIRResource("External or unsupported references are not enabled")
        resolutions.append((reference, status, target))
    return resolutions


def index_references(version, resolutions) -> None:
    for value, status, target in resolutions:
        FhirReferenceIndex.objects.create(
            version=version,
            source_path=value.source_path,
            original=value.original,
            form=value.form,
            target_type=value.target_type or "",
            target_logical_id=value.logical_id or "",
            target_version=value.version or "",
            canonical_url=value.canonical_url or "",
            resolution=status,
            resolved_version=version if status == "self" else target,
        )


def ensure_no_incoming(resource) -> None:
    from .services import ResourceConflict

    # Include retained/unindexed current versions. Do not fabricate historical
    # resolution evidence via a data migration. This bounded scan is intentionally
    # conservative until an approved rebuild/large-dataset strategy exists.
    current = FhirResourceVersion.objects.filter(
        resource__tenant_id=resource.tenant_id,
        resource__deleted_at__isnull=True,
        version=F("resource__current_version"),
    ).exclude(resource=resource)
    for version in current.iterator():
        for reference in reference_inventory(version.payload):
            if (reference.target_type, reference.logical_id) == (
                resource.resource_type,
                resource.logical_id,
            ) and reference.form in {"relative", "versioned-relative"}:
                # No referring IDs, counts or hidden source data in the error.
                raise ResourceConflict("Resource change conflicts with repository constraints")


def manifest(version, resolutions):
    return [
        {
            "path": value.source_path,
            "original": value.original,
            "form": value.form,
            "target_type": value.target_type or "",
            "target_id": value.logical_id or "",
            "target_version": value.version or "",
            "canonical_url": value.canonical_url or "",
            "resolution": status,
            "resolved_version": str(version.pk if status == "self" else target.pk)
            if status == "self" or target is not None
            else None,
        }
        for value, status, target in sorted(resolutions, key=lambda item: item[0].source_path)
    ]


def verify_index(version):
    from .integrity import IntegrityFailure, digest

    actual = [
        {
            "path": row.source_path,
            "original": row.original,
            "form": row.form,
            "target_type": row.target_type,
            "target_id": row.target_logical_id,
            "target_version": row.target_version,
            "canonical_url": row.canonical_url,
            "resolution": row.resolution,
            "resolved_version": str(row.resolved_version_id) if row.resolved_version_id else None,
        }
        for row in version.references.all()
    ]
    # Source traversal order and SQL ordering need not agree (e.g. repeated [10]).
    actual.sort(key=lambda item: item["path"])
    expected = version.envelope.get("reference_index_hash")
    if expected != digest({"references": actual}):
        raise IntegrityFailure()
