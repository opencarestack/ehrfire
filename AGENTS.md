# Working on EHRFire

Use synthetic, non-identifiable fixtures and keep the public packages independent of proprietary services and policy. Start with the [contribution guide](CONTRIBUTING.md).

Run the commands in these skills from the repository root using the [development environment](docs/standalone.md). Pick the workflow that matches the change.

| Task                                                              | Skill                                                             |
| ----------------------------------------------------------------- | ----------------------------------------------------------------- |
| Scope a feature or fix and find the owning package                | [Implement a feature](.agents/skills/implement-feature/SKILL.md)  |
| Change R5 model selection, references or schema-derived tables    | [FHIR models and migrations](.agents/skills/fhir-models/SKILL.md) |
| Change a tenant-scoped read, write, history entry or outbox event | [Record store](.agents/skills/record-store/SKILL.md)              |
| Change a public route, OpenAPI schema or generated client type    | [API contracts](.agents/skills/api-contracts/SKILL.md)            |
| Choose local checks for a change                                  | [Testing](.agents/skills/testing-standards/SKILL.md)              |
| Reproduce a failing GitHub Actions job                            | [CI diagnosis](.agents/skills/ci-debug/SKILL.md)                  |
| Review a branch or pull request                                   | [PR review](.agents/skills/pr-review/SKILL.md)                    |
| Open a pull request from the contributor’s fork                   | [Open a PR](.agents/skills/open-pr/SKILL.md)                      |
| Verify the contents of a distribution before release              | [Release checks](.agents/skills/release-check/SKILL.md)           |
