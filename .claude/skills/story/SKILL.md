---
name: story
description: Implement one backlog story from its GitHub issue, tests first from the acceptance criteria, ending in a pull request. Use when asked to work on a story or issue number.
argument-hint: <issue number>
disable-model-invocation: true
---

Implement GitHub issue #$ARGUMENTS as one small, reviewed change.

1. Read the issue with `gh issue view $ARGUMENTS`. Its acceptance criteria are the spec. If they are unclear or
   contradict the code, stop and ask before writing anything.
2. Create a branch from an up-to-date `main`: `git switch main && git pull && git switch -c story/$ARGUMENTS-<short-name>`.
3. Plan first: list the files you will change, using the module table in CLAUDE.md, and say which ones are shared
   files (models, seed, App.jsx, ui.jsx). Wait for the developer to agree to the plan.
4. Write the tests first, one or more per acceptance criterion, in `backend/tests/`. Run them and show that they fail.
5. Implement until the tests pass. Keep database changes additive. Keep mock mode working.
6. Run the full checks: `cd backend && python -m pytest -q` and `cd frontend && npm run build`. Both must pass.
7. Commit with a message that starts with the issue number, e.g. `#42 Upload leave sheet from Excel`.
8. Summarise for the developer: what changed, which acceptance criteria each test covers, anything left open.
   The developer pushes the branch and opens the pull request with `Closes #$ARGUMENTS` in its description.
