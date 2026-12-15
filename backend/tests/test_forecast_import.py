"""E06-S04: upload the rate card, then a SOW's forecast workbook priced from it (story #43).

Every workbook here is built in the test in the forecast template's layout, with made-up classes, roles, sheet,
project and milestone names. The only file read from disk is docs/samples/Sample_Rate_Card.xlsx, an invented rate card.
Line cells are formulas as in the template; cached_values() writes the values Excel would have saved with them.
"""
import csv as csvmod
import io
import math
import re
import zipfile
from datetime import date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from openpyxl.utils import get_column_letter

from app.main import app

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
SAMPLE_RATE_CARD = Path(__file__).resolve().parents[2] / "docs" / "samples" / "Sample_Rate_Card.xlsx"

CARD_HEAD = ["Class", "Role", "Location", "Currency", "Day Rate", "Valid From", "Valid To"]
FY = (datetime(2026, 4, 1), datetime(2027, 3, 31))
CARD_ROWS = [
    ["X 1", "Delivery Lead", "UK", "GBP", 900, *FY],                                   # row 2
    ["X 2", "Test Analyst", "UK", "GBP", 500, *FY],                                    # row 3
    ["X 2", "Test Analyst", "India", "GBP", 200, *FY],                                 # row 4
    ["X 3", "Platform Engineer", "India", "GBP", 250, datetime(2026, 4, 1), datetime(2026, 12, 31)],  # row 5
    ["X 3", "Platform Engineer", "India", "GBP", 260, datetime(2027, 1, 1), datetime(2027, 12, 31)],  # row 6: next rate
    ["X 4", "", "UK", "GBP", 400, *FY],                                                # row 7: no role
    ["X 4", "Data Engineer", "UK", "GBP", "abc", *FY],                                 # row 8: rate not a number
    ["X 4", "Data Engineer", "UK", "GBP", 450, datetime(2027, 3, 31), datetime(2026, 4, 1)],  # row 9: dates reversed
    ["x 1 ", "Delivery Lead", "uk", "GBP", 900, *FY],                                  # row 10: repeat of row 2
]

MONTHS = ["Dec'26", "Jan'27", "Feb'27", "Mar'27"]
UK_USED = [0, 20, 20, 21]
IN_USED = [10, 18, 20, 22]
# (class, role, location, FTE, adjustment per month) -> days = ROUNDUP(FTE x days used, 0) + adjustment
LINES = [
    ("X 1", "Delivery Lead", "UK", 0.2, [0, 0, 0, -1]),          # 0 4 4 4 = 12 x 900 = 10,800
    ("x 2 ", " Test Analyst", "uk", 1, [0, -2, 0, 0]),           # 0 18 20 21 = 59 x 500 = 29,500 (spaces and case)
    ("X 2", "Test Analyst", "India", 2, [0, 0, 0, 0]),           # 20 36 40 44 = 140 x 200 = 28,000
    ("X 3", "Platform Engineer", "India", 1, [0, 0, 0, 0]),      # Dec 10 x 250 + Jan-Mar 60 x 260 = 18,100
    ("Z 9", "Imaginary Role", "UK", 1, [0, 0, 0, 0]),            # no rate on the card: skipped
]
MILESTONES = [("Synthetic kick-off", 0.3, datetime(2027, 1, 29)), ("Synthetic mid point", 0.3, datetime(2026, 2, 26)),
              ("Synthetic close", 0.3, datetime(2027, 3, 15))]  # 90%, and the second date is outside the period


# ------------------------------------------------------------------ workbook builders
def card_xlsx(rows, head=CARD_HEAD) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Rate card"
    ws.append(head)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def card_csv(rows) -> bytes:
    out = io.StringIO()
    w = csvmod.writer(out)
    w.writerow(CARD_HEAD)
    for r in rows:
        w.writerow([v.strftime("%Y-%m-%d") if isinstance(v, datetime) else v for v in r])
    return out.getvalue().encode()


def cached_values(raw: bytes, sheet_no: int, values: dict) -> bytes:
    """Write the cached value of formula cells (what Excel saves next to each formula) into an openpyxl workbook."""
    zin = zipfile.ZipFile(io.BytesIO(raw))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == f"xl/worksheets/sheet{sheet_no}.xml":
                xml = data.decode()
                for coord, v in values.items():
                    xml = re.sub(rf'(<c r="{coord}"[^>]*>(?:<f>[^<]*</f>))<v\s*/?>(?:</v>)?', rf"\g<1><v>{v}</v>", xml)
                data = xml.encode()
            zout.writestr(item, data)
    return out.getvalue()


def forecast_xlsx(lines=LINES, milestones=MILESTONES, months=MONTHS, uk=UK_USED, india=IN_USED, cache=True,
                  used_as_formulas=False, sheet="TST-FC-01", period=(datetime(2026, 12, 1), datetime(2027, 3, 31)),
                  odd_formula_row=None) -> bytes:
    """The forecast template's layout: an Info sheet, then the SOW sheet with working days (rows 2-7), the line table
    (header row 10, lines from row 11, then Total) and the milestone table to the right below it."""
    wb = Workbook()
    info = wb.active
    info.title = "Info"
    info["B1"] = "Man days (2027)"
    info["B3"], info["B4"] = "UK", "India"
    for j, m in enumerate(months):
        info.cell(1, 3 + j, m)
        info.cell(3, 3 + j, uk[j])
        info.cell(4, 3 + j, india[j])
    ws = wb.create_sheet(sheet)
    n = len(months)
    cols = [get_column_letter(5 + j) for j in range(n)]  # E, F, ...
    total_col = get_column_letter(5 + n)
    ws["C1"] = "Man days"
    for j, m in enumerate(months):
        ws.cell(1, 5 + j, m)
    ws.cell(1, 5 + n, "Total")
    ws["R1"], ws["S1"], ws["R2"], ws["S2"], ws["R3"], ws["S3"] = "Start Date", period[0], "End Date", period[1], "Price", "T&M"
    cache = dict() if cache else None
    for row, label, src, factor in ((2, "UK Working Days", uk, None), (3, "UK Forecast Days", None, 0.92), (4, "Days used (UK)", uk, "used"),
                                    (5, "India Working Days", india, None), (6, "India Forecast Days", None, 0.95),
                                    (7, "Days used (India)", india, "used")):
        ws.cell(row, 3, label)
        for j, c in enumerate(cols):
            if factor is None:
                ws[f"{c}{row}"] = f"=Info!{get_column_letter(3 + j)}{3 if row == 2 else 4}"
                if cache is not None:
                    cache[f"{c}{row}"] = src[j]
            elif factor == "used":
                if used_as_formulas:
                    ws[f"{c}{row}"] = f"={c}{row - 2}"
                    if cache is not None:
                        cache[f"{c}{row}"] = src[j]
                else:
                    ws[f"{c}{row}"] = src[j]
            else:
                base = uk if row == 3 else india
                ws[f"{c}{row}"] = f"=ROUNDUP({c}{row - 1}*{factor},0)"
                if cache is not None:
                    cache[f"{c}{row}"] = math.ceil(base[j] * factor)
    ws["A9"], ws["B9"] = "Project Name", "Synthetic test project"
    for j, h in enumerate(["Class", "Role", "Location", "FTE", *months, "Mandays", "Applicable Day Rate", "Total Price"]):
        ws.cell(10, 1 + j, h)
    r = 11
    for cls, role, loc, fte, adj in lines:
        ws.cell(r, 1, cls), ws.cell(r, 2, role), ws.cell(r, 3, loc), ws.cell(r, 4, fte)
        used_row = 4 if loc.strip().lower() == "uk" else 7
        used = uk if used_row == 4 else india
        for j, c in enumerate(cols):
            f = f"=ROUNDUP($D{r}*{c}${used_row},0)" + (f"{adj[j]:+d}" if adj[j] else "")
            if odd_formula_row == r and j == 1:
                f = f"=Info!{get_column_letter(3 + j)}3*$D{r}"  # not the template's pattern
            ws[f"{c}{r}"] = f
            if cache is not None:
                cache[f"{c}{r}"] = math.ceil(round(fte * used[j], 9)) + adj[j]
        ws[f"{total_col}{r}"] = f"=SUM({cols[0]}{r}:{cols[-1]}{r})"
        if cache is not None:
            cache[f"{total_col}{r}"] = sum(cache[f"{c}{r}"] for c in cols)
        ws.cell(r, 6 + n, 111)  # the template's own 'Applicable Day Rate': ignored, the rate card is used
        r += 1
    ws.cell(r, 3, "Total")
    ms_row = r + 2
    ws.cell(ms_row, 15, "Milestone Name"), ws.cell(ms_row, 17, "% of payment"), ws.cell(ms_row, 18, "Amount")
    ws.cell(ms_row, 19, "Milestone Date")
    for k, (name, pct, d) in enumerate(milestones, 1):
        ws.cell(ms_row + k, 15, name), ws.cell(ms_row + k, 17, pct), ws.cell(ms_row + k, 19, d)
    ws.cell(ms_row + len(milestones) + 1, 15, "Total")
    buf = io.BytesIO()
    wb.save(buf)
    raw = buf.getvalue()
    return cached_values(raw, 2, cache) if cache else raw


# ------------------------------------------------------------------ API helpers
@pytest.fixture(scope="module")
def c():
    with TestClient(app) as client:
        yield client


def login(c, who):
    r = c.post("/api/auth/login", json={"email": f"{who}@sandhata.com", "password": "Project360!"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def upload_card(c, h, content, name="rate-card.xlsx", kind=XLSX):
    return c.post("/api/rate-cards/upload", headers=h, files={"file": (name, content, kind)})


def upload_forecast(c, h, sow_id, content, name="forecast.xlsx"):
    return c.post(f"/api/sows/{sow_id}/forecast/upload", headers=h, files={"file": (name, content, XLSX)})


def new_sow(c, h, title, start="2026-12-01", end="2027-03-31"):
    project = next(p for p in c.get("/api/projects", headers=h).json() if p["currency"] == "GBP")
    r = c.post("/api/sows", json={"project_id": project["id"], "title": title, "value": 0, "start_date": start, "end_date": end},
               headers=h)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def sow(c, h, sid):
    r = c.get(f"/api/sows/{sid}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def audit_rows(entity, action):
    from app.db import SessionLocal
    from app.models import AuditLog
    with SessionLocal() as db:
        return [(a.entity_id, a.detail) for a in db.query(AuditLog).filter(AuditLog.entity == entity, AuditLog.action == action)
                .order_by(AuditLog.id)]


def cards(c, h, grade=None):
    rows = c.get("/api/rate-cards", headers=h).json()
    return [r for r in rows if grade is None or (r.get("grade") or "").strip().lower() == grade.lower()]


@pytest.fixture(scope="module")
def card(c):
    r = upload_card(c, login(c, "finance"), card_xlsx(CARD_ROWS))
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope="module")
def imported(c, card):
    pmo = login(c, "pmolead")
    sid = new_sow(c, pmo, "Forecast import test SOW")
    r = upload_forecast(c, pmo, sid, forecast_xlsx())
    assert r.status_code == 200, r.text
    return sid, r.json()


# ------------------------------------------------------------------ criterion 1: rate card upload
def test_rate_card_upload_reports_created_and_skipped_rows_with_reasons(c, card):
    assert (card["rows"], card["created"], card["updated"]) == (9, 5, 0)
    reasons = {s["row"]: s["reason"] for s in card["skipped"]}
    assert set(reasons) == {7, 8, 9, 10}, card["skipped"]
    assert "Role" in reasons[7]
    assert "Day Rate" in reasons[8]
    assert "Valid To" in reasons[9]
    assert "row 2" in reasons[10]
    fin = login(c, "finance")
    t3 = sorted(cards(c, fin, "X 3"), key=lambda r: r["valid_from"])
    assert [(r["role"], r["location"], r["currency"], r["bill_rate_day"], r["valid_from"], r["valid_to"]) for r in t3] == [
        ("Platform Engineer", "India", "GBP", 250, "2026-04-01", "2026-12-31"),
        ("Platform Engineer", "India", "GBP", 260, "2027-01-01", "2027-12-31")]


def test_new_rate_card_rows_have_no_cost_and_say_so(c, card):
    """The file has no day cost: new rows get cost 0 and the reply lists them as 'cost not set'."""
    assert card["cost_not_set"] == 5
    assert all(r["cost_rate_day"] == 0 for r in cards(c, login(c, "finance"), "X 1"))


def test_rate_card_upload_again_updates_in_place_and_keeps_the_cost(c, card):
    fin = login(c, "finance")
    row = cards(c, fin, "X 2")[0]
    assert c.put(f"/api/rate-cards/{row['id']}", json={"cost_rate_day": 123}, headers=fin).status_code == 200
    before = len(cards(c, fin))
    changed = [list(r) for r in CARD_ROWS[:5]]
    changed[0][4] = 950  # T 1 Delivery Lead UK: new day rate
    rep = upload_card(c, fin, card_csv(changed), name="rate-card.csv", kind="text/csv").json()
    assert (rep["rows"], rep["created"], rep["updated"], rep["unchanged"], rep["skipped"]) == (5, 0, 1, 4, [])
    assert len(cards(c, fin)) == before
    assert [r["bill_rate_day"] for r in cards(c, fin, "X 1")] == [950]
    assert next(r for r in cards(c, fin, "X 2") if r["id"] == row["id"])["cost_rate_day"] == 123
    # put the rate back for the forecast tests
    upload_card(c, fin, card_csv(CARD_ROWS[:1]), name="rate-card.csv", kind="text/csv")
    assert [r["bill_rate_day"] for r in cards(c, fin, "X 1")] == [900]


def test_rate_card_upload_is_finance_and_pmo_only_and_audited(c, card):
    content = card_xlsx(CARD_ROWS[:1])
    assert upload_card(c, login(c, "sales"), content).status_code == 403
    assert upload_card(c, login(c, "pmolead"), content).status_code == 200
    rows = audit_rows("RateCard", "upload")
    assert len(rows) >= 2 and rows[-1][1]["rows"] == 1


def test_rate_card_file_without_the_columns_is_refused(c):
    r = upload_card(c, login(c, "finance"), card_xlsx([["x", "y"]], head=["Name", "Other"]))
    assert r.status_code == 422 and "Day Rate" in r.json()["detail"]


def test_sales_still_sees_no_day_cost_on_the_rate_card(c, card):
    assert all("cost_rate_day" not in r for r in cards(c, login(c, "sales")))


# ------------------------------------------------------------------ criteria 2-4: forecast upload priced from the card
def test_forecast_upload_reports_lines_read_created_and_skipped(c, imported):
    _, rep = imported
    assert rep["sheet"] == "TST-FC-01"
    assert (rep["lines_read"], rep["lines_created"]) == (5, 4)
    assert len(rep["skipped"]) == 1 and rep["skipped"][0]["row"] == 15
    assert "no rate" in rep["skipped"][0]["reason"].lower() and "Z 9" in rep["skipped"][0]["reason"]


def test_each_line_takes_the_rate_card_rate_ignoring_spaces_and_case(c, imported):
    sid, _ = imported
    s = sow(c, login(c, "pmolead"), sid)
    got = sorted((f["grade"], f["role"], f["location"], f["fte"], f["bill_rate_day"], f["mandays"], f["rate_status"])
                 for f in s["forecast_lines"])
    assert got == sorted([
        ("X 1", "Delivery Lead", "UK", 0.2, 900, {"2027-01": 4, "2027-02": 4, "2027-03": 4}, "Standard"),
        ("x 2", "Test Analyst", "uk", 1, 500, {"2027-01": 18, "2027-02": 20, "2027-03": 21}, "Standard"),
        ("X 2", "Test Analyst", "India", 2, 200, {"2026-12": 20, "2027-01": 36, "2027-02": 40, "2027-03": 44}, "Standard"),
        ("X 3", "Platform Engineer", "India", 1, 250, {"2026-12": 10}, "Standard"),
        ("X 3", "Platform Engineer", "India", 1, 260, {"2027-01": 18, "2027-02": 20, "2027-03": 22}, "Standard"),
    ])


def test_forecast_value_is_days_times_rate_and_matches_the_workbook(c, imported):
    sid, rep = imported
    assert (rep["total_mandays"], rep["total_value"], rep["currency"]) == (281, 86400, "GBP")
    f = sow(c, login(c, "pmolead"), sid)["forecast"]
    assert (f["total_mandays"], f["revenue"]) == (281, 86400)


def test_template_day_rate_column_is_ignored_with_a_warning(c, imported):
    _, rep = imported
    assert any("111" in w["message"] for w in rep["warnings"])


SAMPLE_MONTHS, SAMPLE_UK, SAMPLE_IN = ["Feb'27", "Mar'27", "Apr'27", "May'27"], [19, 22, 20, 21], [20, 21, 19, 22]
SAMPLE_LINES = [("T 1", "Delivery Lead", "UK", 0.5, [0, 0, 0, 0]),          # 10 11 10 11 = 42 x 980 = 41,160
                ("T 3 ", "Test Analyst", "UK", 1, [0, -1, 0, 0]),           # 19 21 20 21 = 81 x 540 = 43,740
                ("T 4", "Platform Engineer", "India", 2, [0, 0, -3, 0]),    # 40 42 35 44 = 161 x 270 = 43,470
                ("T 5", "Data Engineer", "India", 1.5, [0, 0, 0, 0])]       # 30 32 29 33 = 124 x 260 = 32,240


def test_sample_rate_card_prices_a_workbook_in_the_template_layout(c):
    """Criterion 4 with the invented sample rate card (docs/samples): 408 mandays, GBP 160,610; milestones 25/40/35%."""
    fin, pmo = login(c, "finance"), login(c, "pmolead")
    r = upload_card(c, fin, SAMPLE_RATE_CARD.read_bytes(), name="Sample_Rate_Card.xlsx")
    assert r.status_code == 200 and r.json()["skipped"] == [] and r.json()["rows"] == 12, r.text
    wb = forecast_xlsx(lines=SAMPLE_LINES, months=SAMPLE_MONTHS, uk=SAMPLE_UK, india=SAMPLE_IN, milestones=[
        ("Made-up M1", 0.25, datetime(2027, 3, 12)), ("Made-up M2", 0.4, datetime(2027, 4, 23)),
        ("Made-up M3", 0.35, datetime(2027, 5, 28))], period=(datetime(2027, 2, 1), datetime(2027, 5, 31)))
    sid = new_sow(c, pmo, "Sample layout SOW", "2027-02-01", "2027-05-31")
    rep = upload_forecast(c, pmo, sid, wb).json()
    assert (rep["lines_created"], rep["skipped"], rep["total_mandays"], rep["total_value"]) == (4, [], 408, 160610)
    by = {(f["grade"].strip(), f["location"]): (sum(f["mandays"].values()), f["bill_rate_day"]) for f in sow(c, pmo, sid)["forecast_lines"]}
    assert by == {("T 1", "UK"): (42, 980), ("T 3", "UK"): (81, 540), ("T 4", "India"): (161, 270), ("T 5", "India"): (124, 260)}
    ms = sorted((m["name"], m["amount"]) for m in sow(c, pmo, sid)["milestones"])
    assert ms == [("Made-up M1", 40152.5), ("Made-up M2", 64244), ("Made-up M3", 56213.5)]
    assert rep["milestones"]["percent_total"] == 100 and not any("100%" in w["message"] for w in rep["warnings"])


# ------------------------------------------------------------------ formulas without saved values
def test_missing_cached_values_are_worked_out_from_fte_and_days_used(c, card):
    """A workbook never opened in Excel: the line formulas have no values, but 'Days used' are typed numbers, so
    ROUNDUP(FTE x days used, 0) +/- the adjustment is worked out exactly as Excel would."""
    pmo = login(c, "pmolead")
    sid = new_sow(c, pmo, "Formula fallback SOW")
    rep = upload_forecast(c, pmo, sid, forecast_xlsx(cache=False)).json()
    assert (rep["lines_created"], rep["total_mandays"], rep["total_value"]) == (4, 281, 86400)


def test_line_is_skipped_when_its_formulas_cannot_be_worked_out(c, card):
    pmo = login(c, "pmolead")
    sid = new_sow(c, pmo, "Formula skip SOW")
    rep = upload_forecast(c, pmo, sid, forecast_xlsx(cache=False, used_as_formulas=True)).json()
    assert rep["lines_created"] == 0
    assert all("save the workbook in Excel first" in s["reason"] for s in rep["skipped"] if s["row"] != 15)
    assert sow(c, pmo, sid)["forecast_lines"] == []  # nothing imported, nothing replaced
    sid2 = new_sow(c, pmo, "Odd formula SOW")
    rep = upload_forecast(c, pmo, sid2, forecast_xlsx(cache=False, odd_formula_row=12)).json()
    assert rep["lines_created"] == 3 and any(s["row"] == 12 and "save the workbook" in s["reason"] for s in rep["skipped"])


# ------------------------------------------------------------------ criterion 5: milestones
def test_milestones_are_created_as_percent_of_forecast_value(c, imported):
    sid, rep = imported
    ms = sorted((m["name"], m["amount"], m["due_date"]) for m in sow(c, login(c, "pmolead"), sid)["milestones"])
    assert ms == [("Synthetic close", 25920, "2027-03-15"), ("Synthetic kick-off", 25920, "2027-01-29"),
                  ("Synthetic mid point", 25920, "2026-02-26")]
    assert (rep["milestones"]["created"], rep["milestones"]["updated"], rep["milestones"]["percent_total"]) == (3, 0, 90)


def test_percentages_not_adding_to_100_and_dates_outside_the_period_are_reported(c, imported):
    _, rep = imported
    msgs = " | ".join(w["message"] for w in rep["warnings"])
    assert "90%" in msgs and "100%" in msgs
    assert "Synthetic mid point" in msgs and "2026-02-26" in msgs


def test_rounding_difference_goes_on_the_last_milestone_when_they_total_100(c, card):
    pmo = login(c, "pmolead")
    sid = new_sow(c, pmo, "Milestone rounding SOW")
    wb = forecast_xlsx(lines=[("X 1", "Delivery Lead", "UK", 0.2, [0, 0, 0, -1])], milestones=[
        ("Synthetic A", 0.3333, datetime(2027, 1, 29)), ("Synthetic B", 0.3333, datetime(2027, 2, 26)),
        ("Synthetic C", 0.3334, datetime(2027, 3, 15))])
    rep = upload_forecast(c, pmo, sid, wb).json()
    ms = {m["name"]: m["amount"] for m in sow(c, pmo, sid)["milestones"]}
    assert rep["total_value"] == 10800
    assert ms == {"Synthetic A": 3599.64, "Synthetic B": 3599.64, "Synthetic C": 3600.72}
    assert round(sum(ms.values()), 2) == 10800


# ------------------------------------------------------------------ criterion 6: replace, signed SOWs, audit
def test_uploading_again_replaces_the_forecast_never_doubling_it(c, card):
    pmo = login(c, "pmolead")
    sid = new_sow(c, pmo, "Re-upload SOW")
    upload_forecast(c, pmo, sid, forecast_xlsx())
    rep = upload_forecast(c, pmo, sid, forecast_xlsx()).json()
    s = sow(c, pmo, sid)
    assert (len(s["forecast_lines"]), s["forecast"]["total_mandays"], s["forecast"]["revenue"]) == (5, 281, 86400)
    assert len(s["milestones"]) == 3 and (rep["milestones"]["created"], rep["milestones"]["updated"]) == (0, 3)
    assert rep["replaced_lines"] == 5
    upload_forecast(c, pmo, sid, forecast_xlsx(lines=LINES[:1]))  # a smaller file replaces, not adds
    s = sow(c, pmo, sid)
    assert (len(s["forecast_lines"]), s["forecast"]["revenue"]) == (1, 10800)
    assert {m["amount"] for m in s["milestones"]} == {3240}


def test_signed_sow_is_refused_and_unchanged(c, card):
    pmo = login(c, "pmolead")
    signed = next(x for x in c.get("/api/sows?status=Signed", headers=pmo).json())
    before = sow(c, pmo, signed["id"])
    r = upload_forecast(c, pmo, signed["id"], forecast_xlsx())
    assert r.status_code == 409 and "new version" in r.json()["detail"]
    after = sow(c, pmo, signed["id"])
    assert after["forecast_lines"] == before["forecast_lines"] and after["milestones"] == before["milestones"]


def test_sow_under_review_must_go_back_to_draft_first(c, card):
    pmo = login(c, "pmolead")
    sid = new_sow(c, pmo, "Review state SOW")
    assert c.post(f"/api/sows/{sid}/transition", json={"to": "In Review"}, headers=pmo).status_code == 200
    r = upload_forecast(c, pmo, sid, forecast_xlsx())
    assert r.status_code == 409 and "Draft" in r.json()["detail"]
    assert c.post(f"/api/sows/{sid}/transition", json={"to": "Draft"}, headers=pmo).status_code == 200
    assert upload_forecast(c, pmo, sid, forecast_xlsx()).status_code == 200


def test_forecast_upload_is_pmo_only_and_audited(c, imported):
    sid, _ = imported
    assert upload_forecast(c, login(c, "finance"), sid, forecast_xlsx()).status_code == 403
    assert upload_forecast(c, login(c, "sales"), sid, forecast_xlsx()).status_code == 403
    rows = [d for e, d in audit_rows("Sow", "forecast_upload") if e == sid]
    assert rows and rows[0]["lines_created"] == 4 and rows[0]["total_value"] == 86400 and rows[0]["skipped"] == 1


def test_workbook_without_a_forecast_sheet_is_refused(c, card):
    pmo = login(c, "pmolead")
    sid = new_sow(c, pmo, "Bad file SOW")
    r = upload_forecast(c, pmo, sid, card_xlsx(CARD_ROWS))
    assert r.status_code == 422 and "Class" in r.json()["detail"]


# ------------------------------------------------------------------ the existing rate check is re-used
def test_a_rate_lowered_below_the_card_goes_pending(c, imported):
    sid, _ = imported
    pmo = login(c, "pmolead")
    line = next(f for f in sow(c, pmo, sid)["forecast_lines"] if f["grade"] == "X 1")
    r = c.put(f"/api/forecast/{line['id']}", json={"bill_rate_day": 800}, headers=pmo)
    assert r.status_code == 200 and (r.json()["rate_status"], r.json()["standard_rate_day"]) == ("Pending", 900)
    r = c.put(f"/api/forecast/{line['id']}", json={"bill_rate_day": 900}, headers=pmo)
    assert r.json()["rate_status"] == "Standard"


def test_sales_sees_class_and_fte_but_no_cost_on_imported_lines(c, imported):
    sid, _ = imported
    lines = sow(c, login(c, "sales"), sid)["forecast_lines"]
    assert lines and all("cost_rate_day" not in f and "grade" in f and "fte" in f for f in lines)


def test_the_samples_for_testers_give_the_expected_totals(c):
    """docs/samples: the synthetic forecast workbook priced from the sample rate card is 408 mandays and GBP 160,610."""
    fin, pmo = login(c, "finance"), login(c, "pmolead")
    assert upload_card(c, fin, SAMPLE_RATE_CARD.read_bytes(), name="Sample_Rate_Card.xlsx").status_code == 200
    sid = new_sow(c, pmo, "Tester sample SOW", "2027-02-01", "2027-05-31")
    rep = upload_forecast(c, pmo, sid, (SAMPLE_RATE_CARD.parent / "Sample_Forecast_Workbook.xlsx").read_bytes()).json()
    assert (rep["sheet"], rep["lines_created"], rep["total_mandays"], rep["total_value"]) == ("DEMO-FC-01", 4, 408, 160610)
    assert rep["milestones"]["percent_total"] == 100 and any("Demo go-live" in w["message"] for w in rep["warnings"])


# ------------------------------------------------------------------ review fixes
def test_lines_without_a_day_cost_show_no_margin_rather_than_100_percent(c, card):
    """Imported lines take cost 0 from a rate card without costs: the SOW and the reports show cost_not_set and no
    forecast margin until a cost is entered (no false 100% margin)."""
    pmo, cfo = login(c, "pmolead"), login(c, "cfo")
    sid = new_sow(c, pmo, "Uncosted forecast SOW")
    upload_forecast(c, pmo, sid, forecast_xlsx(lines=[LINES[0], LINES[2]]))  # cards with no cost
    f = sow(c, pmo, sid)["forecast"]
    assert (f["cost_not_set"], f["margin"], f["margin_pct"]) == (2, None, None)
    assert all(m["margin_pct"] is None for m in f["months"] if m["cost_not_set"])
    assert "cost_not_set" not in sow(c, login(c, "sales"), sid)["forecast"]
    assert c.post(f"/api/sows/{sid}/transition", json={"to": "In Review"}, headers=pmo).status_code == 200
    assert c.post(f"/api/sows/{sid}/transition", json={"to": "Approved"}, headers=pmo).status_code == 200
    try:
        p = c.get("/api/reports/pnl?year=2027", headers=cfo).json()
        proj = next(x for x in p["projects"] if x["project_id"] == sow(c, pmo, sid)["project_id"])
        assert proj["cost_not_set"] >= 2 and proj["margin_pct_forecast"] is None and proj["margin_forecast"] is None
        assert p["totals"]["cost_not_set"] >= 2 and p["totals"]["margin_pct_forecast"] is None
        jan = next(m for m in c.get("/api/reports/monthly?year=2027", headers=cfo).json()["rows"] if m["month"] == "2027-01")
        assert jan["cost_not_set"] >= 2
        fc = c.get("/api/finance/forecast", headers=cfo).json()
        assert fc["cost_not_set"] >= 2 and next(m for m in fc["months"] if m["month"] == "2027-01")["cost_not_set"] >= 2
    finally:  # back to Draft so the other tests' reports are unchanged
        assert c.post(f"/api/sows/{sid}/transition", json={"to": "Draft"}, headers=pmo).status_code == 200
    for fl in sow(c, pmo, sid)["forecast_lines"]:
        assert c.put(f"/api/forecast/{fl['id']}", json={"cost_rate_day": 100}, headers=pmo).status_code == 200
    f = sow(c, pmo, sid)["forecast"]
    assert f["cost_not_set"] == 0 and f["margin_pct"] == round((38800 - 15200) / 38800 * 100, 2)  # 152 days x 100


def test_a_forecast_different_from_the_sow_value_is_reported_not_changed(c, card):
    pmo = login(c, "pmolead")
    sid = new_sow(c, pmo, "Value check SOW")
    assert c.put(f"/api/sows/{sid}", json={"value": 10000}, headers=pmo).status_code == 200
    rep = upload_forecast(c, pmo, sid, forecast_xlsx(lines=LINES[:1])).json()
    assert any("GBP 10,800.00 differs from the SOW value GBP 10,000.00" in w["message"] for w in rep["warnings"])
    assert sow(c, pmo, sid)["value"] == 10000
    assert c.put(f"/api/sows/{sid}", json={"value": 10800}, headers=pmo).status_code == 200
    rep = upload_forecast(c, pmo, sid, forecast_xlsx(lines=LINES[:1])).json()
    assert not any("differs from the SOW value" in w["message"] for w in rep["warnings"])


def test_percent_text_and_fractions_are_read_and_values_above_100_percent_reported(c, card):
    pmo = login(c, "pmolead")
    sid = new_sow(c, pmo, "Percent text SOW")
    rep = upload_forecast(c, pmo, sid, forecast_xlsx(lines=LINES[:1], milestones=[
        ("Made-up text pct", "30%", datetime(2027, 1, 29)), ("Made-up fraction", 0.7, datetime(2027, 2, 26)),
        ("Made-up whole number", 30, datetime(2027, 3, 15))])).json()
    ms = {m["name"]: m["amount"] for m in sow(c, pmo, sid)["milestones"]}
    assert ms == {"Made-up text pct": 3240, "Made-up fraction": 7560}
    assert any("Made-up whole number" in s["reason"] and "above 100%" in s["reason"] for s in rep["milestones"]["skipped"])


def test_a_rate_valid_from_mid_month_is_not_used_for_that_month(c, card):
    fin, pmo = login(c, "finance"), login(c, "pmolead")
    assert upload_card(c, fin, card_xlsx([["X 7", "Mid Month Role", "UK", "GBP", 600, datetime(2027, 1, 15), datetime(2027, 12, 31)]])).status_code == 200
    sid = new_sow(c, pmo, "Mid-month rate SOW")
    rep = upload_forecast(c, pmo, sid, forecast_xlsx(lines=[("X 7", "Mid Month Role", "UK", 1, [0, 0, 0, 0])])).json()
    assert rep["lines_created"] == 0 and "valid in 2027-01" in rep["skipped"][0]["reason"]
    rep = upload_forecast(c, pmo, sid, forecast_xlsx(lines=[("X 7", "Mid Month Role", "UK", 1, [0, 0, 0, 0])],
                                                     months=["Feb'27", "Mar'27"], uk=[20, 21], india=[20, 22])).json()
    assert (rep["lines_created"], rep["total_value"]) == (1, 41 * 600)


def test_a_rate_in_another_currency_is_not_used(c, card):
    fin, pmo = login(c, "finance"), login(c, "pmolead")
    assert upload_card(c, fin, card_xlsx([["X 8", "Euro Role", "UK", "EUR", 700, *FY]])).status_code == 200
    sid = new_sow(c, pmo, "Currency SOW")
    rep = upload_forecast(c, pmo, sid, forecast_xlsx(lines=[("X 8", "Euro Role", "UK", 1, [0, 0, 0, 0])])).json()
    assert rep["lines_created"] == 0 and "in GBP" in rep["skipped"][0]["reason"]
    assert sow(c, pmo, sid)["forecast_lines"] == []
