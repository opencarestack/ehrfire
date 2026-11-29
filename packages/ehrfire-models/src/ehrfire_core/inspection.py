"""Minimum-necessary read-only summaries through the public policy repository.

No admin registration/model editing, automatic principal lookup or bypass flag.
Callers must supply the same verified AuthorizationRequest as ordinary reads.
"""

from .fhir_store.services import read_resource, read_resource_version, resource_history


def _summary(version):
    # All values are already materialized in the authorized transaction. Do not
    # traverse ORM relationships or return mutable ORM objects to the consumer.
    return {
        "version_id": str(version.pk),
        "version": version.version,
        "deleted": version.is_deleted,
        "recorded_at": version.recorded_at.isoformat(),
        "evidence": "recorded" if version.record_hash else "legacy-unattested",
        "validation_level": version.envelope.get("validation", {}).get("level", "unrecorded"),
        "clinical_approved": False,
    }


def inspect_resource(*, tenant, resource_type, logical_id, authorization, version=None):
    arguments = {
        "tenant": tenant,
        "resource_type": resource_type,
        "logical_id": logical_id,
        "authorization": authorization,
    }
    stored = (
        read_resource(**arguments)
        if version is None
        else read_resource_version(**arguments, version=version)
    )
    return _summary(stored)


def inspect_history(*, tenant, resource_type, logical_id, authorization):
    return [
        _summary(item)
        for item in resource_history(
            tenant=tenant,
            resource_type=resource_type,
            logical_id=logical_id,
            authorization=authorization,
        )
    ]
