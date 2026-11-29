# Generated from openapi-v1.json; do not edit.
# fmt: off
from __future__ import annotations

from typing import Any, Literal, NotRequired, TypedDict

FHIRResource = dict[str, Any]

FHIRBundle = dict[str, Any]

class OutcomeIssue(TypedDict):
    severity: str
    code: str
    diagnostics: str

class OperationOutcome(TypedDict):
    resourceType: Literal['OperationOutcome']
    issue: list[OutcomeIssue]

class ResourceRef(TypedDict):
    resource_type: Literal['Patient', 'Encounter', 'Observation']
    logical_id: str
    version: int

class VersionEvidence(TypedDict):
    resource_type: Literal['Patient', 'Encounter', 'Observation']
    logical_id: str
    version: int
    content_hash: str

class DecisionEvidence(TypedDict):
    decision_id: str
    policy_version: str
    authority_revision: str

class SnapshotAuthority(TypedDict):
    workload_id: str
    delegation_id: str
    decisions: list[DecisionEvidence]

class SnapshotRequest(TypedDict):
    schema_version: Literal['1.0.0']
    patient_id: str
    encounter_id: NotRequired[str]
    categories: list[Literal['demographics', 'encounter', 'observations']]
    resources: list[ResourceRef]

class SnapshotResponse(TypedDict):
    schema_version: Literal['1.0.0']
    snapshot_id: str
    tenant_id: str
    purpose: Literal['synthetic-demo']
    correlation_id: str
    captured_at: str
    clinical_approved: Literal[False]
    bundle: FHIRBundle
    content_hash: str
    versions: list[VersionEvidence]
    authority: SnapshotAuthority

class BundleEntryRequest(TypedDict):
    method: Literal['GET', 'POST', 'PUT', 'DELETE']
    url: str
    ifMatch: NotRequired[str]

class BundleEntry(TypedDict):
    fullUrl: NotRequired[str]
    resource: NotRequired[FHIRResource]
    request: BundleEntryRequest

class BundleRequest(TypedDict):
    resourceType: Literal['Bundle']
    type: Literal['batch', 'transaction']
    entry: list[BundleEntry]

class GrantIntentDraft(TypedDict):
    schema_version: Literal['1.0.0']
    patient_id: str
    recipient_principal_id: str
    purpose: str
    resource_types: list[Literal['Patient', 'Encounter', 'Observation']]
    expires_at: str

class AmendmentIntentDraft(TypedDict):
    schema_version: Literal['1.0.0']
    source: ResourceRef
    statement: str

class TransparencyQueryDraft(TypedDict):
    schema_version: Literal['1.0.0']
    patient_id: str
    count: int

class ProposedUpdateDraft(TypedDict):
    schema_version: Literal['1.0.0']
    snapshot_id: str
    source: ResourceRef
    resource: FHIRResource
