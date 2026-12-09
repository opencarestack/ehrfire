---
name: pr-review
description: Review an EHRFire pull request for regressions in FHIR behavior, migrations, tenant isolation, client contracts or packaging.
---

# Review a pull request

Compare the PR head with its merge base on upstream main. Read the changed entry point and its callers. Use the following questions where the diff touches that behavior.

- Can two synthetic tenants use the same logical ID while reads, searches, history and related references remain isolated?
- Does a retried or failed mutation preserve version history and the expected number of audit, receipt and outbox rows?
- Does an existing installation retain data, model names and migration history? For selection changes, inspect what happens to references when their target is omitted.
- Do the live metadata and OpenAPI describe the routes actually served? Can an embedded host mount them under its own prefix, and can existing clients consume the response?
- For packaged changes, does the installed artifact contain the expected migrations, schemas and notices?

Report each actionable finding with its file location, triggering example, observed consequence and a focused verification. Identify any backend or upgrade path still untested. Use the [testing workflow](../testing-standards/SKILL.md) to choose the relevant checks.
