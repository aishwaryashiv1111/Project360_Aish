---
name: fix-ci
description: Fix a failing CI run on a pull request branch with the smallest change. Used by the CI auto-fix workflow and on request.
argument-hint: <failed run details>
---

A CI run failed. Details: $ARGUMENTS

1. Read the failing job logs and find the first real error.
2. Reproduce locally: `cd backend && python -m pytest -q` or `cd frontend && npm run build`.
3. Make the smallest fix in the code (not in the tests) unless the test itself is wrong; if so, say why.
4. Run the full checks again; both must pass.
5. Commit with `fix-ci: <what was wrong>` and push to the branch you were given. Never push to `main`.
6. Comment on the pull request: the cause, the fix, and the checks you ran.
