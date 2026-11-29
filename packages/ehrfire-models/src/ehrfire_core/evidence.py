"""Minimal authorized version evidence for extension-owned synthetic admission.

No ORM types or payload escape this interface. Evidence is an assertion about an
exact past version, never an identity proof, clinical grant or authority token.
"""

from dataclasses import dataclass
from uuid import UUID

from .fhir_store.services import read_resource_version


@dataclass(frozen=True)
class VersionEvidence:
    resource_type: str
    logical_id: str
    version: int
    version_id: UUID
    content_hash: str
    patient_id: str | None
    synthetic: bool
    labeled: bool
    deleted: bool


def read_version_evidence(*, tenant, authorization):
    stored = read_resource_version(
        tenant=tenant,
        resource_type=authorization.resource_type,
        logical_id=authorization.logical_id,
        version=authorization.version,
        authorization=authorization,
    )
    value = stored.payload
    meta = value.get("meta") if isinstance(value.get("meta"), dict) else {}
    subject = value.get("subject") if isinstance(value.get("subject"), dict) else {}
    reference = subject.get("reference", "")
    if not isinstance(reference, str):
        reference = ""
    patient = (
        value.get("id")
        if authorization.resource_type == "Patient"
        else (reference.removeprefix("Patient/") if reference.startswith("Patient/") else None)
    )
    if patient and "/" in patient:
        patient = None
    return VersionEvidence(
        authorization.resource_type,
        authorization.logical_id,
        stored.version,
        stored.pk,
        stored.content_hash,
        patient,
        {"system": "urn:ehrfire:data-class", "code": "synthetic"} in meta.get("tag", []),
        bool(meta.get("security")),
        stored.is_deleted,
    )
