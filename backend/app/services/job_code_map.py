"""Job-code map: matching timesheet lines to client work items, the map upload and the unmapped list (story E07-S07).

Matching rules
  * Job codes match regardless of spaces and case: 'ADO - 4883485' = 'ado-4883485'. Stored codes are never rewritten.
  * A map row may also name a project and a client. Then it only matches lines of that project and client, so a generic
    job name ('Development', 'HLD') maps by job + project + client. The most specific matching row wins.
  * A client name matches an account by the account's name or by a client alias (Admin → Client names), in any case
    or spacing ('Vodafone VOIS' → Vodafone UK).
"""
import hashlib
import re
from collections import defaultdict

from sqlalchemy.orm import Session

from ..config import settings
from ..models import Account, ClientAlias, JobCodeMap, Project, Sow, Timesheet
from .common import r2
from .reference_upload import UploadError, _columns

KEY_LEN = 80  # job_code_maps.job_code is String(80)


def norm(v) -> str:
    """Matching form of a job code, project or client name: upper case, no spaces."""
    return re.sub(r"\s+", "", str(v or "")).upper()


def match_job(m: JobCodeMap) -> str:
    return m.job_name or m.job_code


def scope_key(m: JobCodeMap) -> tuple:
    """What identifies a map row: job (any spacing or case), project, and the client only when one was given."""
    return norm(match_job(m)), norm(m.project_name), m.account_id if m.client_name else None


class Matcher:
    """Built once per request from the map and the aliases; match() is then a dictionary lookup."""

    def __init__(self, db: Session):
        self.accounts = {}
        for al in db.query(ClientAlias):
            self.accounts[norm(al.alias)] = al.account_id
        for a in db.query(Account):  # an account's own name always wins over an alias
            self.accounts[norm(a.name)] = a.id
        proj_acc = {p.id: p.account_id for p in db.query(Project)}
        self.sow_account = {s.id: proj_acc.get(s.project_id) for s in db.query(Sow)}
        self.by_job = defaultdict(list)
        for m in db.query(JobCodeMap).order_by(JobCodeMap.id):
            self.by_job[norm(match_job(m))].append(m)

    def account_for(self, client_name) -> int | None:
        return self.accounts.get(norm(client_name)) if norm(client_name) else None

    def resolve(self, job_code, project=None, client_name=None) -> tuple[JobCodeMap | None, str | None]:
        """(the matching row, None) or (None, why not). A row never matches a line whose client is another account
        than the row's SOW; a row with a client only matches lines of that client; with a project, that project.
        The most specific row wins; equally specific rows are ambiguous."""
        line_acc = self.account_for(client_name)
        found = []
        for m in self.by_job.get(norm(job_code), []) if norm(job_code) else []:
            row_acc = m.account_id or self.sow_account.get(m.sow_id)
            if line_acc and row_acc and row_acc != line_acc:
                continue
            if m.client_name and (not line_acc or m.account_id != line_acc):
                continue
            if m.project_name and norm(m.project_name) != norm(project):
                continue
            found.append((bool(m.project_name) + bool(m.client_name), m))
        if not found:
            return None, "no mapping"
        top = max(score for score, _ in found)
        best = [m for score, m in found if score == top]
        if len(best) > 1:
            return None, "ambiguous: " + ", ".join(m.job_code for m in best)
        return best[0], None

    def match(self, job_code, project=None, client_name=None) -> JobCodeMap | None:
        return self.resolve(job_code, project, client_name)[0]

    def _args(self, r):
        get = r.get if isinstance(r, dict) else lambda k: getattr(r, k, None)
        return get("job_code"), get("project_description"), get("client_name")

    def match_line(self, r) -> JobCodeMap | None:
        """r: a parsed row (dict) or a Timesheet."""
        return self.match(*self._args(r))

    def why_not(self, r) -> str | None:
        return self.resolve(*self._args(r))[1]


def _locked(db: Session):
    """(account, month) pairs signed off in reconciliation (past Draft) and (SOW, month) pairs with a monthly invoice:
    their lines must not move to a SOW behind the sign-off or the invoice."""
    from ..models import Invoice, Reconciliation
    recs = {(r.account_id, r.month) for r in db.query(Reconciliation).filter(Reconciliation.status != "Draft")}
    invoiced = {(i.sow_id, i.period) for i in db.query(Invoice).filter(Invoice.status != "Cancelled", Invoice.kind == "Monthly")}
    return recs, invoiced


def apply_to_unmapped(db: Session, start=None, end=None) -> dict:
    """Map timesheet lines that have no SOW yet (optionally within dates). Lines of a signed-off or invoiced month are
    held, not mapped. Returns {"mapped": n, "held": n}."""
    matcher = Matcher(db)
    recs, invoiced = _locked(db)
    proj_acc = {p.id: p.account_id for p in db.query(Project)}
    sow_acc = {s.id: proj_acc.get(s.project_id) for s in db.query(Sow)}
    q = db.query(Timesheet).filter(Timesheet.sow_id.is_(None))
    if start:
        q = q.filter(Timesheet.work_date >= start)
    if end:
        q = q.filter(Timesheet.work_date <= end)
    mapped = held = 0
    for ts in q:
        m = matcher.match_line(ts)
        if not m:
            continue
        month = ts.work_date.strftime("%Y-%m")
        if (sow_acc.get(m.sow_id), month) in recs or (m.sow_id, month) in invoiced:
            held += 1
            continue
        ts.sow_id, ts.team, ts.job_code_map_id = m.sow_id, ts.team or m.team, m.id
        mapped += 1
    return {"mapped": mapped, "held": held}


def unmapped(db: Session, start=None, end=None) -> list[dict]:
    """Timesheet lines with no SOW, one row per person, job, project and client, with days and why they did not map."""
    matcher = Matcher(db)
    q = db.query(Timesheet).filter(Timesheet.sow_id.is_(None))
    if start:
        q = q.filter(Timesheet.work_date >= start)
    if end:
        q = q.filter(Timesheet.work_date <= end)
    groups = {}
    for t in q:
        k = ((t.emp_code or t.staff_name or "").lower(), norm(t.job_code), norm(t.project_description), norm(t.client_name))
        g = groups.get(k)
        if not g:
            g = groups[k] = {"staff_name": t.staff_name, "emp_code": t.emp_code, "job_code": t.job_code or "(blank)",
                             "project_description": t.project_description, "client_name": t.client_name, "reason": matcher.why_not(t),
                             "hours": 0.0, "lines": 0,
                             "from": t.work_date, "to": t.work_date}
        g["hours"] += t.hours
        g["lines"] += 1
        g["from"], g["to"] = min(g["from"], t.work_date), max(g["to"], t.work_date)
    out = []
    for g in groups.values():
        hours = g.pop("hours")
        out.append({**g, "days": r2(hours / settings.hours_per_day), "from": g["from"].isoformat(), "to": g["to"].isoformat()})
    return sorted(out, key=lambda u: (u["staff_name"] or "", u["job_code"], u["project_description"] or ""))


# ------------------------------------------------------------------ upload
MAP_COLUMNS = {
    "job": ["job", "jobname", "jobcode", "zohojob", "zohojobname"],
    "project": ["project", "projectname"],
    "client": ["client", "clientname"],
    "sow": ["sow", "sownumber", "sowno", "sowref"],
    "client_code": ["workitemcode", "workitem", "clientcode", "projectcode", "projectcodedefectidpbi"],
    "budget_group": ["budgetgroup"],
    "description": ["description", "workitemdescription"],
    "wbs": ["wbs"],
    "cost_centre": ["cc", "costcentre", "costcenter"],
    "auc": ["auc"],
    "bill_rate_day": ["dayrate", "rate", "billrate", "billrateday", "rateday"],
    "team": ["team"],
    "comments": ["comments", "additionalcomments"],
    "client_lead": ["projectmanagerlead", "clientlead", "projectmanager", "lead"],
    "item_status": ["status"],
}
ITEM_FIELDS = ("client_code", "budget_group", "description", "wbs", "cost_centre", "auc", "team", "comments", "client_lead",
               "item_status")


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _key_for(job: str, project: str, client: str) -> str:
    """The unique job_code of a scoped row: 'Development | Alpha Portal | Vodafone'."""
    key = " | ".join(x for x in (job, project, client) if x)
    if len(key) > KEY_LEN:
        key = key[:KEY_LEN - 9] + " #" + hashlib.sha1(key.encode(), usedforsecurity=False).hexdigest()[:7]
    return key


JOB_LEN = 120  # job_code_maps.job_name is String(120)


def code_for(job: str, project: str | None, client: str | None, taken: set) -> str:
    """A unique job_code for a new or re-scoped row: the job itself when unscoped, else 'job | project | client';
    at most 80 characters."""
    code = _key_for(job, project or "", client or "")
    if code in taken:
        code = _key_for(code[:KEY_LEN - 9] + " #" + hashlib.sha1(f"{code}|{len(taken)}".encode(), usedforsecurity=False).hexdigest()[:7], "", "")
    return code


def upload(db: Session, rows: list[tuple[int, dict]]) -> dict:
    """Create or update map rows from the file. A row is identified by job + project + client (job codes compared
    without spaces or case). Returns rows read, created, updated and skipped rows with reasons."""
    if not rows:
        raise UploadError("The file has no rows under the header.")
    cols = _columns(rows, MAP_COLUMNS)
    missing = [name for key, name in (("job", "Job"), ("sow", "SOW")) if key not in cols]
    if missing:
        raise UploadError(f"Missing column(s): {', '.join(missing)}. Expected Job, Project, Client, SOW, Work item code, "
                          "Budget group, Description, WBS, CC, AUC and Day rate.")
    matcher = Matcher(db)
    sows = {norm(s.number): s for s in db.query(Sow)}
    proj_acc = {p.id: p.account_id for p in db.query(Project)}
    acc_names = {a.id: a.name for a in db.query(Account)}
    existing = {}
    for m in db.query(JobCodeMap):
        existing.setdefault(scope_key(m), m)
    taken = {m.job_code for m in db.query(JobCodeMap)}
    seen, created, updated, skipped = {}, 0, 0, []
    for rown, raw in rows:
        v = {k: _text(raw.get(h)) for k, h in cols.items()}
        job, project, client = v.get("job", ""), v.get("project", ""), v.get("client", "")
        if not job:
            skipped.append({"row": rown, "reason": "no Job"})
            continue
        if len(job) > JOB_LEN:
            skipped.append({"row": rown, "reason": f"{job[:30]}…: the job is longer than {JOB_LEN} characters"})
            continue
        sow = sows.get(norm(v.get("sow")))
        if not sow:
            skipped.append({"row": rown, "reason": f"{job}: SOW '{v.get('sow') or ''}' not found"})
            continue
        account_id = None
        sow_acc = proj_acc.get(sow.project_id)
        if client:
            account_id = matcher.account_for(client)
            if not account_id:
                skipped.append({"row": rown, "reason": f"{job}: client '{client}' is not an account or a client name in Admin; "
                                                        "add it under Admin → Client names"})
                continue
            if sow_acc and sow_acc != account_id:
                skipped.append({"row": rown, "reason": f"{job}: SOW {sow.number} is for {acc_names.get(sow_acc)}, "
                                                        f"not {acc_names.get(account_id)}"})
                continue
        rate = None
        if v.get("bill_rate_day"):
            try:
                rate = r2(float(v["bill_rate_day"].replace(",", "")))
            except ValueError:
                rate = -1
            if rate < 0:
                skipped.append({"row": rown, "reason": f"{job}: day rate '{v['bill_rate_day']}' is not valid"})
                continue
        key = (norm(job), norm(project), account_id)
        if key in seen:
            skipped.append({"row": rown, "reason": f"{job}: same job, project and client as row {seen[key]}"})
            continue
        seen[key] = rown
        m = existing.get(key)
        if m:
            updated += 1
        else:
            code = code_for(job, project, client, taken)
            m = JobCodeMap(job_code=code)
            db.add(m)
            taken.add(code)
            existing[key] = m
            created += 1
        # with no Client the row takes the SOW's account: it never matches another account's lines
        m.sow_id, m.job_name, m.project_name, m.client_name = sow.id, job, project or None, client or None
        m.account_id = account_id or sow_acc
        if "bill_rate_day" in cols:
            m.bill_rate_day = rate
        for f in ITEM_FIELDS:
            if f in cols:
                setattr(m, f, v.get(f) or None)
    db.flush()
    return {"rows": len(rows), "created": created, "updated": updated, "skipped": skipped}
