---
name: release-notes
description: Write the user-facing release note for a release milestone from its merged pull requests. Use on release day.
argument-hint: <milestone, e.g. "R1 Reconcile from Excel">
disable-model-invocation: true
---

Write the release note for milestone "$ARGUMENTS".

1. List merged pull requests and closed issues in the milestone:
   `gh pr list --state merged --search 'milestone:"$ARGUMENTS"' --json number,title,body,mergedAt`.
2. Group changes by who uses them (PMO, Finance, Account Heads, management). For each: what they can do now, and
   which Excel or manual step they can stop.
3. Add "Known limits" for anything deferred, and "How to get help".
4. Plain words, no internal file names. Save to `docs/releases/<milestone-slug>.md` and show it.
5. Add one line of delivery facts from `python scripts/agentic_metrics.py --since <release start date>`.
