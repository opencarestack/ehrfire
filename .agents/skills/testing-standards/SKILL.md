---
name: testing-standards
description: Select and run EHRFire checks for Django packages, generated artifacts, PostgreSQL behavior and the browser client.
---

# Verify a change

Use the owning package’s pytest configuration. The embedding tests use the API package’s test settings.

```sh
python -m pytest -c packages/ehrfire-api/pyproject.toml packages/ehrfire-api/tests/test_embedding.py
```

For changes spanning Python packages, run `bash scripts/check-python.sh` in the activated workspace environment. It uses separate pytest invocations for the API, Python client, security and models, then checks migration drift and generated artifacts.

- Use disposable PostgreSQL for concurrency, row locks and database guards. Set `EHRFIRE_TEST_DATABASE_URL` and `EHRFIRE_SECURITY_TEST_DATABASE_URL` as appropriate. Report backend-specific skips.
- For a change to schema-derived tables, run the [ORM migration checks](../fhir-models/SKILL.md).
- For browser client behavior, install the workspace dependencies with `pnpm install --frozen-lockfile` and run `pnpm --filter ehrfirejs test`. For cross-package frontend changes, run the formatting, lint, typecheck, test and build commands in the [CI workflow](../../../.github/workflows/ci.yml).

Use synthetic fixtures. For clinical-data changes, cover the affected migration, tenant isolation, authorization, history and conformance behavior identified in [CONTRIBUTING.md](../../../CONTRIBUTING.md).
