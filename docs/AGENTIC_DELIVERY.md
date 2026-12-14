# Agentic delivery

Project 360 is built by a team of four people working with a team of agents. People decide what to build and
approve every change; agents plan, write tests, implement, review, fix CI and report.

## The agents

| Agent | Where it runs | What it does | Defined in |
| --- | --- | --- | --- |
| Planner | Developer's Claude Code session | Reads the issue and code; lists files, database changes, contracts, tests, risks | `.claude/agents/planner.md` |
| Excel analyst | Developer's session | Maps a sample spreadsheet's columns to Project 360 fields and writes a test fixture | `.claude/agents/excel-analyst.md` |
| Test writer | Developer's session | Writes failing tests from the acceptance criteria before any code | `.claude/agents/test-writer.md` |
| Reviewer | Developer's session | Independent review of the branch against `REVIEW.md` and the criteria | `.claude/agents/reviewer.md` |
| Delivery agent | GitHub Actions | Implements an issue labelled `agent:implement` end to end, using the agents above; answers `@claude` | `.github/workflows/claude.yml` |
| Code Review | Anthropic (Team plan) | Reviews every pull request, posts inline findings | Claude settings, `REVIEW.md` |
| CI fixer | GitHub Actions | When CI fails on an agent branch, reads the logs and pushes a fix branch | `.github/workflows/claude-ci-autofix.yml` |
| Metrics reporter | GitHub Actions, Mondays | Weekly evidence: agent share of commits and PRs, tests, lead time | `.github/workflows/agentic-metrics.yml` |

Commands in a developer's session: `/story <issue>`, `/triage <request>`, `/release-notes <milestone>`, `/fix-ci`.
A hook compiles every Python file Claude edits, so syntax errors come straight back to the agent.

## Two ways to deliver a story

- **Pair mode** (most stories): the developer runs `/story <issue>` in their Codespace and agrees the plan;
  the agents do the rest; the developer opens the pull request.
- **Delegated mode** (well-specified stories): add the label `agent:implement` to the issue. The delivery agent
  posts its plan, tests, code and self-review on a `claude/` branch with a link to open the pull request.
  The owning developer reviews it like any other.

Either way: CI, Code Review and one human approval are required before merge. Agents cannot approve or merge.

## One-time setup (tech lead)

1. Repo private, in the Sandhata GitHub organisation, `main` protected (pull request, one approval, CI).
2. Install the Claude GitHub App on the repo; turn on Code Review in the Claude admin settings.
3. Run `claude setup-token` and save the token as the repository secret `CLAUDE_CODE_OAUTH_TOKEN`
   (or use a Claude Console API key as `ANTHROPIC_API_KEY` and change the workflows' input).
4. Download the backlog Sheet's Backlog tab as CSV and run `python scripts/load_backlog_issues.py backlog.csv`
   (dry run), then again with `--apply`.
5. Run the "Agentic delivery metrics" workflow once by hand to check it.
