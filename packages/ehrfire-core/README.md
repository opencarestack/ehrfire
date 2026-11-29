# EHRFire Core

Reusable Apache-2.0 Django applications for EHRFire, without proprietary imports,
frontends or an HTTP composition root.

The synthetic-only kernel includes Patient/Encounter/Observation plus RelatedPerson,
Practitioner/PractitionerRole, Organization and Location; the five new types have
no REST exposure. It includes mandatory policy
context, tenant/membership ceilings, immutable JSON versions, ETags, hashed create
idempotency, deletion tombstones and selected search indexes. New versions retain
versioned stewardship placeholders, policy evidence, immutable R5 Provenance
snapshots and reference-resolution evidence. Access/mutation audit has an internal
R5 AuditEvent representation and a tenant-local hash chain. These are not new
FHIR endpoints, clinical signatures or complete conformance/security claims.

An EHR-owned polling dispatcher adds fenced leases, bounded retries, dead letters,
aggregate status and transactional consumer receipts. No transport is selected;
there is no automatic broker/HTTP exposure or Pipeline task dependency. Event
schemas are packaged under `ehrfire_core/schemas`. See the extraction-local
[operations guide](../../docs/kernel-operations.md) for contracts and limitations.
Dead-letter retry is separately opt-in and requires tenant-bound operator context,
an exact observed episode and an idempotent audit receipt. See the
[operator retry guide](../../docs/outbox-operator-retry.md); no default policy or
transport is activated.

The bridge to static Patient/Observation projections requires accepted artifacts;
it never uses diagnostic mode. Neither backend installs those artifacts. Clinical
policy/Consent, official profiles/terminology, production roles/retention and
live delivery remain unapproved. Default-deny authorization is unchanged.

Additive migrations preserve retained labels/data. PostgreSQL guard SQL is
maintained but has not been executed in the local diagnostic environment.
Alternate-version SQLite tests are not declared-matrix/PostgreSQL acceptance.

M05 adds composition-owned bounded profile/terminology validation, immutable native
relationship assertions (never identity/grants) and authorized read-only inspection.
Unavailable/stale required terminology denies the entire write transaction. No
real terminology provider is selected. See [resource support](../../docs/resource-support.md)
for settings, versioned event schemas, retained-data limits and the open gates.

See [standalone release and ownership constraints](RELEASE.md).
