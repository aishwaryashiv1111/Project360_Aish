#!/usr/bin/env python3
"""Load the Project 360 backlog into GitHub issues, so people and agents work from the same stories.

Input: the Backlog tab of the backlog Sheet, downloaded as CSV (columns: Story ID, Epic, Story, User story,
Acceptance criteria, Priority, Points, Release, Status, Depends on).

Creates (only with --apply; the default is a dry run that prints what it would do):
  - labels: story, agent:implement, agent:fix-ci, module:<epic>, priority:<must|should|could>
  - milestones R1..R5 with their go-live dates
  - one issue per story, titled "<Story ID> <Story>", body = user story + acceptance criteria + points + dependencies
Stories already present (same Story ID in the title) are skipped, so it is safe to run twice.

Stories whose release needs the org environment (hosting, sign-in, deployment, monitoring, cut-over, real data)
are also labelled needs:org-environment, so the proof can leave them for later.

Uses the GitHub REST API through `gh api` only, so it works wherever gh is signed in.

Usage: python scripts/load_backlog_issues.py backlog.csv [--apply] [--release R1]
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
FIXED_LABELS = {"story": "0e8a16", "bug": "d73a4a", "agent:implement": "5319e7", "agent:fix-ci": "5319e7",
                "needs:org-environment": "bfd4f2",
                "priority:must": "d93f0b", "priority:should": "fbca04", "priority:could": "c5def5"}
ORG_ENV_STORIES = {"E01-S01", "E01-S02", "E01-S04", "E01-S05", "E01-S07", "E12-S03", "E13-S03", "E13-S05"}


def gh(*args, check=True):
    return subprocess.run(["gh", *args], capture_output=True, text=True, check=check).stdout


def repo_name() -> str:
    url = subprocess.run(["git", "remote", "get-url", "origin"], capture_output=True, text=True, check=True).stdout.strip()
    return re.sub(r"\.git$", "", re.sub(r"^.*github\.com[:/]", "", url))


def api(path: str, method: str = "GET", data: dict | None = None, check=True):
    args = ["api", "-X", method, f"repos/{repo_name()}/{path}"]
    if data is not None:
        args += ["--input", "-"]
    r = subprocess.run(["gh", *args], input=json.dumps(data) if data is not None else None,
                       capture_output=True, text=True)
    if check and r.returncode != 0:
        raise SystemExit(f"gh api {method} {path} failed: {r.stdout}{r.stderr}")
    return json.loads(r.stdout) if r.stdout.strip() else None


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
    if "--release" in sys.argv:
        only = sys.argv[sys.argv.index("--release") + 1]
        rows = [r for r in rows if (r.get("Release") or "").startswith(only)]
    modules = {module_of(r["Epic"]) for r in rows if r.get("Epic")}
    print(f"{len(rows)} stories, {len(modules)} modules, apply={apply}")

    existing_titles, milestone_no = set(), {}
    if apply:
        page = 1
        while True:
            batch = api(f"issues?state=all&per_page=100&page={page}")
            existing_titles |= {i["title"].split(" ")[0] for i in batch}
            if len(batch) < 100:
                break
            page += 1
        have_labels = {l["name"] for l in api("labels?per_page=100")}
        for name, colour in {**FIXED_LABELS, **{m: "1d76db" for m in modules}}.items():
            if name not in have_labels:
                api("labels", "POST", {"name": name, "color": colour})
        milestone_no = {m["title"]: m["number"] for m in api("milestones?state=all&per_page=100")}
        for title, due in MILESTONES.values():
            if title not in milestone_no:
                milestone_no[title] = api("milestones", "POST", {"title": title, "due_on": f"{due}T12:00:00Z"})["number"]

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
        if sid in ORG_ENV_STORIES:
            labels.append("needs:org-environment")
        title = f"{sid} {r['Story'].strip()}"
        if not apply:
            print(f"  would create: {title}  [{', '.join(labels)}]  milestone={milestone}")
            continue
        issue = {"title": title, "body": body, "labels": labels}
        if milestone:
            issue["milestone"] = milestone_no[milestone]
        print("  created:", api("issues", "POST", issue)["html_url"])


if __name__ == "__main__":
    main()
