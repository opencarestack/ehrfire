# EHRFire Security

Apache-2.0, independently reusable Django 6/Python 3.14 infrastructure package.
No chart ORM, tenant/clinical policy, FHIR dependency, UI, private imports or
provider/workload authentication. Publication is disabled by the repository.

Install `ehrfire_security` as an app, add `SafetyMiddleware` after Django session
and authentication middleware, and set `EHRFIRE_SECURITY` with an explicit
`service_id`. The two backends select different service IDs and databases.
Set `APP_ENV` explicitly to `development`, `test`, `ci`, `staging` or `production`;
missing or unknown environment names fail instead of silently bypassing checks.
Additive migrations own only local session-fence/termination metadata.

- Bounded bodies (default 1 MiB), targets (4 KiB), no-store/no-referrer/nosniff,
  and hashed service/account-or-peer rate counters (300 per 60-second window).
  These are provisional engineering ceilings, **not** approved SLOs/policy.
  Configure bounds in reviewed composition code; unknown/out-of-range values fail.
- Request keys never use URLs, clinical content, asserted tenant headers or
  untrusted forwarded addresses. Cache faults deny with 503; excess denies 429.
  Fixed windows can allow a double burst at boundaries. LocMem is per-process
  diagnostic protection only, not distributed/edge DoS protection. Gateways must
  separately enforce bytes/connections/timeouts/TLS; ASGI may spool before middleware.
- New authenticated sessions bind service identity, absolute login time and a
  database-backed generation. Expiry, disabled account, missing/foreign binding
  and termination invalidate subsequent requests. Default absolute age is 15
  minutes, capped at 24 hours; production policy still requires approval.
  Existing pre-M09 sessions require reauthentication. This does not terminate
  already-authorized in-flight transactions or bind future bearer/workload tokens.
- Trusted operator `terminate_service_sessions --user-id ID --reason incident`
  rotates only this service's session generation and appends termination evidence.
  Coordinate both services/IdP for a global incident. No public termination API or
  administrative privilege is minted. OIDC/PKCE and workforce proofing are absent.
- `SafeHTTPFilter` removes exception/request/extra payloads from routine HTTP
  log records. It does not sanitize arbitrary application/model/custom proxy logs.
- `check --deploy` checks explicit hosts, keys/cookies, TLS database/cache and
  other settings. It reports an open identity/workload gate unless the consuming composition
  supplies trusted `EHRFIRE_SECURITY_DEPLOYMENT_CHECKS` callables. None are
  configured here. These checks are not an environment activation toggle or
  proof of identity/release approval.
  It does not verify certificates, roles, live networks, encryption or deployment.

PostgreSQL UPDATE/DELETE guards for termination evidence are source-only until
runtime tests run. They do not protect against owners/TRUNCATE/hostile Python.
No secret rotation/KMS/IdP is selected, and no clinical release is authorized.

See [standalone release and ownership constraints](RELEASE.md).
