# EHRFire Models

Django models and storage for FHIR records, starting with R5. The
`ehrfire-models` distribution includes the schema-derived models, resource
validation, and the tenant-scoped versioned record store. See the
[embedding guide](../../docs/embedding.md) to install the Django apps.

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

Clinical policy/Consent, official profiles/terminology, production
roles/retention and live delivery remain unapproved. Default-deny
authorization is unchanged.

Additive migrations preserve retained labels/data. PostgreSQL guard SQL is
maintained but has not been executed in the local diagnostic environment.
Alternate-version SQLite tests are not declared-matrix/PostgreSQL acceptance.

M05 adds composition-owned bounded profile/terminology validation, immutable native
relationship assertions (never identity/grants) and authorized read-only inspection.
Unavailable/stale required terminology denies the entire write transaction. No
real terminology provider is selected. See [resource support](../../docs/resource-support.md)
for settings, versioned event schemas, retained-data limits and the open gates.

## Install schema-derived Django models

Add `ehrfire_fhir_r5.orm` to `INSTALLED_APPS` to manage Django tables for
schema-derived R5 models directly. The workspace installs the external `pydantic-djmodel`
dependency from the GitHub revision pinned in [pyproject.toml](../../pyproject.toml).
For an independent installation, install `pydantic-djmodel` from that revision
until a PyPI release includes the registry API.

The app calls the library's `register()` function with the installed
`fhir.resources` package. Single-target FHIR references become Django
relationships. Polymorphic references and embedded FHIR data use JSON.
Django keeps its own primary key and maps the FHIR ID to `pydantic_id`.

For a reusable installation, create a migrations package in the Django project
and configure `MIGRATION_MODULES = {"ehrfire_r5_models": "myproject.fhir_migrations"}`.
Set `EHRFIRE_R5_EXCLUDE_MODELS` to omit classes or dotted import paths from both
Django discovery and the REST surface.

After installing or upgrading `fhir.resources`, run:

```bash
python manage.py makemigrations ehrfire_r5_models
```

Django compares the discovered schema with the previous migration state. Review
the generated operations before running `migrate`. The opt-in app manages
resource-specific tables. The REST API uses the versioned record store and
validates payloads against the same R5 schemas.

## Official artifact inspection and content-addressed caching

Acquire the exact archive from an approved path and independently review
its origin, digest and license.

```bash
conda activate ehrfire
python scripts/lock-fhir-package.py /path/to/package.tgz \
  --reviewed-sha256 <reviewed-64-character-sha256> --cache-dir .cache/fhir
python scripts/lock-fhir-package.py --check /path/to/package.tgz
```

The inspector checks bounds, regular members, paths/duplicates, metadata and
selected StructureDefinition identities/snapshot paths without extraction or
execution. Cache entries use the archive digest and are not overwritten.
Matching self-declared metadata is **not proof of publisher authenticity**; a
separately reviewed expected digest is mandatory before changing the lock.
The committed lock still has unresolved integrity because downloads failed.

See [standalone release and ownership constraints](RELEASE.md).
