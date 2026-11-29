# Operator-controlled dead-letter retry

This is a reusable operational control, not a clinical authorization grant,
transport implementation or identity provider. No HTTP endpoint is provided.
Default compositions disable retry. Existing event polling and delivery remain
separate; retry merely makes one event eligible for the existing attempt budget.

## Activation and trust boundary

A trusted settings composition may explicitly set:

```python
EHRFIRE_OUTBOX_RETRY_POLICY = "tenant-administrator/1.0.0"
```

Absent/unknown values deny. The caller must already control privileged shell or
process access and independently establish its actor. `--operator-user-id` is an
asserted existing local account key, **not authentication at the terminal**.
Use opaque account keys; never usernames, patient identifiers or credentials as
audit references. This is not an instruction to enable production use.

Every request, including a replay, reloads and locks an active tenant, active
user and active administrator membership in that tenant. A superuser without
that membership is denied. An administrator's retry authority does not grant
chart access, consent authority or the right to bypass delivery-peer checks.
Keep the process and database credentials private. Never forward untrusted HTTP
actor fields into this API or expose the management command through the edge.

## Operator procedure

1. Inspect protected queue state under existing administrative controls; verify
   the selected tenant, event and **exact stored** `dead_lettered_at` timestamp.
   `--status` remains aggregate-only and cannot disclose individual events.
2. Resolve the cause before retrying. No-op/failed transports must not count as
   accepted delivery. Do not change event payloads, identity or consumer receipts.
3. Create a request UUID for this exact intent. Invoke the command against only
   the EHRFire database, using an existing authorized local operator key:

```sh
python manage.py ehrfire_outbox --retry EVENT_UUID \
  --tenant-id TENANT_UUID --operator-user-id LOCAL_USER_KEY \
  --request-id REQUEST_UUID --reason transport-restored \
  --expected-dead-lettered-at 'EXACT_STORED_AWARE_ISO8601_TIMESTAMP'
```

The uppercase values are placeholders, not working fixtures or patient values.
Allowed reasons are `transport-restored`, `configuration-corrected` and
`operator-reviewed`. Free-text notes, credentials, incident URLs and clinical
content are not accepted. Missing context and stale/live/published targets deny
or conflict without a reset. No bulk retry, timer or transport activation occurs.

4. After a lost response, repeat **the same** request. An identical authorized
   replay reports that the request was already recorded; it does not reset a
   later failure. Changing the actor/event/reason/timestamp under the same UUID
   conflicts. A newly inspected dead-letter episode requires a new request UUID.
5. Monitor aggregate queue state and the selected transport under its separate
   runbook. A retry receipt is evidence of a committed reset, not delivery.

Trusted Python callers use `ehrfire_core.fhir_store.outbox.retry_dead_letter`
with the same required keyword arguments (`tenant_id`, `operator_user_id`,
`request_id`, `reason`, `expected_dead_lettered_at`). UUID/datetime arguments are
typed objects, not strings. `True` means a reset and receipt committed; `False`
means authorized replay. `RetryDenied` and `RetryConflict` expose sanitized errors.
The function refuses an enclosing transaction to avoid reporting success before
the caller commits. The former event-only signature intentionally no longer works.

## Evidence, migrations and alternatives

`FhirOutboxRetryReceipt` records the tenant/event, request UUID, original local
user key, membership UUID, exact policy version, reason, previous failure time,
attempt count, bounded error code and receipt timestamp/hash. Legacy exception
text becomes `unclassified`. Event identity and clinical versions/audits stay
unchanged; retry evidence is **not** FHIR Provenance/AuditEvent or clinician review.
Membership deletion is protected while referenced; deactivate it instead. A later
membership reassignment cannot rewrite the receipt's original actor key.

Migrations `0009`/`0010` under the retained `emrfire_fhir_store` label add the
receipt table and PostgreSQL evidence/immutability guards without backfilling
history. Review/apply them explicitly with migration credentials before opting
in. Never drop the receipt table, reset a retained database or delete dead letters
as an upgrade workaround. The read-only `ehrfire_check_database_guards` command
includes the new table and triggers in its runtime-role acceptance checks.

Application code and PostgreSQL guards reject ordinary receipt edits/deletes;
the checksum detects accidental tampering on replay, not a privileged attacker
who can rewrite evidence or disable triggers. Independent checkpoints, durable
denial auditing, operational identity binding, actual PostgreSQL race/role tests,
live transport acceptance and production approvals remain required.

The initial opt-in policy chooses tenant administrators to avoid adding an
unreviewed role hierarchy. Future compositions may need a dedicated operations
grant, two-person approval or verified workload identity; implement these through
a new versioned operator-policy contract rather than weakening the current
ceiling. An explicit generation UUID could replace timestamp-based episode
matching through an additive migration. Retain prior receipts and keep private
business policy out of this reusable package. No publication is authorized.
