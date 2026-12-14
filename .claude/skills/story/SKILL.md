---
name: story
description: Deliver one backlog story from its GitHub issue with the agent team (planner, test-writer, reviewer), tests first from the acceptance criteria, ending in a commit ready for a pull request. Use when asked to work on a story or issue number.
argument-hint: <issue number>
disable-model-invocation: true
---

Deliver GitHub issue #$ARGUMENTS as one small, reviewed change, using the project's agents.

1. **Branch.** `git switch main && git pull && git switch -c story/$ARGUMENTS-<short-name>`.
2. **Plan — planner agent.** Use the planner subagent on issue #$ARGUMENTS. Show its plan to the developer and
   wait for agreement. If the planner flags unclear acceptance criteria, stop and ask.
3. **Formats — excel-analyst agent** (only if the story reads or writes a spreadsheet). Use it on the anonymised
   sample in `samples/` before writing tests.
4. **Tests first — test-writer agent.** Use the test-writer subagent with the agreed plan. Confirm the new tests
   fail for the right reason.
5. **Implement.** Write the code until the new tests and the full suite pass:
   `cd backend && python -m pytest -q`, and `cd frontend && npm run build` if the UI changed.
6. **Review — reviewer agent.** Use the reviewer subagent on the branch. Fix every high and medium finding, then
   run the checks again.
7. **Commit.** Message starts with the issue number, e.g. `#42 Upload leave sheet from Excel`, and keeps the
   `Co-Authored-By: Claude` trailer (it feeds the agentic delivery metrics).
8. **Hand over.** Summarise: what changed, the test for each acceptance criterion, the reviewer's findings and
   how they were fixed, anything left open. The developer pushes and opens the pull request with
   `Closes #$ARGUMENTS`.
