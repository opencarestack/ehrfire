# EHRFire browser client ownership, support and release preparation

## Ownership and contributions

Submit focused changes with synthetic tests, provenance and preserved
license notices. Pin and verify artifacts before a downstream cutover.

Current source license: `Apache-2.0`; read `LICENSE` and `NOTICE`.
Do not change existing license obligations, attribution or contributor provenance.
Named release/security maintainers, contributor terms, support channels and
name/package/domain clearance are unassigned release gates, not inferred owners.

## Security and support

No production-supported version or support SLA exists. Use synthetic fixtures
only. Report vulnerabilities privately to the repository owner using synthetic
reproduction steps and revision information, never public patient data or secrets.
No independent public reporting address or response-time promise is invented.
Keep credentials, real backups, patient data and proprietary policy out of tests,
source, examples and review artifacts. Review generated changes and dependencies.

## Release checklist (not authorization)

1. Select this component and destination explicitly; verify ownership, license,
   contributor policy, trademark/name/package clearance and upstream provenance.
2. Review every source file and any separately proposed history/messages/binaries;
   independently scan secrets/data/dependencies. Hashes and heuristics are not proof
   of absence of PHI, private code or license obligations.
3. Resolve and pin the declared dependencies; build/test outside private source
   paths/services/indexes. Verify wheel/sdist contents, notices and migration parity.
4. Review official conformance and clinical/security claims separately. There is
   no supported clinical deployment implied by an installable package.
5. Obtain release/signature/support approvals before tagging or publishing. Verify downstream parity,
   upgrade and rollback before cutover. Never copy private Git history wholesale.

See `CHANGELOG.md` for unreleased changes and `README.md` for component commands.
