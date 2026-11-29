# pydantic-djmodel

To discover a package's Pydantic classes during Django startup, add this to an
installed Django app's `models.py`:

```python
from pydantic_djmodel import register_models

register_models(globals(), "my_schemas", app_label="my_app")
```

The registry reads models defined in the module and its immediate child modules.
Pass `exclude=["SomeModel", "my_schemas.details.OtherModel"]` to omit definitions.
Run Django's `makemigrations` as usual after changing the source package.

MIT build-time compiler from Pydantic v2 model graphs to **checked-in** Django
models. This temporary workspace copy retains the original OSL Incubator
provenance in [UPSTREAM.md](UPSTREAM.md). No domain, application, or jurisdiction
policy belongs in this package.

## Supported contract

- Python 3.14 / Django 6; Pydantic `>=2.11,<3`. Exact resolved-version acceptance
  is pending; local diagnostic evidence is documented at the repository level.
- Generation/inspection/CLI import Pydantic, **not Django**, and never call
  `django.setup()`. Generated source and the optional persistence adapter need
  Django. No startup model generation, dynamic Django classes, automatic schema
  migration or publication is provided.
- Stable dependency-first graph traversal retains recursive back edges as named
  static relationships. Finite recursive **values** work; cyclic values fail.
- Scalars include typed enums/literals, dates/datetimes/times/durations, UUID,
  bytes, URI and constrained decimals. Decimal precision must be explicit
  (`Field(max_digits=..., decimal_places=...)`) or supplied by a trusted override.
  Strings/numeric bounds have validators; supported numeric/temporal bounds also
  have database checks. Pydantic remains the validator for arbitrary model-level,
  URL, union and collection constraints; arbitrary Python validators are not
  translated into SQL.
- Nested models use protected one-to-one component relations. Ordered scalar
  and component lists use child tables, parent FKs, and unique parent/ordinal
  constraints. Each `Mapper.persist()` creates a fresh owned graph, not shared
  mutable components. Direct ORM writes do **not** enforce all Pydantic rules.
- Source fields/aliases/validation aliases/serialization aliases, defaults,
  omission/nullability, constraints, union alternatives/discriminators, source
  validators and core-schema fingerprints are retained in the IR/manifest.
  Factories execute only when the consumer creates its Pydantic value, not during
  generation or migrations. Runtime/source provenance can explicitly be unknown;
  missing values are not invented.

## Explicit mapping policies

`default` maps scalars, owned models and supported ordered lists. Other constructs
fail with a model/field path. `preserve` additionally selects **tagged JSON v1**
for maps, tuples, sets, unions, mixed literals and external references. Tagged
JSON preserves dictionary key types, decimal lexical precision, union model/enum
identity, order and omission. Non-finite/opaque values, root models, allowed extra
fields, excluded fields and callable discriminators require a consumer adapter.
There is no implicit arbitrary-object serialization.

`Annotated[str, ExternalReference("example:v1")]` marks an external **value**;
it never becomes a guessed database foreign key. The consumer owns resolution.

Trusted build-time plugins can call `register_profile(MappingProfile(name,
version, selector))`; the selector returns `FieldMapping("scalar" | "owned" |
"ordered" | "json", preservation=...)`. JSON must explicitly select
`tagged-value-v1`. Registration cannot replace an existing profile. Unknown
strategies fail closed. Existing `FieldOverride` expressions and the explicit
`unknown_type_strategy="json"` option remain available, but custom field
expressions require a consumer-owned runtime adapter. None of these hooks is an
untrusted-code sandbox.

## Development CLI

Activate the project's Conda environment before local commands:

```bash
conda activate ehrfire
pydantic-djmodel inspect example.schemas:Example
pydantic-djmodel generate --config generation.toml
pydantic-djmodel check --config generation.toml
pydantic-djmodel diff --config generation.toml
```

Import paths, plugins and field expressions are trusted development code only.
Paths in configuration are relative to the TOML file. Example:

```toml
schema_version = "1.0.0"
models = ["example.schemas:Example"]
module_name = "example.models"
app_label = "example"
source = "example/models.py"
manifest = "example/schema-manifest.json"
mapping_profile = "preserve"
# generator_commit = "<actual reviewed generator commit>"

[source_metadata]
schema_version = "example/1"
```

`schema` prints the configuration JSON Schema, also packaged as
`pydantic_djmodel/config.schema.json`. Exit codes: **0** success/unchanged,
**1** stale artifacts or manifest changes, **2** invalid input/import/I/O.
`check` compares both files byte-for-byte without writing them. `generate` writes
only changed files. `diff` compares the committed manifest with fresh generation,
prints classified **review proposals**, and never writes/applies a migration.
Run `check` separately to detect hand-edited source. Renames/backfills/reversals
always need human review and explicit consumer migration tests.

Manifest v3 includes configuration/input/output/binding hashes, generator version
and supplied commit, installed Python/Django/Pydantic versions, mapping-policy
version, model tables/relationships/constraints and caller-owned source metadata.
Missing commit or optional Django installation is recorded as `null`. This is a
format change from manifest v2; no retained artifacts/databases are auto-upgraded.
Input dependency versions and policy are part of reproducibility, not timestamps.

## Persisting and reconstructing

```python
from example import models  # Already generated, installed and explicitly migrated.
from example.schemas import Example, Component
from pydantic_djmodel import Mapper

mapper = Mapper(models, [Example, Component])  # Every source model in the graph.
row = mapper.persist(validated_example)
restored = mapper.reconstruct(row, Example)
```

The adapter validates the static binding against source fingerprints, revalidates
Pydantic invariants, writes transactionally, and re-reads before committing.
`_djmodel_state` preserves field presence and typed scalar values; ordered scalar
rows have `_djmodel_value`. They are **not** an independent source of truth:
reconstruction checks every preserved scalar against its SQL projection and
rejects disagreement or lossy conversion. Typed JSON is used only where the
mapping policy explicitly selected it. Codecs resolve types solely from the
caller's trusted class registry, never by importing stored identifiers.

This is a generic **create/reconstruct** adapter, not an update API, authorization
boundary, retention engine, audit system or concurrent snapshot protocol.
Consumers must authorize access and choose appropriate transaction isolation.
Do not bulk-edit generated projections or delete graphs piecemeal: root deletion
can leave protected components orphaned; cleanup/updates require an explicit
consumer transaction. Non-idempotent validators, database precision/range loss
and unsupported scalar conversions fail rather than silently corrupt a value.
SQLite diagnostics do not establish PostgreSQL precision/concurrency behavior.

## Tests and standalone verification (no Docker)

```bash
conda activate ehrfire
python -c 'import hypothesis'
pytest -c packages/pydantic-djmodel/pyproject.toml packages/pydantic-djmodel/tests
packages/pydantic-djmodel/scripts/check-standalone.sh
```

The standalone script copies only this package into a disposable workspace,
resolves its test group independently, builds wheel/sdist, replaces the editable
install with the wheel and runs tests against that installation. It clears
inherited source paths and touches no retained database. Tests include golden
source/schema, diagnostics, migration proposals, property tests and explicitly
created SQLite databases with generated migrations. Golden updates are reviewed
source changes, never automatic production migrations. Dependency locks, the
approved version matrix, Hypothesis execution and a successful standalone build
remain required acceptance evidence; offline diagnostic passes are not substitutes.

## Local release preparation

See [ownership, security/support and release gates](RELEASE.md) and the
[unreleased changelog](CHANGELOG.md). Package registry releases require separate review.
