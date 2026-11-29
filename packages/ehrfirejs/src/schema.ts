// Generated from openapi-v1.json; do not edit.

export type FHIRResource = Record<string, unknown>;

export type FHIRBundle = Record<string, unknown>;

export interface OutcomeIssue {
  severity: string;
  code: string;
  diagnostics: string;
}

export interface OperationOutcome {
  resourceType: "OperationOutcome";
  issue: Array<OutcomeIssue>;
}

export interface ResourceRef {
  resource_type: "Patient" | "Encounter" | "Observation";
  logical_id: string;
  version: number;
}

export interface VersionEvidence {
  resource_type: "Patient" | "Encounter" | "Observation";
  logical_id: string;
  version: number;
  content_hash: string;
}

export interface DecisionEvidence {
  decision_id: string;
  policy_version: string;
  authority_revision: string;
}

export interface SnapshotAuthority {
  workload_id: string;
  delegation_id: string;
  decisions: Array<DecisionEvidence>;
}

export interface SnapshotRequest {
  schema_version: "1.0.0";
  patient_id: string;
  encounter_id?: string;
  categories: Array<"demographics" | "encounter" | "observations">;
  resources: Array<ResourceRef>;
}

export interface SnapshotResponse {
  schema_version: "1.0.0";
  snapshot_id: string;
  tenant_id: string;
  purpose: "synthetic-demo";
  correlation_id: string;
  captured_at: string;
  clinical_approved: false;
  bundle: FHIRBundle;
  content_hash: string;
  versions: Array<VersionEvidence>;
  authority: SnapshotAuthority;
}

export interface BundleEntryRequest {
  method: "GET" | "POST" | "PUT" | "DELETE";
  url: string;
  ifMatch?: string;
}

export interface BundleEntry {
  fullUrl?: string;
  resource?: FHIRResource;
  request: BundleEntryRequest;
}

export interface BundleRequest {
  resourceType: "Bundle";
  type: "batch" | "transaction";
  entry: Array<BundleEntry>;
}

export interface GrantIntentDraft {
  schema_version: "1.0.0";
  patient_id: string;
  recipient_principal_id: string;
  purpose: string;
  resource_types: Array<"Patient" | "Encounter" | "Observation">;
  expires_at: string;
}

export interface AmendmentIntentDraft {
  schema_version: "1.0.0";
  source: ResourceRef;
  statement: string;
}

export interface TransparencyQueryDraft {
  schema_version: "1.0.0";
  patient_id: string;
  count: number;
}

export interface ProposedUpdateDraft {
  schema_version: "1.0.0";
  snapshot_id: string;
  source: ResourceRef;
  resource: FHIRResource;
}
