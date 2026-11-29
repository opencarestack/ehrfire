# EHRFire changelog

## Unreleased — local extraction preparation

- Dead-letter retry now requires tenant/operator/request/reason/observed timestamp
  context and an explicit versioned policy selection. The former event-only
  command/API is rejected. Additive migrations retain immutable operator receipts;
  defaults still deny retry and no transport or clinical access is enabled.
- Current source metadata: `0.1.0`; this is not a published or supported release.
- Explicit local allowlists, preserved source/license provenance and standalone
  review commands; no automatic mirroring, publication or source-history export.
- Declared dependency resolution, clean installation and security/license review
  remain acceptance gates. Synthetic diagnostics do not establish clinical readiness.

No clinical workflow, prescribing, real patient data or model execution is enabled.
