# Agentic delivery

Project 360 is built by one developer directing a team of agents, with a test team checking every change.
The developer decides what to build and agrees each plan; agents plan, write tests, implement, review, fix CI
and report; testers test each pull request by hand and approve it. Agents cannot approve or merge.

## Who does what

| Who | Does | Needs |
| --- | --- | --- |
| Developer (one) | Agrees plans, runs `/story` on hard stories, hands clear stories and bugs to the delivery agent, checks agent pull requests, merges after a tester approves | Org Claude seat, GitHub write access, Codespaces |
| Agents | Plan, write failing tests, implement, self-review, fix CI, write release notes, report metrics | The repo setup below |
| Testers | Write manual test cases from acceptance criteria, test each pull request in their own Codespace, raise bugs with the Bug template, approve the pull request | GitHub account with write access; no Claude seat |
| Rest of the team | Anonymise sample files, finance acceptance testing, user guide, Zoho and accounting access requests, release communication | GitHub access to raise and comment on issues |

## The agents

| Agent | Where it runs | What it does | Defined in |
| --- | --- | --- | --- |
| Planner | Developer's Claude Code session | Reads the issue and code; lists files, database changes, contracts, tests, risks | `.claude/agents/planner.md` |
| Excel analyst | Developer's session | Maps a sample spreadsheet's columns to Project 360 fields and writes a test fixture | `.claude/agents/excel-analyst.md` |
| Test writer | Developer's session | Writes failing tests from the acceptance criteria before any code | `.claude/agents/test-writer.md` |
| Reviewer | Developer's session | Independent review of the branch against `REVIEW.md` and the criteria | `.claude/agents/reviewer.md` |
| Delivery agent | GitHub Actions | Implements an issue (story or bug) labelled `agent:implement` end to end; answers `@claude` | `.github/workflows/claude.yml` |
| CI fixer | GitHub Actions | When CI fails on an agent branch, reads the logs and pushes a fix | `.github/workflows/claude-ci-autofix.yml` |
| Metrics reporter | GitHub Actions, Mondays | Agent share of commits and PRs, tests, lead time, tester approvals, bugs and time to fix | `.github/workflows/agentic-metrics.yml` |
| Code Review | Anthropic (Team or Enterprise plan) | Reviews every pull request; turned on once the org environment is approved | Claude admin settings, `REVIEW.md` |

Commands in the developer's session: `/story <issue>`, `/triage <request>`, `/release-notes <milestone>`, `/fix-ci`.
A hook compiles every Python file Claude edits, so syntax errors come straight back to the agent.

## The developer's day

- Morning: `/triage` new requests and the testers' bugs; label the clear stories and bugs `agent:implement`
  so the delivery agent works on them in parallel; start `/story` on the hardest story (money logic, shared files).
- During the day: check each agent pull request as it arrives; ask for changes with `@claude` comments.
- Afternoon: fix what testers rejected (usually by labelling the bug `agent:implement`); merge what testers approved.
- Up to three streams at once: one pair-mode story in a worktree (`claude --worktree <name>`) and the delivery agent
  on GitHub for the rest.

## The proof (before the org environment)

Run on the existing personal repo, in Codespaces, with Zoho and accounting in mock mode and anonymised samples only.

1. Make the repo private. Upgrade the owner account to GitHub Pro so `main` can be protected on a private repo:
   pull request required, one approval, CI must pass. Add the testers as collaborators with write access.
2. Install the Claude GitHub App on the repo. Run `claude setup-token` with the org Claude seat (after confirming
   it may be used for the proof) and save it as the repository secret `CLAUDE_CODE_OAUTH_TOKEN`.
3. Download the backlog Sheet's Backlog tab as CSV and run `python scripts/load_backlog_issues.py backlog.csv`
   (dry run), then again with `--apply`.
4. Run the "Agentic delivery metrics" workflow once by hand to check it.

When the org environment is approved: move the repo into the Sandhata GitHub organisation, turn on Code Review,
switch the token to the org account, and connect Zoho and accounting with real credentials.
