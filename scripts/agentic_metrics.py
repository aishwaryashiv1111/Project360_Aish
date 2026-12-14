#!/usr/bin/env python3
"""Agentic delivery metrics for Project 360: how much of the delivery the agents did, and how fast it moved.

Counts from git (always) and from GitHub pull requests (with --github, needs the gh CLI signed in):
  - commits, and those written by or with Claude (author claude[bot] or a `Co-Authored-By: Claude` trailer)
  - lines changed, test lines added, test functions in the suite
  - pull requests merged, those opened by the agent (branch claude/* or label agent:implement),
    median hours from opened to merged, Claude review / agent comments on them, and those approved
    by a person other than the author (the tester)
  - bugs raised (issues labelled bug), bugs fixed, median hours from raised to fixed

Usage: python scripts/agentic_metrics.py --since 2026-12-14 [--until 2027-03-05] [--github] [--out report.md]
"""
import argparse
import json
import re
import statistics
import subprocess
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEP = "\x1e"


def run(*cmd: str) -> str:
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=True).stdout


def is_agent(author: str, body: str) -> bool:
    return "claude" in author.lower() or bool(re.search(r"co-authored-by:\s*claude", body, re.I))


def git_stats(since: str, until: str | None) -> dict:
    args = ["git", "log", f"--since={since}", f"--format={SEP}%H%x1f%an%x1f%B", "--numstat"]
    if until:
        args.insert(3, f"--until={until}")
    out = run(*args)
    commits = agent = 0
    added = removed = agent_added = test_added = 0
    for chunk in out.split(SEP)[1:]:
        head, _, rest = chunk.partition("\x1f")
        author, _, tail = rest.partition("\x1f")
        body_lines, stats = [], []
        for line in tail.splitlines():
            m = re.match(r"^(\d+|-)\t(\d+|-)\t(.+)$", line)
            (stats if m else body_lines).append(m or line)
        body = "\n".join(body_lines)
        a = is_agent(author, body)
        commits += 1
        agent += a
        for m in stats:
            plus = int(m.group(1)) if m.group(1) != "-" else 0
            minus = int(m.group(2)) if m.group(2) != "-" else 0
            added += plus
            removed += minus
            agent_added += plus if a else 0
            test_added += plus if m.group(3).startswith("backend/tests/") else 0
    tests = sum(len(re.findall(r"^def test_", p.read_text(), re.M)) for p in (ROOT / "backend/tests").glob("test_*.py"))
    return {"commits": commits, "agent_commits": agent, "lines_added": added, "lines_removed": removed,
            "agent_lines_added": agent_added, "test_lines_added": test_added, "tests_in_suite": tests}


def gh_stats(since: str, until: str | None) -> dict:
    query = f"merged:>={since}" + (f" merged:<={until}" if until else "")
    prs = json.loads(run("gh", "pr", "list", "--state", "merged", "--search", query, "--limit", "500",
                         "--json", "number,createdAt,mergedAt,headRefName,labels,author"))
    hours, agent_prs, claude_comments = [], 0, 0
    for pr in prs:
        created = datetime.fromisoformat(pr["createdAt"].replace("Z", "+00:00"))
        merged = datetime.fromisoformat(pr["mergedAt"].replace("Z", "+00:00"))
        hours.append((merged - created).total_seconds() / 3600)
        labels = {l["name"] for l in pr.get("labels", [])}
        if pr["headRefName"].startswith("claude") or "agent:implement" in labels or "claude" in pr["author"]["login"].lower():
            agent_prs += 1
        detail = json.loads(run("gh", "pr", "view", str(pr["number"]), "--json", "comments,reviews"))
        claude_comments += sum("claude" in (c.get("author") or {}).get("login", "").lower()
                               for c in detail.get("comments", []) + detail.get("reviews", []))
    human_approved = 0
    for pr in prs:
        detail = json.loads(run("gh", "pr", "view", str(pr["number"]), "--json", "reviews"))
        approvers = {(r.get("author") or {}).get("login", "") for r in detail.get("reviews", []) if r.get("state") == "APPROVED"}
        human_approved += any(a and "claude" not in a.lower() and a != pr["author"]["login"] for a in approvers)
    bugs = json.loads(run("gh", "issue", "list", "--state", "all", "--label", "bug", "--limit", "500",
                          "--search", f"created:>={since}" + (f" created:<={until}" if until else ""),
                          "--json", "number,createdAt,closedAt"))
    fix_hours = [(datetime.fromisoformat(b["closedAt"].replace("Z", "+00:00"))
                  - datetime.fromisoformat(b["createdAt"].replace("Z", "+00:00"))).total_seconds() / 3600
                 for b in bugs if b.get("closedAt")]
    return {"prs_merged": len(prs), "agent_prs": agent_prs, "human_approved": human_approved,
            "bugs_raised": len(bugs), "bugs_closed": len(fix_hours),
            "median_hours_to_fix": round(statistics.median(fix_hours), 1) if fix_hours else None,
            "median_hours_to_merge": round(statistics.median(hours), 1) if hours else None,
            "claude_review_comments": claude_comments}


def pct(a: int, b: int) -> str:
    return f"{100 * a / b:.0f}%" if b else "—"


def report(since: str, until: str | None, g: dict, h: dict | None) -> str:
    rows = [
        ("Commits", g["commits"]),
        ("Commits written by or with Claude", f'{g["agent_commits"]} ({pct(g["agent_commits"], g["commits"])})'),
        ("Lines added", g["lines_added"]),
        ("Lines added in agent commits", f'{g["agent_lines_added"]} ({pct(g["agent_lines_added"], g["lines_added"])})'),
        ("Test lines added", f'{g["test_lines_added"]} ({pct(g["test_lines_added"], g["lines_added"])} of all lines)'),
        ("Test functions in the suite now", g["tests_in_suite"]),
    ]
    if h:
        rows += [
            ("Pull requests merged", h["prs_merged"]),
            ("Opened by the delivery agent", f'{h["agent_prs"]} ({pct(h["agent_prs"], h["prs_merged"])})'),
            ("Median hours from opened to merged", h["median_hours_to_merge"]),
            ("Claude review and agent comments", h["claude_review_comments"]),
            ("Approved by a tester or another person", f'{h["human_approved"]} ({pct(h["human_approved"], h["prs_merged"])})'),
            ("Bugs raised by testers", h["bugs_raised"]),
            ("Bugs fixed", h["bugs_closed"]),
            ("Median hours from bug raised to fixed", h["median_hours_to_fix"]),
        ]
    out = [f"# Agentic delivery metrics: {since} to {until or 'today'}", "", "| Measure | Value |", "| --- | --- |"]
    out += [f"| {k} | {v} |" for k, v in rows]
    out += ["", "Agents cannot approve or merge pull requests: every change needs a tester's approval before it merges."]
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", required=True)
    ap.add_argument("--until")
    ap.add_argument("--github", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args()
    text = report(a.since, a.until, git_stats(a.since, a.until), gh_stats(a.since, a.until) if a.github else None)
    if a.out:
        Path(a.out).write_text(text)
    print(text)


if __name__ == "__main__":
    main()
