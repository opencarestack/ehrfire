# Resource and profile foundation (M05)

**Synthetic-only, default-deny, not a clinical or FHIR conformance release.**
Package/model availability never grants permission to persist or expose a resource.
The public packages have no private policy, frontend or terminology-service dependency.

## Explicit stages

| Resources                                                                               | Available stage                                                                    | Still disabled or unaccepted                                                               |
| --------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------ |
| Patient, Encounter, Observation                                                         | Retained experimental repository and REST handlers                                 | Clinical policy, approved profiles/terminology, accepted generated persistence/conformance |
| RelatedPerson, Practitioner, PractitionerRole, Organization, Location                   | Policy-bound synthetic JSON repository, history, selected search, audit/outbox     | All REST interactions, generated persistence and clinical acceptance                       |
| Appointment, EpisodeOfCare, Condition, AllergyIntolerance, Procedure, DocumentReference | Offline structural candidate validation and synthetic positive/negative fixtures   | Repository, REST, clinical workflows and attachments                                       |
| Remaining catalog entries                                                               | Tracked; some retained metadata/error/Bundle and internal audit/provenance helpers | Full resource interactions and approved conformance                                        |

`ehrfire_fhir_r5.catalog` owns this distinction. `resource-support.json` records
each base-profile/version row, generation, JSON round trip, authorization, search,
history, REST, terminology and official-evidence status. All `clinical_ready`
values are false. This is an honest implementation inventory, not a validator
report or a claim that every base-profile invariant passes.

```bash
conda activate ehrfire
python scripts/generate-support-matrix.py --check
python apps/api/manage.py ehrfire_support
```

The management command prints static nonclinical metadata without querying the
database. CI checks generated JSON freshness. New foundation/candidate routes
return 404 even under a test permit backend; metadata still advertises only the
retained three-resource experiment. No new HTTP or frontend service is introduced.

## Composition-owned validation

`ehrfire.profiles/1.0.0` provides immutable versioned `Profile` definitions and a
registry. The default entries resolve only corresponding base R5 canonicals to
`|5.0.0`. Unknown, wrong-resource or incompatible profile claims deny a write.
Custom profiles require explicit Python composition, not client configuration:

- `EHRFIRE_PROFILE_REGISTRY`: a `ProfileRegistry` containing the required base and
  selected custom entries; absent means the public structural-only registry.
- `EHRFIRE_REQUIRED_PROFILES`: resource type to tuple of exact `canonical|version`
  keys, default `{}`. Requirements apply even if `meta.profile` omits the claim,
  including contained resources. They do not rewrite the original JSON.
- `EHRFIRE_TERMINOLOGY_PROVIDER`: a reviewed implementation of the public protocol,
  default `None`. No real provider, code package or licensed content is shipped.

The low-level registry intersects declared, required and overlay constraints;
an overlay cannot widen them. There is **no automatic tenant/jurisdiction overlay
selection**. A future tenant-aware selection interface must be reviewed with M07.
Current composition settings apply to the whole deployment.

Rules are deliberately bounded: dotted element presence, explicit permitted
ordinary-extension URLs, and two presence invariants (`requires`, `at-most-one`).
Must Support is descriptive metadata, **not minimum cardinality**; use an explicit
required path for presence. No arbitrary FHIRPath, slicing, StructureDefinition
inheritance, IG loading or full binding semantics are implemented. These mechanics
do not replace the [official profiling requirements](https://hl7.org/fhir/R5/profiling.html).
Uninterpreted modifier extensions/implicit rules and active Narrative are rejected.
Ordinary extensions are preserved without claiming their interpretation.

Bindings currently validate each Coding at a selected path with `required`
strength only. CodeableConcept alternative-coding, extensible and preferred
binding semantics require later implementation, not a guessed clinical rule.
Pins require exact package/version/SHA-256 and a license-review reference; these
are provenance contracts, **not verification of artifact bytes or legal approval**.
Coding system/version/code and value-set version are supplied to the provider;
display/text are preserved unchanged and not sent. Consult the
[R5 terminology specification](https://hl7.org/fhir/R5/terminologies.html) before
adopting any clinical binding/provider.

Absent, failing, negative, malformed, mismatched, expired or overlong (>5 minute)
receipts deny the write without exposing provider response text. A real provider
must enforce a bounded network timeout, private authenticated transport and
minimum-necessary data under a separately reviewed deployment. No network call
exists in the default implementation.

Validation runs inside the authorized repository transaction. Evidence is cached
only for an identical payload in that transaction, including contained-resource
requirements, and checked again for expiration before commit. Immutable envelopes
record profile/rules hashes and terminology receipt hashes/versions/expiry, always
`clinical_approved: false` and `official_validator: not-executed`. Any failure
rolls back the resource, indexes, audit, outbox and create receipt. Historical
reads verify retained integrity and current authorization; they do not contact a
provider or rewrite history when today's validation selection changes.

## Relationship evidence is not identity or consent

Native Patient self/subject, managing-organization, general-practitioner,
PractitionerRole practitioner/organization/location and part-of assertions receive
immutable source-version/path/target-version rows. Target type is constrained;
resolved targets already require independent same-tenant read/vread authorization.
Source envelopes seal a deterministic relationship-index hash. Later target
updates do not rewrite historical relationships.

Contained/logical references remain in the generic reference inventory, not
verified-principal links. Patient compartments and stewardship authority remain
unassessed. A RelatedPerson relationship does not prove representation; a
PractitionerRole does not prove a login, active employment or access authority.
No row creates a grant, care assignment, legal authority or consent projection.
Those identity/policy workflows remain M07 work.

## Maintenance, events and retained data

`ehrfire_core.inspection.inspect_resource` / `inspect_history` use the normal
authorized read/vread/history transaction and audit. They return only version
UUID/sequence/time, deletion and evidence/validation stage, never a chart payload
or editable ORM object. There is no admin registration, impersonation switch or
unrestricted editing CLI. Existing search repair still requires UPDATE and ETag.

Resource-change v1 remains byte-for-byte compatible for the original three types.
The separate v2 schema describes only the five foundation types; it does not
enable clinical/Consent events. No network transport is selected. Consumers must
explicitly support the relevant schema and independently authorize any later read.

Migrations 0006–0008 extend allowed types and add the relationship table and its
PostgreSQL append-only guard. Existing labels, SQL names, payload/hash/history
and evidence remain intact. Legacy rows are not backfilled or retrospectively
attested. Do not reverse the type expansion against retained foundation rows or
drop relationship evidence to make a downgrade pass; use a reviewed retention
and migration plan. PostgreSQL execution/role separation remains unverified
locally. No retained database migration was run.

See [kernel operations](kernel-operations.md) for transaction/search/guard limits.
Signing, amendments, patient-generated submissions, verified identity grants,
private attachment upload/download/scanning, approved terminology/IG artifacts,
accepted projections and official conformance remain explicit unfinished work.
