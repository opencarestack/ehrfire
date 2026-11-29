# ehrfire-client (Python)

Apache-2.0, Django-free Python 3.14 contracts and a narrow EHRFire snapshot
client. No chart ORM, HTTP library, credentials, cache or retry policy is included.
Package registry publishing is disabled.

`Client(transport, tenant_id).create_snapshot(request)` validates the generated
v1 request and response shapes, tenant/resource/version correspondence, collection
Bundle hash and no-store media contract. `ClientError` never includes a response
body or transport exception. This is a bounded JSON Schema subset validator, not
a FHIR validator or general-purpose JSON Schema implementation.

The injected `Transport` owns a fixed approved origin, workload credentials,
TLS verification, deadlines and response-byte limits. It must reject redirects
and never log credentials or clinical content. No network adapter or approved
workload identity provider is shipped. Do not supply browser sessions or create
delegation identities from client-controlled headers. A snapshot is evidence of
one authorized retrieval, never a reusable access grant or chart-write authority.

The API contract generator emits `generated.py` and the packaged OpenAPI file;
do not hand-edit these DTOs. Backend extraction requires no Node/frontend build:

```bash
python scripts/generate-api-contracts.py --check
pytest \
  -c packages/client/pyproject.toml packages/client/tests
```

See the extraction-local [API guide](../../docs/api-contracts.md) for limits,
default-deny behavior and unimplemented clinical contracts. Use synthetic data only.

See [standalone release and ownership constraints](RELEASE.md).
