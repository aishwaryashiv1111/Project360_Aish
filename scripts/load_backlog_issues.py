#!/usr/bin/env python3
"""Load the Project 360 backlog into GitHub issues, so people and agents work from the same stories.

Input: the Backlog tab of the backlog Sheet, downloaded as CSV (columns: Story ID, Epic, Story, User story,
Acceptance criteria, Priority, Points, Release, Status, Depends on).

Creates (only with --apply; the default is a dry run that prints what it would do):
  - labels: story, agent:implement, agent:fix-ci, module:<epic>, priority:<must|should|could>
  - milestones R1..R5 with their go-live dates
  - one issue per story, titled "<Story ID> <Story>", body = user story + acceptance criteria + points + dependencies
Stories already present (same Story ID in the title) are skipped, so it is safe to run twice.

Usage: python scripts/load_backlog_issues.py backlog.csv [--apply]
"""
import csv
import json
import re
import subprocess
import sys

MILESTONES = {
    "R1": ("R1 Reconcile from Excel", "2027-01-05"),
    "R2": ("R2 SOWs, POs and trackers", "2027-01-19"),
    "R3": ("R3 Billing and invoice register", "2027-02-02"),
    "R4": ("R4 Auto-sync from Zoho", "2027-02-16"),
    "R5": ("R5 Accounting and analytics", "2027-03-02"),
}
FIXED_LABELS = {"story": "0e8a16", "agent:implement": "5319e7", "agent:fix-ci": "5319e7",
                "priority:must": "d93f0b", "priority:should": "fbca04", "priority:could": "c5def5"}


def gh(*args, check=True):
    return subprocess.run(["gh", *args], capture_output=True, text=True, check=check).stdout


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40]


def module_of(epic: str) -> str:
    """'E07 Timesheets and reconciliation' -> 'module:timesheets-and-reconciliation'."""
    return "module:" + slug(re.sub(r"^E\d+\s*", "", epic))


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    apply = "--apply" in sys.argv
    rows = list(csv.DictReader(open(sys.argv[1], newline="", encoding="utf-8-sig")))
    modules = {module_of(r["Epic"]) for r in rows if r.get("Epic")}
    print(f"{len(rows)} stories, {len(modules)} modules, apply={apply}")

    existing_titles = set()
    if apply:
        existing_titles = {i["title"].split(" ")[0] for i in json.loads(gh("issue", "list", "--state", "all", "--limit", "1000", "--json", "title"))}
        for name, colour in {**FIXED_LABELS, **{m: "1d76db" for m in modules}}.items():
            gh("label", "create", name, "--color", colour, "--force")
        repo = json.loads(gh("repo", "view", "--json", "nameWithOwner"))["nameWithOwner"]
        have = {m["title"] for m in json.loads(gh("api", f"repos/{repo}/milestones?state=all&per_page=100"))}
        for title, due in MILESTONES.values():
            if title not in have:
                gh("api", f"repos/{repo}/milestones", "-f", f"title={title}", "-f", f"due_on={due}T12:00:00Z")

    for r in rows:
        sid = r["Story ID"].strip()
        if not sid or sid in existing_titles:
            continue
        rel = (r.get("Release") or "").strip()[:2]
        milestone = MILESTONES.get(rel, (None,))[0]
        body = (f"{r['User story'].strip()}\n\n### Acceptance criteria\n\n{r['Acceptance criteria'].strip()}\n\n"
                f"**Epic:** {r['Epic']}  \n**Priority:** {r['Priority']}  \n**Points:** {r['Points']}  \n"
                f"**Depends on:** {r.get('Depends on') or '—'}  \n**Status at import:** {r.get('Status') or '—'}\n")
        labels = ["story", module_of(r["Epic"]), f"priority:{r['Priority'].strip().lower()}"]
        title = f"{sid} {r['Story'].strip()}"
        if not apply:
            print(f"  would create: {title}  [{', '.join(labels)}]  milestone={milestone}")
            continue
        args = ["issue", "create", "--title", title, "--body", body, "--label", ",".join(labels)]
        if milestone:
            args += ["--milestone", milestone]
        print("  created:", gh(*args).strip())


if __name__ == "__main__":
    main()
