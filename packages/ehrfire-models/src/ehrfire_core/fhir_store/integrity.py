"""Versioned internal evidence, not signatures, clinical authorship or conformance.

Hashes detect accidental/direct edits unless an attacker can also rewrite the
chain/checkpoints. An independent retained checkpoint and separated DB roles are
still required against an administrator. Legacy rows are never retro-attested.
"""

from __future__ import annotations

import copy
import hashlib
import json

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from ehrfire_fhir_r5 import content_hash
from fhir.resources.auditevent import AuditEvent
from fhir.resources.provenance import Provenance

from ehrfire_core.authorization.scope import current_scope

EVIDENCE_VERSION = "ehrfire.kernel/1.0.0"
SEARCH_VERSION = "ehrfire.search/1.0.0"
GENESIS = "0" * 64


class IntegrityFailure(RuntimeError):
    def __init__(self) -> None:
        super().__init__("Repository integrity verification failed")


def digest(value: dict) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def identifier(system: str, value: str) -> dict:
    return {"identifier": {"system": f"urn:ehrfire:{system}", "value": value}}


def policy_evidence() -> dict:
    decision = current_scope().decision
    return {
        "decision_id": str(decision.decision_id),
        "policy_version": decision.policy_version,
        "authority_revision": decision.authority_revision,
        "purpose": decision.request.purpose,
        "principal_kind": decision.request.principal.kind,
    }


def metadata(version) -> dict:
    payload = version.payload or {}
    meta = payload.get("meta", {})
    if not isinstance(meta, dict):
        from ehrfire_fhir_r5.registry import InvalidFHIRResource

        raise InvalidFHIRResource("FHIR metadata must be an object")
    subject = (
        {"reference": f"Patient/{version.resource.logical_id}"}
        if version.resource.resource_type == "Patient" and not version.is_deleted
        else payload.get("patient")
        if version.resource.resource_type == "RelatedPerson"
        else payload.get("subject")
    )
    return {
        "schema_version": EVIDENCE_VERSION,
        "fhir_release": "5.0.0",
        "tenant_id": str(version.resource.tenant_id),
        "subject": copy.deepcopy(subject),
        # This is only a candidate derived from native FHIR, never an access grant.
        "compartment": {"status": "unassessed", "candidate": copy.deepcopy(subject)},
        "asserting_principal": version.actor_reference,
        "clinical_authors": None,
        "asserted_performers": copy.deepcopy(payload.get("performer", [])),
        "source": {"channel": "repository", "asserted_fhir_source": meta.get("source")},
        "custodian": None,
        "steward": None,
        "jurisdiction": None,
        "security_labels": copy.deepcopy(meta.get("security", [])),
        "profiles": version.profiles,
        "content_hash": version.content_hash,
        "authority": {"status": "unassessed", "consent_version_ids": []},
        "retention": {"status": "unassessed", "hold": "unassessed", "disposal_enabled": False},
        "attestation": "unassessed",
        "clinical_status": payload.get("status"),
        "amendment": "not-enabled",
        "operation": "delete"
        if version.is_deleted
        else "create"
        if version.version == 1
        else "update",
        "reason": "synthetic-demo-change",
        "policy": policy_evidence(),
        "search_extraction": SEARCH_VERSION,
        "projection": "not-activated",
        "terminology": "not-approved",
    }


def provenance(version) -> dict:
    value = {
        "resourceType": "Provenance",
        "id": str(version.pk),
        "target": [identifier("resource-version", str(version.pk))],
        "recorded": version.recorded_at.isoformat(),
        "activity": {
            "coding": [{"system": "urn:ehrfire:mutation", "code": version.envelope["operation"]}]
        },
        "agent": [{"who": identifier("principal", version.actor_reference)}],
    }
    if version.version > 1:
        previous = version.resource.versions.get(version=version.version - 1)
        value["entity"] = [
            {
                "role": "removal" if version.is_deleted else "revision",
                "what": identifier("resource-version", str(previous.pk)),
            }
        ]
    Provenance.model_validate(value)
    return value


def version_digest(version) -> str:
    return digest(
        {
            "schema": EVIDENCE_VERSION,
            "id": str(version.pk),
            "resource_id": str(version.resource_id),
            "sequence": version.version,
            "deleted": version.is_deleted,
            "profiles": version.profiles,
            "content_hash": version.content_hash,
            "actor": version.actor_reference,
            "request_id": str(version.request_id),
            "recorded_at": version.recorded_at.isoformat(),
            "provenance_reference": version.provenance_reference,
            "envelope": version.envelope,
            "provenance": version.provenance,
            "previous": version.previous_hash,
        }
    )


def seal_version(version, resolutions=()) -> None:
    if getattr(settings, "EHRFIRE_PROJECTIONS_ENABLED", False) is not False:
        raise ImproperlyConfigured("The experimental R5 projection setting has been retired")

    version.envelope = metadata(version)
    from .relationships import manifest as relationship_manifest
    from .validation import validation_evidence

    version.envelope["validation"] = (
        validation_evidence(version.payload) if not version.is_deleted else {"level": "tombstone"}
    )
    version.envelope["relationship_index_hash"] = digest(
        {"relationships": relationship_manifest(version, resolutions)}
    )
    from .references import manifest

    version.envelope["reference_index_hash"] = digest(
        {"references": manifest(version, resolutions)}
    )
    version.provenance = provenance(version)
    previous = version.resource.versions.filter(version=version.version - 1).first()
    if previous is not None:
        verify_version(previous)
    version.previous_hash = (
        previous.record_hash or previous.content_hash if previous is not None else GENESIS
    )
    version.record_hash = version_digest(version)


def verify_version(version) -> None:
    from .models import DELETION_CONTENT_HASH

    expected = DELETION_CONTENT_HASH if version.is_deleted else content_hash(version.payload)
    if version.content_hash != expected or (version.is_deleted and version.payload is not None):
        raise IntegrityFailure()
    # The projection marker remains part of existing version hashes.
    if version.envelope.get("projection") not in (None, "not-activated", "tombstone"):
        raise IntegrityFailure()
    if version.record_hash and version.record_hash != version_digest(version):
        raise IntegrityFailure()
    if version.record_hash:
        previous = version.resource.versions.filter(version=version.version - 1).first()
        expected_previous = (
            (previous.record_hash or previous.content_hash) if previous is not None else GENESIS
        )
        if version.previous_hash != expected_previous or (version.version > 1 and previous is None):
            raise IntegrityFailure()
        from .references import verify_index

        verify_index(version)
        from .relationships import verify_relationships

        verify_relationships(version)
    if not version.record_hash and (
        version.envelope or version.provenance or version.previous_hash
    ):
        raise IntegrityFailure()


def audit_resource(event) -> dict:
    value = {
        "resourceType": "AuditEvent",
        "id": str(event.pk),
        "code": {"coding": [{"system": "urn:ehrfire:repository-action", "code": event.action}]},
        "action": {"create": "C", "update": "U", "delete": "D"}.get(event.action, "R"),
        "recorded": event.recorded_at.isoformat(),
        "agent": [{"who": identifier("principal", event.actor_reference), "requestor": True}],
        "source": {"observer": identifier("service", "ehrfire")},
    }
    if event.version_id:
        value["entity"] = [{"what": identifier("resource-version", str(event.version_id))}]
    AuditEvent.model_validate(value)
    return value


def audit_digest(event) -> str:
    return digest(
        {
            "schema": EVIDENCE_VERSION,
            "id": str(event.pk),
            "tenant": str(event.tenant_id),
            "sequence": event.sequence,
            "action": event.action,
            "type": event.resource_type,
            "logical_id": event.logical_id,
            "version": str(event.version_id) if event.version_id else None,
            "actor": event.actor_reference,
            "request": str(event.request_id),
            "time": event.recorded_at.isoformat(),
            "policy": event.policy,
            "fhir": event.fhir,
            "previous": event.previous_hash,
        }
    )


def verify_audit_chain(tenant_id, *, checkpoint=None) -> tuple[int, str]:
    """Operator-only integrity check; checkpoint must come from independent storage.

    Legacy sequence-zero rows are outside this chain and are not retro-attested.
    Without an independent checkpoint this cannot detect complete suffix removal.
    """
    from .models import FhirAuditEvent

    sequence, previous = 0, GENESIS
    matched = checkpoint is None or checkpoint == (0, GENESIS)
    for event in FhirAuditEvent.objects.filter(tenant_id=tenant_id, sequence__gt=0).order_by(
        "sequence"
    ):
        if (
            event.sequence != sequence + 1
            or event.previous_hash != previous
            or audit_digest(event) != event.record_hash
        ):
            raise IntegrityFailure()
        sequence, previous = event.sequence, event.record_hash
        if checkpoint == (sequence, previous):
            matched = True
    if not matched:
        raise IntegrityFailure()
    return sequence, previous
