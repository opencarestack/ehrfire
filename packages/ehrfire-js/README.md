# @ehrfire/js

JavaScript and TypeScript browser client with generated EHRFire v1 types. The
separate [Python client](../client) handles workload snapshots.
It is outside the backend distribution; neither Django nor backend extraction
needs Node or this package. Publication remains disabled (`private: true`).

The thin client supports same-origin resource reads and body-only POST searches
for the original Patient/Encounter/Observation experiment. Requests include the
tenant and session credentials, searches require CSRF, redirects are rejected,
and caching is disabled. Request paths/types and returned resource identities are
checked; failures are sanitized. It does not validate full FHIR resources.

There is no browser workload/snapshot method, chart-writing workflow, clinical
UI, offline PHI cache or authorization decision here. The server remains the
policy authority. Test transports use synthetic fixtures only.

`src/schema.ts` comes from `scripts/generate-api-contracts.py`;
do not maintain parallel DTOs. Use `pnpm --filter @ehrfire/js test`,
`typecheck` and `build` with the declared Node/pnpm toolchain after workspace
resolution. The plain-Node tests exercise the browser transport contract without
a running service; they are not full frontend or declared-toolchain acceptance.

## Usage

The default exports use the same-origin standalone API. For a mounted
Django app, create a client with `createEhrfireClient({ basePath: "/records" })`.

Run `pnpm --filter @ehrfire/js pack` in this workspace to build a tarball
with JavaScript and type declarations. See the [embedding guide](../../docs/embedding.md).

## Local release preparation

See [ownership, security/support and release gates](RELEASE.md) and the
[unreleased changelog](CHANGELOG.md). Package registry releases require separate review.

Standalone source commands (Node 24 and pnpm 11.22 after supported installation):

```bash
pnpm install
pnpm typecheck
pnpm test
pnpm build
```

TypeScript configuration and its declared development dependency are local to
this package. `private: true` remains set; a successful build is not publication
approval. No backend, chart authority, UI framework or private service is needed.
