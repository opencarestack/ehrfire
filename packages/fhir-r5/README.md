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
contained-resource enforcement and exact limitations.

## Install schema-derived Django models

Install `ehrfire-fhir-r5[orm]` and add `ehrfire_fhir_r5.orm` to
`INSTALLED_APPS`. The workspace installs the external `pydantic-djmodel`
dependency from the GitHub revision pinned in [pyproject.toml](../../pyproject.toml).
For an independent installation, install `pydantic-djmodel` from that revision
until a PyPI release includes the registry API.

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

See [standalone release and ownership constraints](RELEASE.md).
