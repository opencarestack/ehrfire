# EHRFire REST API

Install `ehrfire-api` in a Django project and include `ehrfire_api.fhir_urls`
to mount the FHIR API. See the [embedding guide](../../docs/embedding.md).
The `standalone` extra includes the dependencies for the reference Django
settings and server.

The generic R5 routes, Bundle entries, CapabilityStatement and live OpenAPI
use the resource registry from `ehrfire-models`. The model package also
validates JSON payloads against the registered FHIR resource schemas. The
default resource set follows the store's REST capabilities. Use
`EHRFIRE_R5_INCLUDE_MODELS` to select resources explicitly or
`EHRFIRE_R5_EXCLUDE_MODELS` to omit them. For examples, see the
[model selection guide](../ehrfire-models/README.md#select-r5-models).

The REST API uses the tenant-scoped versioned record store for authenticated
CRUD, history and searches. The live OpenAPI derives resource fields from the
installed schemas. The checked-in client contract describes the stable API
envelopes.

Create requests require an `Idempotency-Key` containing 8-128 safe ASCII
characters. The server stores only its SHA-256 digest and replays the original
immutable version for an identical tenant/key/request tuple. Updates and
deletes require the current weak ETag in `If-Match`. A delete appends a
content-free tombstone: current reads and tombstone vreads return `410 Gone`,
while earlier versions remain available through history. Accepted mutations
atomically write the resource version, indexes where applicable, audit, and a
payload-free outbox event. An EHR-owned polling/lease interface exists, but no
authenticated delivery transport or actual broker recovery is verified.

Set `EHRFIRE_BRAND_NAME` to replace the visible software name in the capability
statement. Authenticated tenant-scoped requests currently select their active
tenant through `X-EHRFIRE-Tenant-ID`; this technical protocol identifier is
stable and is not changed by white-label branding.

It is not approved for production clinical use.

See [standalone release and ownership constraints](RELEASE.md).
