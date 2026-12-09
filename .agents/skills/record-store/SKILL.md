---
name: record-store
description: Modify EHRFire tenant-scoped writes, resource history, reference resolution, authorization evidence or the transactional outbox.
---

# Change the record store

Trace the operation into `ehrfire_core.fhir_store.services`. Pass the server-verified authorization context through the repository boundary. Check the active tenant and membership before accessing records, including each local reference target. Use synthetic tenants with overlapping logical IDs when testing isolation.

For a mutation, follow the transaction through the version row, derived indexes, evidence, audit and outbox event. Exercise a retry and a failing write. Verify the stored version and side effects after each case. For deletion, check the current tombstone and a read of an earlier version.

For a storage migration, preserve the existing `emrfire_tenancy` and `emrfire_fhir_store` app labels and test an upgrade from the prior migration state. Exercise locking or database guard changes on disposable PostgreSQL using the same test settings as CI.

Start with `test_kernel_evidence.py`, `test_fhir_concurrency.py` or `test_migration_upgrade.py` in `packages/ehrfire-api/tests`, depending on the operation. For outbox lease or retry behavior, follow the [kernel operations guide](../../../docs/kernel-operations.md) and the [operator retry guide](../../../docs/outbox-operator-retry.md).
