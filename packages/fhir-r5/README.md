# EHRFire FHIR R5

This Apache-2.0 package is the R5-specific boundary. FHIR R5 `5.0.0` is the
structural authority; `fhir.resources==8.3.0` remains the required, replaceable
Python implementation. The registry now distinguishes eight synthetic repository
types, six offline-only clinical candidates and deferred resources. The original
three-resource REST surface is unchanged. **Nothing here activates a new endpoint.**

## M05 resource/profile foundation

`catalog.py` and packaged `resource-support.json` distinguish structural validation,
repository, generation, search/history, REST and conformance stages. `profiles.py`
provides exact-version constraints; `terminology.py` defines pinned, fail-closed
provider contracts without a real provider or licensed code content. Rules are
bounded presence/extension/Coding checks, not an official IG/FHIRPath engine.
Default clinical approval is always false. See the extraction-local
[resource-support guide](../../docs/resource-support.md) for composition settings,
contained-resource enforcement and exact limitations. These additions do not
alter or approve the uninstalled M03 hybrid artifacts described below.

## M03 status

`hybrid/` implements an **uninstalled, synthetic-only** Patient/Observation
projection experiment. `generated/` contains static Django source and a manifest,
but they record the actual diagnostic environment (`fhir.resources 8.2.0`,
Pydantic 2.13.4, Django 6.0.5), **not accepted inputs**. No requirement was downgraded.
`ProjectionRepository` rejects these artifacts unless a developer explicitly
selects diagnostic mode. That option is not a production permission/policy switch.
The ordinary reference/private compositions do not install the generated app.

Official archive acquisition, pinned-environment regeneration, PostgreSQL,
independent builds and official-validator acceptance remain open. Do not claim
FHIR conformance from Pydantic validation, synthetic fixtures or a metadata check.

## Install schema-derived Django models

Install `ehrfire-fhir-r5[projections]` and add `ehrfire_fhir_r5.orm` to
`INSTALLED_APPS`. The workspace installs the external `pydantic-djmodel`
dependency from the GitHub revision pinned in [pyproject.toml](../../pyproject.toml).
For an independent installation, install `pydantic-djmodel` from that revision
until a PyPI release includes the registry and compiler APIs.

The app calls the library's `register()` function with the installed
`fhir.resources` package. Single-target FHIR references become Django
relationships. Polymorphic references and embedded FHIR data use JSON.
Django keeps its own primary key and maps the FHIR ID to `pydantic_id`.

For a reusable installation, create a migrations package in the Django project
and configure `MIGRATION_MODULES = {"ehrfire_r5_models": "myproject.fhir_migrations"}`.
The standalone API can use the same configuration via its Django settings module.
Set `EHRFIRE_R5_EXCLUDE_MODELS` to a list of class names or dotted class paths
if the project needs to omit particular models.

After installing or upgrading `fhir.resources`, run:

```bash
python manage.py makemigrations ehrfire_r5_models
```

Django compares the discovered schema with the previous migration state. Review
the generated operations before running `migrate`. The app is opt-in and uses
its own tables, independently of EHRFire's working resource store and REST API.

## Official artifact inspection and content-addressed caching

Activate Conda `hipercare` before local commands. Acquire the exact archive from
an approved path, independently review its origin/digest/license, then run:

```bash
conda activate ehrfire
python scripts/lock-fhir-package.py /path/to/package.tgz \
  --reviewed-sha256 <reviewed-64-character-sha256> --cache-dir .cache/fhir
python scripts/lock-fhir-package.py --check /path/to/package.tgz
python scripts/validate-fhir-package-lock.py --strict --archive /path/to/package.tgz
```

The inspector checks bounds, regular members, paths/duplicates, metadata and
selected StructureDefinition identities/snapshot paths without extraction or
execution. Cache entries use the archive digest and are not overwritten.
Matching self-declared metadata is **not proof of publisher authenticity**; a
separately reviewed expected digest is mandatory before changing the lock.
The committed lock still has unresolved integrity because downloads failed.
The default validator is metadata-only; `--strict` requires real locked bytes.

## Hybrid policy and preservation

The `fhir_hybrid/1.0.0` policy is registered outside `pydantic-djmodel` and accepts
only the reviewed projection DTOs in `hybrid/schema.py`. Full FHIR resources are
validated first; these DTOs are derived views, not competing FHIR definitions.
The manifest inventories every selected and residual field, actual dependency and
FHIR model-file hashes, and mapping/codec/reference/narrative implementation hashes.
Strict generation additionally verifies the official archive and selected paths.

| Concern                                                      | Representation                                                                                                         |
| ------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------- |
| Patient/Observation selected fields                          | Native nullable scalar columns; field presence remains distinct                                                        |
| Names, identifiers, codes/codings, quantities and components | Owned models; repetitions have child rows and unique ordinals                                                          |
| FHIR decimal                                                 | Original JSON number lexeme in text, not an invented fixed-precision DecimalField                                      |
| Dates/dateTimes                                              | Original lexeme, including partial dates, precision and offsets                                                        |
| Primitive values/extensions                                  | Selected values plus explicit residual `_field` JSON; unequal-length arrays retain their original shape                |
| Choice fields                                                | Source-derived discriminator, value-presence flag and SQL exclusivity/coherence constraints for projected alternatives |
| References                                                   | Original text/identifier/path plus classification; no clinical-target FK, fetch or implicit resolution                 |
| Unselected fields, Extension, primitive metadata, contained  | Explicitly inventoried residual wire JSON, never silently dropped                                                      |
| Narrative                                                    | Original passive-subset XHTML preserved; preview is escaped text only                                                  |

The [R5 JSON rules](https://hl7.org/fhir/R5/json.html) distinguish primitive
values from `_field` metadata and require decimal presentation precision to be
preserved. `hybrid.wire.loads()` therefore uses Decimal and rejects duplicate
keys/non-finite values; `dumps()` rejects binary floats rather than pretending
lost precision can be recovered. Its sorted output is **our stable snapshot
encoding, not the official FHIR canonicalization algorithm**. Existing chart
hashes/serialization have not been changed.

[Reference rules](https://hl7.org/fhir/R5/references.html) permit several reference
forms. Classification preserves relative, versioned, absolute, contained, logical,
URN and unresolved values, including references in residual/contained fields.
Every reference stays unresolved. An absolute URL never identifies a local tenant.
Policy-aware resolution remains later repository work.

The [Narrative specification](https://hl7.org/fhir/R5/narrative.html) restricts
XHTML. This MVP chooses a narrower passive subset: no declarations, entities,
processing instructions, scripts, links, images, CSS or active attributes.
Rejected input can only be previewed as escaped diagnostic text. There is no
XML external-resource processing or raw-HTML frontend rendering.

Only base Patient/Observation profile canonicals (optionally `|5.0.0`) are
allowlisted for this structural experiment. Unknown clinical/implementation-guide
profiles, unsupported contained types, nested contained resources, empty elements
and unpaired primitive nulls fail closed. This is not US Core or clinical approval.

## Generation and validation

The old script name remains as the operator entry point, but the JSON-fallback
spike has been replaced:

```bash
conda activate ehrfire
python \
  packages/fhir-r5/scripts/generate_django_spike.py --archive /path/to/package.tgz
python \
  packages/fhir-r5/scripts/generate_django_spike.py --archive /path/to/package.tgz --check
pytest \
  -c packages/fhir-r5/pyproject.toml packages/fhir-r5/tests
```

`--diagnostic` explicitly records unaccepted local inputs. `--check` compares
source and manifest bytes without rewriting either; codes are 0=match,
1=drift, 2=invalid/unavailable required inputs. CI wires diagnostic freshness and
synthetic tests, not a conformance waiver. The committed diagnostic fingerprints
will deliberately fail on another matrix until reviewed regeneration is committed.
Do not downgrade dependencies to make those fingerprints match.

Tests create a new SQLite database/migration module, never a retained application
schema. They verify persisted selected/residual content, exact number/date lexemes,
aliases, ordering, primitive metadata, contained/reference forms, malicious
narrative rejection, choice constraints, tenant/version rejection, tampering,
transaction rollback and review-only schema-change proposals. Official examples,
validator output and real projection-upgrade migration evidence are still missing.

`ProjectionSnapshot` is a **test harness envelope**, not a new clinical system of
record. The adapter is create/read only and requires explicit tenant UUID/source
version on every lookup. M04 must integrate selected generated projections into
the existing authorized resource/version transaction, audit/outbox and retention
lifecycle. No composition installation, live migration, source publication, model
call or clinical data processing was approved by this work.

See [standalone release and ownership constraints](RELEASE.md).
