# ehrfire-models source release boundary

Version metadata `0.1.0` is unreleased. The source remains Apache-2.0
with `LICENSE`/`NOTICE` preserved in each distribution. No public release or
production support is enabled.

After declared dependencies are available in a public-only extracted workspace:

```bash
(cd packages/ehrfire-models && python -m build)
```

Build from the extracted workspace root; local sibling package dependencies must
be present as explicit workspace members or installed approved wheels. No private
index or product service is permitted. Installed-wheel tests and metadata/license
inspection are required before approval; building alone does not prove conformance
or correct migrations. Keep test-only permit backends outside installed packages.

Named maintainer/security contacts, support/contributor policy, name clearance,
signed artifacts and exact dependency locks remain release gates. Report issues
privately to the current repository owner with synthetic reproductions only.
Never include real patient data or credentials. Preserve legacy migration labels,
security defaults and clinical denials when extracting. No Node/frontend build is
required for this Python package.
