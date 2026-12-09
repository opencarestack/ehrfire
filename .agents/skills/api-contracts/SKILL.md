---
name: api-contracts
description: Update EHRFire FHIR REST behavior, CapabilityStatement, OpenAPI and generated Python or TypeScript client contracts.
---

# Update the API contract

Trace the change from a public request into `packages/ehrfire-api/src/ehrfire_api`. Check the handler, the capability metadata and `contracts.py` against the same supported resource set. For a resource-selection change, test a direct route, a Bundle entry and the live OpenAPI document. Keep schema discovery and REST support aligned with the [resource support matrix](../../../docs/resource-support.md).

After editing the owning contract, use its generator to refresh and check the committed outputs.

```sh
python scripts/generate-api-contracts.py
python scripts/generate-api-contracts.py --check
```

Review both OpenAPI JSON copies and the generated Python and TypeScript types in the diff. For deployment-specific FHIR fields, inspect the live `/fhir/R5/openapi.json` with the intended model selection. The checked-in clients describe the stable API envelopes.

Run the affected client tests plus the API case that exercises the changed response. For URLs or settings, exercise the embedded host’s mount prefix as well as the standalone route. See the [API contracts guide](../../../docs/api-contracts.md).
