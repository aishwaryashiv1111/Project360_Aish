"""Monthly C-suite pack: one PDF to read and one Excel workbook to work with, emailed to Management after month-end."""
import io
import logging
import smtplib
from datetime import date, datetime
from email.message import EmailMessage

from sqlalchemy.orm import Session

from ..config import settings
from ..models import IntegrationRun, ReportPack, User
from . import events
from . import finance_service as fs

log = logging.getLogger("p360.pack")


def _data(db: Session, month: str) -> dict:
    ctx = fs.Ctx(db)
    year = int(month[:4])
    return {"month": month, "pnl": fs.company_pnl(db, year, through=month, ctx=ctx), "forecast": fs.forecast(db, 12, ctx=ctx),
            "cash": fs.cash_people(db, ctx=ctx), "rm": fs.revenue_margin(db, year)}


def _label(m: str) -> str:
    return datetime.strptime(m, "%Y-%m").strftime("%b %Y")


def _pl_rows(p: dict, month: str) -> list[tuple]:
    """(label, month, ytd, kind) rows of the management P&L."""
    cur = next((r for r in p["months"] if r["month"] == month), None) or {}
    y = p["ytd"]
    rows = [("Revenue", cur.get("revenue", 0), y["revenue"], "head")]
    L = [(ln["key"], ln["label"], ln["section"]) for ln in p["lines"]]
    for key, label, sec in L:
        if sec == "direct":
            rows.append(("  " + label, cur.get(key, 0), y[key], "line"))
    rows += [("Gross margin", cur.get("gross_margin", 0), y["gross_margin"], "total"),
             ("Gross margin %", cur.get("gross_margin_pct", 0), y["gross_margin_pct"], "pct")]
    for key, label, sec in L:
        if sec == "overhead":
            rows.append(("  " + label, cur.get(key, 0), y[key], "line"))
    rows += [("Total overheads", cur.get("overheads", 0), y["overheads"], "sub"),
             ("EBITDA", cur.get("ebitda", 0), y["ebitda"], "total"), ("EBITDA %", cur.get("ebitda_pct", 0), y["ebitda_pct"], "pct")]
    for key, label, sec in L:
        if sec == "below":
            rows.append(("  " + label, cur.get(key, 0), y[key], "line"))
    rows += [("Net profit", cur.get("net_profit", 0), y["net_profit"], "total")]
    return rows


# ------------------------------------------------------------------ Excel
def build_xlsx(d: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    head = PatternFill("solid", fgColor="1F3A5F")
    hfont = Font(bold=True, color="FFFFFF")
    bold = Font(bold=True)
    money = '#,##0;(#,##0);"-"'
    cur = d["pnl"]["currency"]

    def sheet(ws, title, headers, rows, widths=None, money_from=1, bold_rows=()):
        ws.title = title
        ws.append(headers)
        for c in ws[1]:
            c.fill, c.font, c.alignment = head, hfont, Alignment(horizontal="center", wrap_text=True)
        for r in rows:
            ws.append(list(r))
        for row in ws.iter_rows(min_row=2):
            for c in row[money_from:]:
                if isinstance(c.value, (int, float)):
                    c.number_format = money
            if row[0].value in bold_rows:
                for c in row:
                    c.font = bold
        for i, w in enumerate(widths or [], start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = "B2"

    p = d["pnl"]
    ms = [r["month"] for r in p["months"]]
    by = {r["month"]: r for r in p["months"]}
    keys = [("Revenue", "revenue")] + [(ln["label"], ln["key"]) for ln in p["lines"] if ln["section"] == "direct"] + [("Gross margin", "gross_margin"), ("Gross margin %", "gross_margin_pct")] \
        + [(ln["label"], ln["key"]) for ln in p["lines"] if ln["section"] == "overhead"] + [("Total overheads", "overheads"), ("EBITDA", "ebitda"), ("EBITDA %", "ebitda_pct")] \
        + [(ln["label"], ln["key"]) for ln in p["lines"] if ln["section"] == "below"] + [("Net profit", "net_profit")]
    rows = [[label] + [r2x(by[m].get(k)) for m in ms] + [r2x(p["ytd"].get(k))] for label, k in keys]
    rows.append(["Status"] + [by[m]["status"] for m in ms] + [""])
    sheet(wb.active, "P&L", [f"Management P&L ({cur})"] + [_label(m) for m in ms] + ["YTD"], rows, [34] + [12] * (len(ms) + 1),
          bold_rows=("Revenue", "Gross margin", "EBITDA", "Net profit"))
    ws = wb.active
    for row in ws.iter_rows(min_row=2):
        if row[0].value and row[0].value.endswith("%"):
            for c in row[1:]:
                c.number_format = '0.0"%"'
    sheet(wb.create_sheet(), "By entity", ["Entity", "Revenue", "Direct costs", "Gross margin", "GM %", "Overheads", "EBITDA", "EBITDA %", "Net profit"],
          [[e["entity"], e["revenue"], e["direct_costs"], e["gross_margin"], round(e["gross_margin_pct"], 1), e["overheads"], e["ebitda"],
            round(e["ebitda_pct"], 1), e["net_profit"]] for e in p["by_entity"]], [12] + [14] * 8)
    rm = d["rm"]
    sheet(wb.create_sheet(), "Revenue & margin", ["Project", "Account", "Service line", "Entity", "Revenue", "Unbilled", "Cost", "Margin", "Margin %"],
          [[x["project_code"], x["account"], x["service_line"], x["entity"], x["revenue"], x["unbilled"], x["cost"], x["margin_incl_unbilled"],
            x["margin_pct_incl_unbilled"]] for x in rm["projects"]], [14, 24, 26, 8, 13, 13, 13, 13, 10], money_from=4)
    sheet(wb.create_sheet(), "By account", ["Account", "Revenue", "Unbilled", "Cost", "Margin", "Margin % (invoiced)"],
          [[a["account"], a["revenue"], a["unbilled"], a["cost"], a["margin_incl_unbilled"], a["margin_pct"]] for a in rm["by_account"]], [26] + [14] * 5)
    sheet(wb.create_sheet(), "By service line", ["Service line", "Revenue", "Unbilled", "Cost", "Margin", "Margin % (invoiced)"],
          [[a["service_line"], a["revenue"], a["unbilled"], a["cost"], a["margin_incl_unbilled"], a["margin_pct"]] for a in rm["by_service_line"]], [30] + [14] * 5)
    f = d["forecast"]
    sheet(wb.create_sheet(), "Forecast", ["Month", "Contracted", "Likely (SOW in approval)", "Weighted pipeline", "Revenue", "Delivery cost", "Bench",
                                          "Overheads", "EBITDA", "EBITDA %", "Budget revenue", "vs budget"],
          [[_label(r["month"]), r["revenue_contracted"], r["revenue_likely"], r["revenue_pipeline"], r["revenue"], r["delivery_cost"], r["bench"],
            r["overheads"], r["ebitda"], r["ebitda_pct"], r["budget_revenue"], r["revenue_vs_budget"]] for r in f["months"]], [10] + [14] * 11)
    c = d["cash"]
    sheet(wb.create_sheet(), "Cash", ["Month", "Billed", "Collected"], [[_label(r["month"]), r["billed"], r["collected"]] for r in c["cash"]], [10, 14, 14])
    sheet(wb.create_sheet(), "Receivables", ["Ageing bucket", "Amount"], [[a["bucket"], a["amount"]] for a in c["receivables"]["aging"]], [16, 14])
    sheet(wb.create_sheet(), "Headcount", ["Entity", "Delivery", "Support", "Contractors", "Total"],
          [[h["entity"], h["delivery"], h["support"], h["contractors"], h["total"]] for h in c["headcount"]], [10, 10, 10, 12, 10], money_from=99)
    sheet(wb.create_sheet(), "Data checks", ["Severity", "Check", "Detail"], [[x["severity"], x["title"], x["detail"]] for x in p["checks"]], [10, 60, 90], money_from=99)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def r2x(v):
    return round(v, 2) if isinstance(v, (int, float)) else v


# ------------------------------------------------------------------ PDF
def build_pdf(d: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    st = getSampleStyleSheet()
    navy = colors.HexColor("#1F3A5F")
    cur = d["pnl"]["currency"]
    sym = {"GBP": "£", "USD": "$", "EUR": "€"}.get(cur, cur + " ")

    def money(v):
        return "-" if not v else (f"({sym}{abs(v):,.0f})" if v < 0 else f"{sym}{v:,.0f}")

    def pct(v):
        return f"{v:.1f}%"

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=14 * mm, rightMargin=14 * mm, topMargin=12 * mm, bottomMargin=12 * mm,
                            title=f"Sandhata C-suite pack {_label(d['month'])}")
    story = []

    def table(rows, widths, bold_rows=(), pct_rows=(), header=True):
        t = Table(rows, colWidths=widths, hAlign="LEFT")
        s = [("FONT", (0, 0), (-1, -1), "Helvetica", 9), ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
             ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#DDE3EA")), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
        if header:
            s += [("BACKGROUND", (0, 0), (-1, 0), navy), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 9)]
        for i in bold_rows:
            s += [("FONT", (0, i), (-1, i), "Helvetica-Bold", 9), ("BACKGROUND", (0, i), (-1, i), colors.HexColor("#EEF2F7"))]
        for i in pct_rows:
            s += [("TEXTCOLOR", (0, i), (-1, i), colors.HexColor("#555555"))]
        t.setStyle(TableStyle(s))
        return t

    m = d["month"]
    p, f, c = d["pnl"], d["forecast"], d["cash"]
    cm = next((r for r in p["months"] if r["month"] == m), {})
    story += [Paragraph(f"Sandhata Technologies · C-suite pack · {_label(m)}", st["Title"]),
              Paragraph(f"Generated by Project 360 on {date.today():%d %b %Y}. Amounts in {cur} at the configured FX rates. "
                        f"Month status: <b>{cm.get('status', '-')}</b>.", st["Normal"]), Spacer(1, 6)]
    k = [["Revenue (month)", "EBITDA (month)", "Revenue YTD", "EBITDA YTD", "Run-rate (annual)", "Receivables", "DSO", "Utilisation"],
         [money(cm.get("revenue", 0)), f"{money(cm.get('ebitda', 0))} ({pct(cm.get('ebitda_pct', 0))})", money(p["ytd"]["revenue"]),
          f"{money(p['ytd']['ebitda'])} ({pct(p['ytd']['ebitda_pct'])})", money(f["run_rate"]["revenue_annualised"]),
          money(c["receivables"]["total"]), f"{c['receivables']['dso_days']:.0f} days", pct(c["utilisation"]["last_month"])]]
    story += [table(k, [33 * mm] * 8), Spacer(1, 8)]
    if p.get("outlook"):
        o = p["outlook"]
        story += [Paragraph(f"<b>Full-year outlook {p['year']}:</b> revenue {money(o['revenue'])} (budget {money(o['budget_revenue'])}), "
                            f"EBITDA {money(o['ebitda'])}.", st["Normal"]), Spacer(1, 6)]
    rows = [["Management P&L", _label(m), "Year to date"]]
    bold, pr = [], []
    for i, (label, a, b, kind) in enumerate(_pl_rows(p, m), start=1):
        rows.append([label, pct(a) if kind == "pct" else money(a), pct(b) if kind == "pct" else money(b)])
        if kind in ("head", "total"):
            bold.append(i)
        if kind == "pct":
            pr.append(i)
    story += [table(rows, [90 * mm, 40 * mm, 40 * mm], bold, pr), PageBreak()]

    story += [Paragraph("By entity (year to date)", st["Heading2"])]
    rows = [["Entity", "Revenue", "Gross margin", "GM %", "Overheads", "EBITDA", "EBITDA %"]] + [
        [e["entity"], money(e["revenue"]), money(e["gross_margin"]), pct(e["gross_margin_pct"]), money(e["overheads"]), money(e["ebitda"]), pct(e["ebitda_pct"])]
        for e in p["by_entity"]]
    story += [table(rows, [25 * mm] + [32 * mm] * 6), Spacer(1, 8)]
    rm = d["rm"]
    story += [Paragraph(f"Revenue and margin by account (year to date) · top client {rm['concentration']['top1_pct']:.0f}% of revenue, "
                        f"top five {rm['concentration']['top5_pct']:.0f}%", st["Heading2"])]
    rows = [["Account", "Revenue", "Unbilled", "Delivery cost", "Margin", "Margin %"]] + [
        [a["account"], money(a["revenue"]), money(a["unbilled"]), money(a["cost"]), money(a["margin_incl_unbilled"]),
         pct(a["margin_incl_unbilled"] / (a["revenue"] + a["unbilled"]) * 100 if a["revenue"] + a["unbilled"] else 0)]
        for a in sorted(rm["by_account"], key=lambda a: -(a["revenue"] + a["unbilled"]))[:12]]
    story += [table(rows, [70 * mm] + [32 * mm] * 5), Spacer(1, 8)]
    rows = [["Service line", "Revenue", "Unbilled", "Delivery cost", "Margin"]] + [
        [a["service_line"], money(a["revenue"]), money(a["unbilled"]), money(a["cost"]), money(a["margin_incl_unbilled"])] for a in rm["by_service_line"]]
    story += [table(rows, [70 * mm] + [32 * mm] * 4), PageBreak()]

    story += [Paragraph("Forecast: next 12 months", st["Heading2"]),
              Paragraph(f"Contracted = signed SOWs; likely = SOWs in approval or with the client; pipeline = open deals × probability spread over "
                        f"{f['assumptions']['pipeline_spread_months']} months. Overheads and bench at the average of "
                        f"{', '.join(_label(x) for x in f['assumptions']['based_on_months']) or 'no closed months yet'}.", st["Normal"]), Spacer(1, 4)]
    rows = [["Month", "Contracted", "Likely", "Pipeline", "Revenue", "Delivery cost", "Bench", "Overheads", "EBITDA", "EBITDA %", "Budget rev."]] + [
        [_label(r["month"]), money(r["revenue_contracted"]), money(r["revenue_likely"]), money(r["revenue_pipeline"]), money(r["revenue"]),
         money(r["delivery_cost"]), money(r["bench"]), money(r["overheads"]), money(r["ebitda"]), pct(r["ebitda_pct"]), money(r["budget_revenue"])]
        for r in f["months"]]
    t = f["totals"]
    rows.append(["Total", money(t["revenue_contracted"]), money(t["revenue_likely"]), money(t["revenue_pipeline"]), money(t["revenue"]),
                 money(t["delivery_cost"]), money(t["bench"]), money(t["overheads"]), money(t["ebitda"]),
                 pct(t["ebitda"] / t["revenue"] * 100 if t["revenue"] else 0), money(t["budget_revenue"])])
    story += [table(rows, [20 * mm] + [24 * mm] * 10, bold_rows=(len(rows) - 1,)), PageBreak()]

    story += [Paragraph("Cash and people", st["Heading2"])]
    r = c["receivables"]
    rows = [["Receivables", "Overdue", "DSO", "POs awaiting client", "Completed milestones not invoiced"],
            [money(r["total"]), money(r["overdue"]), f"{r['dso_days']:.0f} days", f"{r['pending_pos']} ({money(r['pending_po_value'])})", str(r["unbilled_milestones"])]]
    story += [table(rows, [50 * mm] * 5), Spacer(1, 6)]
    rows = [["Ageing"] + [a["bucket"] for a in r["aging"]], [""] + [money(a["amount"]) for a in r["aging"]]]
    story += [table(rows, [30 * mm] + [36 * mm] * len(r["aging"])), Spacer(1, 6)]
    rows = [["Month"] + [_label(x["month"]) for x in c["cash"][-6:]], ["Billed"] + [money(x["billed"]) for x in c["cash"][-6:]],
            ["Collected"] + [money(x["collected"]) for x in c["cash"][-6:]]]
    story += [table(rows, [30 * mm] + [36 * mm] * 6), Spacer(1, 6)]
    s = c["staff_cost_last_month"]
    ht = c["headcount_total"]
    rows = [["Headcount: delivery", "Support", "Contractors", "Utilisation (last month)", "Bench cost (last month)", "Revenue per delivery head (annualised)"],
            [str(ht["delivery"]), str(ht["support"]), str(ht["contractors"]), pct(c["utilisation"]["last_month"]),
             f"{money(s['bench'])} ({pct(s['bench_pct'])})", money(c["revenue_per_delivery_head"])]]
    story += [table(rows, [42 * mm] * 6), Spacer(1, 8)]
    if p["checks"]:
        story += [Paragraph("Data checks", st["Heading3"])] + [Paragraph(f"<b>{x['severity'].upper()}</b> · {x['title']}. {x['detail']}", st["Normal"]) for x in p["checks"]]
    doc.build(story)
    return buf.getvalue()


# ------------------------------------------------------------------ generate and send
def recipients(db: Session) -> list[str]:
    users = [u.email for u in db.query(User).filter(User.role == "management", User.active.is_(True))]
    return sorted(set(users + settings.pack_recipients))


def generate(db: Session, month: str, send: bool = True, trigger: str = "schedule") -> ReportPack:
    if trigger == "schedule" or send:
        try:
            fs.sync_ledger(db, [fs.add_months(month, -1), month])  # pick up last postings first
        except Exception as e:
            log.warning("ledger sync before pack failed: %s", e)
    d = _data(db, month)
    pack = ReportPack(month=month, trigger=trigger, recipients=[], status="Generated", pdf=build_pdf(d), xlsx=build_xlsx(d))
    to = recipients(db)
    if send:
        if not settings.smtp_host:
            pack.detail = "Not emailed: SMTP is not configured. Download it here."
        elif not to:
            pack.detail = "Not emailed: no Management users and PACK_RECIPIENTS is empty."
        else:
            try:
                msg = EmailMessage()
                msg["Subject"] = f"Sandhata C-suite pack · {_label(month)}"
                msg["From"], msg["To"] = settings.smtp_from, ", ".join(to)
                cm = next((r for r in d["pnl"]["months"] if r["month"] == month), {})
                cur = d["pnl"]["currency"]
                msg.set_content(
                    f"The management pack for {_label(month)} is attached (PDF to read, Excel to work with).\n\n"
                    f"Revenue {cur} {cm.get('revenue', 0):,.0f} · EBITDA {cur} {cm.get('ebitda', 0):,.0f} ({cm.get('ebitda_pct', 0):.1f}%)\n"
                    f"Year to date: revenue {cur} {d['pnl']['ytd']['revenue']:,.0f} · EBITDA {cur} {d['pnl']['ytd']['ebitda']:,.0f}\n"
                    f"Receivables {cur} {d['cash']['receivables']['total']:,.0f} · DSO {d['cash']['receivables']['dso_days']:.0f} days\n\n"
                    f"Live view: {settings.app_url}/reports\n\nGenerated automatically by Project 360.")
                name = f"Sandhata_C-suite_pack_{month}"
                msg.add_attachment(pack.pdf, maintype="application", subtype="pdf", filename=f"{name}.pdf")
                msg.add_attachment(pack.xlsx, maintype="application", subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet", filename=f"{name}.xlsx")
                with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=30) as s:
                    s.starttls()
                    if settings.smtp_user:
                        s.login(settings.smtp_user, settings.smtp_password)
                    s.send_message(msg)
                pack.status, pack.recipients, pack.detail = "Sent", to, f"Emailed to {len(to)} recipients."
            except Exception as e:
                pack.status, pack.detail = "Failed", f"Email failed: {str(e)[:300]}"
                log.warning("pack email failed: %s", e)
    db.add(pack)
    db.add(IntegrationRun(integration="csuite_pack", mode="email" if settings.smtp_host else "in-app", status="success" if pack.status != "Failed" else "error",
                          detail={"month": month, "status": pack.status}))
    db.flush()
    events.emit(db, "report.pack_generated", {"month": month, "status": pack.status, "pack_id": pack.id})
    return pack


def due(db: Session, today: date | None = None) -> dict:
    """Scheduler hook: on or after working day N, send last month's pack once."""
    today = today or date.today()
    month = fs.add_months(today.strftime("%Y-%m"), -1)
    if today < fs.nth_working_day(today.strftime("%Y-%m"), settings.pack_working_day):
        return {"skipped": "before pack day"}
    done = db.query(ReportPack).filter(ReportPack.month == month, ReportPack.trigger == "schedule", ReportPack.status != "Failed").first()
    if done:
        return {"skipped": f"pack for {month} already {done.status.lower()}"}
    p = generate(db, month, send=True, trigger="schedule")
    return {"month": month, "status": p.status}
