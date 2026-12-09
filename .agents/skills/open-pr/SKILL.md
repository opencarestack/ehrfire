---
name: open-pr
description: Open a requested EHRFire pull request from the contributor’s fork, based on the current opencarestack/ehrfire main branch.
---

# Open a fork-based pull request

Check `git status --short --branch` and `git remote -v`. For this project, `upstream` is `opencarestack/ehrfire` and Ivan’s fork is `xmnlab/ehrfire`. Confirm the remote URLs in the checkout. Preserve any existing local work.

For each new PR, fetch upstream and create a topic branch from its main branch. Replace `docs/example-change` with the topic name.

```sh
git fetch upstream main
git switch -c docs/example-change upstream/main
```

After committing the scoped changes, inspect `git diff --stat upstream/main...HEAD` and `git diff --check upstream/main...HEAD`. Push the topic branch to the fork with `git push -u origin HEAD`.

Open the PR with base repository `opencarestack/ehrfire`, base branch `main`, and head `xmnlab:<topic-branch>` when using Ivan’s fork. Summarize the behavior and the checks actually run, including migration implications if relevant. Verify the base, head, changed files and PR URL.
