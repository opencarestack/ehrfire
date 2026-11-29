# EHRFire

EHRFire is an extraction-ready, Apache-2.0, FHIR R5-first clinical-record
platform under active development. The repository contains the independently
packaged Django API and libraries, the React shell, and a browser client.

The separate frontend and public capability metadata use `EHRFire` by default.
Operators can configure a different visible product name without changing
stable packages, migrations, or release provenance. See
[`docs/branding.md`](docs/branding.md).

Current scope:

- Django 6 and Django REST Framework as the only HTTP backend.
- Exact FHIR R5 `5.0.0` boundary.
- Tenant-bound, immutable resource history in PostgreSQL-compatible JSON fields.
- Explicit derived indexes for the first Patient, Encounter, and Observation searches.
- Five additional foundation resources have policy-bound synthetic repository
  support, not REST exposure. Six clinical candidates have offline structure
  tests only. See the [resource/profile support matrix](docs/resource-support.md).
- Replay-safe creates, optimistic updates/deletes, deletion tombstones, recursive
  policy-aware local-reference indexing, and content-free transactional outbox records.
- Versioned evidence/Provenance, chained access audit and an EHR-owned leased
  polling dispatcher (no delivery transport selected). See
  [kernel operations](docs/kernel-operations.md).
- No frontend or Node dependency. The retained shell lives at `examples/ehrfire-web`.
- Default-deny authorization and allowlisted `/healthz`, `/readyz` and R5 metadata.
- Generated OpenAPI/Python/browser contracts, server-controlled response metadata,
  body-only bounded search and an isolated Django-free snapshot client. Bounded
  batch/transactions are disabled by default; workload snapshots have no selected
  authenticator. See [API contracts and limitations](docs/api-contracts.md).
- Synthetic data only.
- Authorization v1.1 supports bounded exact-version SQL predicates and minimal
  authorized evidence for optional access extensions, without depending on any
  concrete extension or private policy. Default chart access still denies.

The current code is an engineering foundation. It is not a complete FHIR
server, certified health IT, medical advice, or approved for production
clinical use.

## Workspace

| Component                                | Directory                                                               |
| ---------------------------------------- | ----------------------------------------------------------------------- |
| Django models, migrations and repository | [packages/ehrfire-models](packages/ehrfire-models)                      |
| REST API and OpenAPI contract            | [packages/ehrfire-api](packages/ehrfire-api)                            |
| JavaScript and TypeScript client         | [packages/ehrfirejs](packages/ehrfirejs)                                |
| Python snapshot client                   | [packages/client](packages/client)                                      |
| Standalone Django launcher and web demo  | [manage.py](manage.py) and [examples/ehrfire-web](examples/ehrfire-web) |

See the [embedding guide](docs/embedding.md) to use the Django or REST package
in an existing project.

## Development

See the [standalone guide](docs/standalone.md) for Python and frontend checks,
local startup, and the Docker Compose setup.

The official FHIR package checksum is intentionally unresolved in
`packages/ehrfire-models/fhir-package-lock.json` because the implementation environment
could not reach the package registry. It must be downloaded, verified, vendored
or cached according to policy, and locked before claiming conformance.

EHRFire source is Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
EHRFire uses the separately maintained [pydantic-djmodel](https://github.com/opencarestack/pydantic-djmodel) package under the MIT license.
The [NOTICE](NOTICE) file includes the BSD 3-Clause license for the original OpenCareStack scaffolding.

## M01 deployment boundary

The reference Django project can boot with only these public backend packages.
`EHRFIRE_AUTHORIZATION_BACKEND` is a settings-selected core protocol; missing
selection denies clinical access, invalid selection fails startup, and backend
errors/unknown obligations deny. No shipped backend grants clinical access.
The test-only permit backend is excluded from wheels. Clinical code must use
core repository services with explicit verified authorization context.

Django labels `emrfire_tenancy` / `emrfire_fhir_store`, SQL identifiers and existing
migration keys intentionally remain stable. See the [standalone guide](docs/standalone.md) before using retained data. Do not change labels just to match the new imports.

## Local release preparation

See [ownership, security/support and release gates](RELEASE.md) and the
[unreleased changelog](CHANGELOG.md). Package registry releases and production support require separate review.
