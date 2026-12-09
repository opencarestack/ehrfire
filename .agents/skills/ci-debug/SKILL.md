---
name: ci-debug
description: Diagnose a failing EHRFire GitHub Actions Python, frontend or containers job and reproduce the failing step locally.
---

# Diagnose a CI failure

Open the checks on the PR head being investigated. Identify the first failed command and its output, then use that revision’s [CI workflow](../../../.github/workflows/ci.yml) to match the environment.

| Job or symptom       | Reproduce or inspect                                                                                                                                                    |
| -------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Python tests         | Use the failing package’s `-c` argument from `scripts/check-python.sh`. Match the PostgreSQL service for database-specific failures.                                    |
| Generated file drift | Run the failing generator with `--check`. Inspect its source input, regenerate with the same script, then review the output diff.                                       |
| Frontend             | Read the Node and pnpm versions from `package.json`. Install with the frozen lockfile and rerun the exact failed pnpm script.                                           |
| Containers           | Set a disposable `POSTGRES_PASSWORD`. Check the Compose config and build, wait for the database, run the migration, then request FHIR metadata through the web service. |

Rerun the failing step after the fix, then the affected job. Record the commit, command and result in the PR. For an infrastructure failure, retain the log evidence that distinguishes it from a source change.
