# Bounded EHRFire API contracts v1

M06 advances synthetic infrastructure, not a complete/conformant FHIR server or
clinical deployment. No shipped authorization backend permits chart access.
Only Patient, Encounter and Observation have experimental REST handlers; offline
models and foundation repository types do not become endpoints automatically.

## Public boundary

The canonical relative prefix remains `/fhir/R5`; slash aliases handle requests
without redirecting POST bodies. `/fhir/R5/metadata` reports the actual resource,
base-profile and search subset. Engine software identity remains **EHRFire**;
operator presentation belongs in `implementation.description`. No deployment
origin, approved clinical profile or provider is invented.

`/fhir/R5/openapi.json` exposes the generated OpenAPI 3.1 contract, version
`1.0.0`. Ordinary chart interactions still require an authenticated session,
active tenant membership, `X-EHRFIRE-Tenant-ID`, CSRF on unsafe methods and a
current repository authorization decision. Roles are a ceiling, not a grant.

- Read/vread/create/update/history/search representations overlay server
  `meta.versionId` and `meta.lastUpdated`. The original stored source JSON/hash
  remains lossless and unchanged; snapshot hashes cover decorated response JSON.
- PUT/DELETE require `If-Match`; stale versions return **412**, while identity,
  reference and changed-idempotency conflicts remain **409**. Creates retain the
  existing required `Idempotency-Key`. Tombstone reads return **410**.
- JSON requests are bounded to 1 MiB and reject duplicate keys/nonfinite numbers.
  Unknown resources, operations, properties/obligations and unsupported media
  fail closed. Sanitized OperationOutcome errors never echo request payloads or
  backend exceptions. Responses use no-store and correlation IDs.
- Clinical search values must be sent as form fields to
  `POST /fhir/R5/{resource_type}/_search`, not URL query values. Fields are
  allowlisted by type, single-valued, at most 12 fields and 512 characters each.
  GET collection accepts only `_count` and `_cursor`.
- Pages contain at most 100 resources. A five-minute signed cursor binds tenant,
  user, resource type, count and filters; each page reauthorizes. The client
  repeats the POST body with the `urn:ehrfire:search-cursor:1` extension value as
  `_cursor`. This custom bounded protocol is **not standard FHIR next-link search
  paging**, a complete total count or snapshot isolation. History uses bounded
  `_count`/`_before` navigation. No includes, chaining or exports are enabled.
- Django HTTP/security logging filters remove request/URL/exception content.
  Existing Gunicorn access logging remains disabled. Operators must separately
  prevent upstream proxies, traces and crash collectors recording clinical
  requests; the local filter is not proof about external infrastructure.

Precondition status and transaction ordering were checked against the
[official R5 HTTP specification](https://hl7.org/fhir/R5/http.html). The bounded
implementation and local structural tests do not establish official conformance.

## Batch and transaction experiment

`EHRFIRE_BUNDLES_ENABLED = False` in reference/private defaults. A trusted
composition may explicitly enable the synthetic experiment; metadata advertises
it only then. POST `/fhir/R5` accepts 1–20 exact relative GET/POST/PUT/DELETE entries
for the original three types, with every entry passing ordinary repository policy.
No conditional operation, PATCH, absolute URL fetch, nested Bundle or clinical
signing/amendment workflow exists.

Transactions group repository calls in one database transaction and recheck every
source/reference/terminology decision immediately before group commit. A failed
entry, including a tombstone read, rolls back all mutations, audits and outbox rows.
Execution prioritizes deletes, dependency-ordered creates, updates and reads;
responses retain input order. Create URNs resolve only to same-Bundle typed
references. Cyclic creates and duplicate mutations are rejected. References that
would require unsupported delete/update reconciliation also fail rather than
bypassing reference integrity. This is not full FHIR transaction support.

POST entries require stable canonical `urn:uuid` fullUrls. Their existing create
receipts permit unchanged create replay; changed payload reuse conflicts. There
is **no overall Bundle idempotency receipt**, and replaying an update/delete with
an old ETag fails. Batch entries commit independently; local/URN dependencies on
another batch create and conflicting identities are rejected. A batch response
can contain failures while successful independent entries remain committed.

PostgreSQL commit guards, concurrency/deadlock behavior, recovery and official
Bundle cases still require runtime evidence before wider adoption.

## Private version-pinned snapshots

`POST /internal/v1/clinical-snapshots` is explicitly blocked by the browser edge
configuration. No workload authenticator is selected by default. The HTTP adapter
requires an Authorization credential verified by a configured
`WorkloadAuthenticator`; header presence alone never authenticates. Cookies,
query parameters and body-supplied principals/delegations are rejected. No OIDC,
mTLS or workload credential implementation is shipped.

The verified context binds tenant, delegated user, workload/delegation IDs,
allowed types and an expiry of at most 30 seconds. Only `synthetic-demo` purpose
exists. Repository membership/object/property policy still applies independently.
The body selects a patient, optional encounter, explicit categories and 1–20
exact resource versions. Authorized current anchors and bounded native
patient/encounter references constrain selection. No chart search or automatic
include/traversal happens; anchor payloads are not returned unless selected.

The non-persistent response contains the selected collection Bundle, exact source
version/hash references, response Bundle hash and workload/policy decision/authority
references. The response envelope is bounded to 1 MiB. Workload and repository
decisions are rechecked before commit and on every retrieval. No snapshot cache,
storage, clinical write or queued job is activated. Returned references are not
permission tokens, signatures, verified clinical authorship or future access grants.

Minimum necessary here means explicit bounded selection plus current repository
policy, **not approved clinical category/field policy**. Full M07 patient grants,
Consent, identities, redaction and concurrent revocation guarantees remain open.
All responses state `clinical_approved: false`.

## Contracts and isolated consumers

The API package owns `contracts.py`. `scripts/generate-api-contracts.py` emits
packaged OpenAPI, Django-free Python TypedDicts/schema validation inputs and
TypeScript types in the separate browser package in this workspace.
`--check` rejects drift. Extracted Python generation skips the absent frontend;
no backend import/build/migration requires frontend assets.

Grant, transparency-query, amendment and proposed-update **draft** schemas are
design-only, versioned shapes. They have no routes, approved response/disclosure
policy, signed-content mutation or activation semantics. M07/client decisions must
complete those contracts rather than treating DTOs as implemented workflows.

`ehrfire-client` accepts an injected reviewed transport and validates snapshot
shapes, tenant/version correspondence and hash. Its transport owns credentials,
fixed origin, TLS, deadlines, byte bounds and redirect rejection. No live adapter
or Pipeline workflow is enabled. `@ehrfire/client` provides same-origin reads and
CSRF-protected body search, never the private workload API. Both are intended-public
Apache-2.0 packages with publication disabled; private consumers depend on them,
never the reverse. Consumer tests are network-free synthetic evidence only.
