---
name: fhir-models
description: Change EHRFire R5 schema discovery, include and exclude settings, generated Django relationships, or host-owned ORM migrations.
---

# Change R5 models and migrations

1. Start in `packages/ehrfire-models/src/ehrfire_fhir_r5/discovery.py` for selection and `orm/models.py` in the same package for Django registration. Keep one selection for the ORM and the supported public REST resources.
2. Exercise an explicit include list, an exclusion and the default. A class name selects one schema. A dotted module can also select its component classes. An empty include list selects zero models, and exclusions take precedence.
3. Check a relationship with its target both present and omitted. With Patient and Organization selected, `Patient.managing_organization` is a foreign key. With only Patient selected, the field stores JSON. Check repeated single-target references for many-to-many behavior.
4. Exercise the optional app through a host that installs `ehrfire_fhir_r5.orm` and points `MIGRATION_MODULES["ehrfire_r5_models"]` at its migrations package. Generate migrations with the intended selection, inspect table drops and field conversions, then apply them to a disposable database and check for drift. Use existing synthetic rows when testing an upgrade.

The standalone API uses the versioned record store. Exercise the optional ORM app with the host-based tests.

```sh
python -m pytest -c packages/ehrfire-models/pyproject.toml packages/ehrfire-models/tests/test_orm.py
```

See the [host setup and model selection examples](../../../packages/ehrfire-models/README.md#select-r5-models).
