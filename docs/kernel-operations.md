# Synthetic kernel operations (M04)

This is backend infrastructure for a synthetic demonstration, not clinical
activation. No shipped access backend grants chart access. No network delivery
transport or generated projection app is enabled. Use the `ehrfire` Conda
environment locally; install dependencies with Poetry.

## Authorized mutation boundary

Use `ehrfire_core.fhir_store.services` with a fresh server-verified
`AuthorizationRequest`, not chart ORM imports in views/extensions/consumers.
The repository locks the active tenant before membership/resource rows and
rechecks the source and every resolved target decision before commit. A local
target requires read/vread permission, not just source-write permission.
The tenant lock deliberately serializes this bounded kernel. Policies that update
authority outside that lock still need an approved revocation/commit protocol.
Unknown obligations remain denied. Trusted Python/SQL is **not** sandboxed.

Each accepted mutation atomically commits:

- immutable JSON, hash, operation, request/principal and versioned envelope;
- reference inventory, resolved-at-write target version and selected search rows;
- bounded profile/terminology evidence and native relationship assertions (M05);
- internal R5 Provenance and hash-linked version evidence;
- access/mutation audit with R5 AuditEvent snapshot, policy revision and chain;
- one identifier-only resource-change outbox row and create receipt when relevant.

Stewardship metadata is explicitly **unassessed**, not invented: jurisdiction,
clinical author, custodian/steward, legal authority, Consent, retention/hold and
attestation have no approved policy yet. An asserting local principal is not
automatically a clinical author; FHIR performers are only recorded as asserted
performers. Native subject/security/profile/status/source fields are preserved as
assertions, not grants. A final Observation is not treated as a legal signature.
Restore, disposal, signing and amendment workflows remain disabled.

Internal [Provenance](https://hl7.org/fhir/R5/provenance.html) records link version
identifiers and prior versions. Internal
[AuditEvent](https://hl7.org/fhir/R5/auditevent.html) records describe accesses and
mutations without query terms or resource payloads. Pydantic checks their R5
structure; official validator/terminology evidence and FHIR export endpoints
remain separate work. Caller-supplied provenance strings are rejected.

### Projections and legacy data

`EHRFIRE_PROJECTIONS_ENABLED` defaults to the boolean `False`. A future private
composition must install **accepted**, statically generated artifacts/migrations
and their optional dependencies before selecting `True`. The bridge creates a
tenant/source-version-bound graph and checks snapshot equality inside the same
transaction. It never enables `diagnostic=True`. Existing diagnostic artifacts
are not an activation route. Tombstones create no content projection; old graphs
remain attached to their immutable versions. Consent projection/terminology and
approved-input/retained-data projection rebuilds remain open.

Migrations 0003–0005 are additive; legacy labels/keys remain `emrfire_*`. Retained
rows keep their payloads/hashes and empty evidence fields (legacy/unattested).
No migration invents historical actors, approvals or resolution evidence. New
versions can anchor to a legacy content hash, without retrospectively attesting
the old row. No retained database migration has been run during this milestone.

### Reference and search limitations

References retain complete original values and source paths. Same-tenant local
and versioned references require current target permission and a non-deleted
target. Contained references resolve only within the source; logical identifiers
stay unresolved. External/URN resolution is denied and never performs a fetch.
Resolution rows record acceptance-time evidence, not continuing access grants.
An active referring resource prevents target deletion, including when its legacy
indexes are absent; this uses a conservative current-version scan. Error text
does not reveal referring IDs or counts. Removing a reference or tombstoning the
source permits a later target deletion while preserving historical evidence.

`ehrfire.search/1.0.0` remains intentionally bounded: token exact code/system
(`code` = any system, `|code` = absent system), normalized name prefix, exact local
reference, and **exact stored date lexeme**, not full FHIR date-range matching.
Unsupported parameters/modifiers, OR and composites are rejected. Query ID
constraints apply before limits/counts. Subject searches separately authorize the
target; resource access does not imply permission to dereference hidden targets.
`rebuild_search_indexes` requires UPDATE authority and current ETag; replacement
and its reindex audit are atomic, without creating a new clinical version/event.
Number/quantity/URI/range semantics and official SearchParameter conformance are
not claimed. Future extraction-version changes need an explicit rebuild plan.

## Polling delivery, without Pipeline dependencies

The selected engine is an EHR-owned **polling management command**, not Pipeline
Celery. A separately reviewed composition supplies `EHRFIRE_EVENT_TRANSPORT`, a
class implementing `publish(envelope, *, timeout_seconds) -> bool`. No concrete
network adapter is selected. It must authenticate peers, restrict destinations,
apply tenant/workload authorization and return exactly `True` only after durable
acceptance. It receives UUIDs, versions, type/classification and timestamp only;
the publisher query does not load clinical JSON, logical IDs or principal data.
`ehrfire_core/schemas/resource-change-v1.json` remains unchanged for the original
three resource types. The v2 schema covers the five synthetic foundation types
only; see [resource support](resource-support.md). Clinical/Consent events are not
enabled until their actual transitions are implemented.

Private operator commands after a reviewed migration:

```bash
python manage.py ehrfire_outbox --status
python manage.py ehrfire_outbox --dispatch --limit 100
python manage.py ehrfire_check_database_guards
```

Dispatch fails if transport selection is absent/invalid. Schedule bounded polling
under the EHR deployment's operator supervision, never a public route. Network
I/O happens after the claim transaction commits. A 60-second token-fenced lease,
20-second transport timeout contract, eight attempts, capped exponential retry
and durable dead letters handle failures. Expired owners cannot acknowledge a
new lease. A lost acknowledgement intentionally causes redelivery. There is **no
exactly-once or global ordering guarantee**; consumers must deduplicate and handle
out-of-order resource versions. Operator retry is separately opt-in, tenant-bound,
idempotent and atomically audited; the old event-only retry command is rejected.
See [operator retry](outbox-operator-retry.md) for required context, migrations,
trust boundaries and alternatives. Supervision, alert routing, actual operator
identity binding and independent audit retention remain deployment work.

`consume_event` is an internal adapter helper, not an HTTP/authentication endpoint.
The adapter must independently authenticate the producer and bind the tenant.
Receipt and handler DB effects commit together; failures roll both back. Reject
the same consumer/event ID with different content. Do not perform network side
effects in the handler: write another local outbox instead. Different databases
or broker acknowledgements require equivalent consumer-local receipt contracts;
do not give Pipeline the chart database or import chart code there.

The status command reports only aggregate counts/times. Missing required events
are an integrity incident; it does not create replacement event UUIDs and risk
duplicated side effects. Recover from reviewed backups/reconciliation evidence.
Crash/replay tests are state-machine diagnostics, not process/network recovery
acceptance or proof of live delivery.

## Integrity, roles and retained checkpoints

Migration 0004 installs PostgreSQL-only UPDATE/DELETE evidence guards, monotonic
version/pointer rules and a deferred audit/outbox requirement at version commit.
SQLite does not receive equivalent raw-SQL guards. The SQL and PostgreSQL tests
are maintained but **not locally executed**. Separate migration/table-owner and
runtime credentials are required; runtime must not own tables, inherit the owner
role, be superuser, create roles, bypass RLS or TRUNCATE evidence. The read-only
guard command checks these selected properties and expected enabled triggers;
it neither grants privileges nor establishes a complete security certification.
Current app-owner deployment configuration does not satisfy that runtime gate.

An owner/superuser can disable triggers, truncate or rewrite evidence. Hash chains
are not signatures or independently anchored storage. `verify_audit_chain`
accepts an independently retained `(sequence, hash)` checkpoint; without one,
complete suffix removal cannot be detected. Sequence-zero legacy audits remain
outside the chain. External checkpoint retention, WORM storage, DBA controls,
backup/restore tests and actual production retention policy remain required work.
Never delete data/volumes to get migrations or checks to pass.
