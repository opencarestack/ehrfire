---
name: release-check
description: Check an EHRFire Python distribution or JavaScript package for release readiness, artifact contents and downstream installation.
---

# Check a release candidate

Identify the component and distribution format. Read the root [release checklist](../../../RELEASE.md) and the component’s `RELEASE.md` for its ownership, notices and release conditions.

Build each Python wheel and sdist from the component directory. This command builds the models distribution.

```sh
(cd packages/ehrfire-models && python -m build)
```

Inspect the archives for the package’s code, declared dependencies, license and notices. For the models and API packages, check their migrations or bundled schemas as applicable. Install the candidate in a clean environment with the required public dependencies and exercise its normal import or host setup. Confirm the API’s synthetic test backend stays outside the wheel.

For the JavaScript client, run `pnpm --filter ehrfirejs pack`, inspect the tarball and verify its compiled entry points and type declarations. Record the artifact and the checks completed. Keep tagging and publication separate from a readiness review.
