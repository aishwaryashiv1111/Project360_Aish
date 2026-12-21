"""Demo data for Project 360. Runs through the real services so handoffs, events and checks behave as in production.
Names of people are fictional. Demo users sign in with the DEMO_PASSWORD environment variable."""
from datetime import date

from sqlalchemy.orm import Session

from .models import (
    Account,
    Contact,
    Deal,
    Employee,
    Entity,
    FxRate,
    Holiday,
    JobCodeMap,
    Leave,
    Milestone,
    PmoIntake,
    Project,
    PurchaseOrder,
    RateCard,
    RosterEntry,
    Sow,
    SowTemplate,
    Timesheet,
    User,
)
from .security import hash_password


def demo_password() -> str:
    """Password for the demo users, from DEMO_PASSWORD. SEED_DEMO is refused in production, so demo users never exist there."""
    import os

    value = os.getenv("DEMO_PASSWORD", "")
    if len(value) < 8:
        raise RuntimeError("SEED_DEMO=true needs DEMO_PASSWORD (8 characters or more) in the environment or .env")
    return value


def _demo_user(db: Session, role: str, title: str | None = None):
    """First demo user with this role (and title): seed steps act as a person, looked up by role, not by address."""
    q = db.query(User).filter(User.role == role)
    return (q.filter(User.title == title) if title else q).order_by(User.id).first()

STANDARD_SECTIONS = [
    {"title": "Parties", "body": "This Statement of Work ({{sow_number}}) is entered into between {{entity_name}} (\"Supplier\") and {{client_name}} (\"Client\") on {{today}}."},
    {"title": "Background and Objectives", "body": "{{client_name}} has engaged the Supplier to deliver {{sow_title}} under project {{project_code}}."},
    {"title": "Scope of Services", "body": "In scope:\n- \n- \nOut of scope:\n- "},
    {"title": "Deliverables", "body": "1. \n2. "},
    {"title": "Term", "body": "The services commence on {{start_date}} and end on {{end_date}} unless extended by a further SOW."},
    {"title": "Commercials", "body": "Billing model: {{billing_model}}. Total value: {{currency}} {{deal_value}}. Invoices are raised as per the milestones or monthly in arrears against approved timesheets. A valid Purchase Order is required before invoicing."},
    {"title": "Resourcing", "body": "Roles, day rates and estimated mandays are listed in the rate card annex."},
    {"title": "Assumptions and Dependencies", "body": "- Client provides access to environments within 5 working days.\n- "},
    {"title": "Governance", "body": "Supplier Account Head: {{account_head}}. Client sponsor: {{client_requester}}."},
    {"title": "Acceptance", "body": "Signed for and on behalf of {{entity_name}} and {{client_name}}."},
]

VF_SECTIONS = [
    {"title": "1. SOW Details", "body": "SOW reference: {{sow_number}} {{parent_sow_number}}\nClient requester: {{client_requester}}\nSupplier: {{entity_name}}"},
    {"title": "2. Services Description", "body": "{{sow_title}}. Services delivered as Time & Material against the agreed role rates."},
    {"title": "3. Service Period", "body": "{{start_date}} to {{end_date}}"},
    {"title": "4. Charges", "body": "Estimated value {{currency}} {{deal_value}}. Charges = actual mandays x role day rate, submitted monthly as a milestone in SAP Fieldglass for GRN approval and invoiced in SAP Ariba against the PO."},
    {"title": "5. Key Personnel", "body": "Listed in the attached rate card."},
    {"title": "6. Client Terms", "body": "This SOW is governed by the Master Services Agreement between the parties."},
]


def seed(db: Session):
    if db.query(User).first():
        return
    pw = hash_password(demo_password())
    users = {k: User(email=f"{k}@sandhata.com", name=n, role=r, title=t, password_hash=pw) for k, n, r, t in [
        ("admin", "System Admin", "admin", "Administrator"),
        ("cfo", "Chief Financial Officer", "management", "CFO"),
        ("accounthead", "Ravi Shankar", "sales", "Account Head"),
        ("sales", "Emma Collins", "sales", "Sales Director"),
        ("sowlead", "Priya Nair", "pmo", "SOW Lead"),
        ("pmolead", "Anil Kumar", "pmo", "PMO Lead"),
        ("pmohead", "Meera Iyer", "pmo", "PMO Head"),
        ("finance", "James Walker", "finance", "Finance Manager"),
    ]}
    db.add_all(users.values())
    db.add_all([
        Entity(code="UK", name="Sandhata Technologies (UK)", currency="GBP", tax_name="VAT", tax_rate=20, invoice_prefix="SUK",
               accounting_system="xero", accounting_tax_code="OUTPUT2", accounting_account_code="200"),
        Entity(code="US", name="Sandhata Technologies (USA)", currency="USD", tax_name="Sales Tax", tax_rate=0, invoice_prefix="SUS",
               accounting_system="xero", accounting_account_code="200"),
        Entity(code="IN", name="Sandhata Technologies (India)", currency="INR", tax_name="GST", tax_rate=18, invoice_prefix="SIN",
               accounting_system="zoho_books"),
        Entity(code="AE", name="Sandhata Technologies (UAE)", currency="AED", tax_name="VAT", tax_rate=5, invoice_prefix="SAE",
               accounting_system="zoho_books"),
    ])
    db.add_all([FxRate(currency=c, rate_to_reporting=r) for c, r in
                [("GBP", 1), ("USD", 0.79), ("EUR", 0.85), ("INR", 0.0094), ("AED", 0.215)]])
    db.add_all([RateCard(role=r, location=ln, currency="GBP", bill_rate_day=b, cost_rate_day=c) for r, ln, b, c in [
        ("Solution Architect", "Onshore", 950, 620), ("Delivery Manager", "Offshore", 450, 190),
        ("Tech Lead", "Offshore", 400, 150), ("Senior Integration Engineer", "Offshore", 330, 115),
        ("Integration Engineer", "Offshore", 260, 85), ("QA Automation Engineer", "Offshore", 230, 78),
        ("DevOps Engineer", "Offshore", 300, 105)]])
    db.add_all([Holiday(location=ln, day=d, name=n) for ln, d, n in [
        ("India", date(2026, 10, 2), "Gandhi Jayanti"), ("India", date(2026, 10, 20), "Dussehra"),
        ("India", date(2026, 11, 9), "Diwali"), ("India", date(2026, 12, 25), "Christmas"),
        ("UK", date(2026, 12, 25), "Christmas Day"), ("UK", date(2026, 12, 28), "Boxing Day (substitute)")]])
    db.flush()
    admin, head, sales = users["admin"], users["accounthead"], users["sales"]

    vf = Account(name="Vodafone UK", industry="Telecoms", country="United Kingdom", website="https://www.vodafone.co.uk",
                 account_head_id=head.id, entity_code="UK", procurement_system="SAP Fieldglass (SOW, GRN) + SAP Ariba (PO, invoice)")
    nb = Account(name="Northbridge Bank", industry="Banking", country="United Kingdom", account_head_id=sales.id, entity_code="UK",
                 procurement_system="Coupa")
    he = Account(name="Helios Energy", industry="Energy", country="United Arab Emirates", account_head_id=sales.id, entity_code="AE")
    ai = Account(name="Arcadia Insurance", industry="Insurance", country="United States", account_head_id=head.id, entity_code="US")
    db.add_all([vf, nb, he, ai])
    db.flush()
    db.add_all([Contact(account_id=vf.id, name="Client Account Manager", email="am@client.example", title="Account Manager"),
                Contact(account_id=vf.id, name="Procurement Desk", email="procurement@client.example", title="Procurement"),
                Contact(account_id=nb.id, name="Head of Integration", email="integration@northbridge.example", title="Head of Integration")])

    db.add_all([
        SowTemplate(name="Sandhata Standard SOW", billing_model="Time & Material", sections=STANDARD_SECTIONS,
                    description="Default Sandhata template for T&M engagements"),
        SowTemplate(name="Sandhata Fixed Price / Milestone SOW", billing_model="Milestone",
                    sections=STANDARD_SECTIONS[:5] + [{"title": "Milestones and Payment", "body": "Payments are due on acceptance of each milestone listed in the annex. Total fixed price {{currency}} {{deal_value}}."}] + STANDARD_SECTIONS[7:],
                    description="Fixed price with milestone-based invoicing"),
        SowTemplate(name="Vodafone client template", account_id=vf.id, billing_model="Time & Material", sections=VF_SECTIONS,
                    description="Client-mandated structure for Vodafone SOWs and extensions (uploaded to SAP Fieldglass)"),
    ])
    emps = [Employee(emp_code=c, name=n, designation=d, location=ln, cost_rate_day=cr, cost_currency="GBP", email=f"{c.lower()}@sandhata.com")
            for c, n, d, ln, cr in [
                ("SAN1001", "Karthik Reddy", "Tech Lead", "India", 150), ("SAN1002", "Divya Menon", "Senior Integration Engineer", "India", 115),
                ("SAN1003", "Rahul Verma", "Integration Engineer", "India", 85), ("SAN1004", "Sneha Patil", "QA Automation Engineer", "India", 78),
                ("SAN1005", "Arjun Das", "DevOps Engineer", "India", 105), ("SAN2001", "Oliver Brown", "Solution Architect", "UK", 620),
                ("SAN1006", "Lakshmi Rao", "Senior Integration Engineer", "India", 115), ("SAN1007", "Vikram Singh", "Integration Engineer", "India", 85)]]
    db.add_all(emps)
    db.flush()
    E = {e.emp_code: e for e in emps}

    from .integrations import zoho
    from .services import crm_service, invoice_service, recon_service, sow_service

    def deal(acc, name, stage, amount, cur="GBP", owner=head, req=None, dtype="New", close=date(2026, 9, 15)):
        d = Deal(name=name, account_id=acc.id, amount=amount, currency=cur, owner_id=owner.id, account_head_id=acc.account_head_id,
                 client_requester=req, deal_type=dtype, expected_close=close, stage="Qualification", probability=10)
        db.add(d)
        db.flush()
        if stage != "Qualification":
            crm_service.change_stage(db, d, stage, owner)
        return d

    # --- open pipeline
    deal(ai, "Gen AI assurance framework", "Proposal", 240000, "USD", head, close=date(2027, 1, 31))
    deal(ai, "Claims platform test automation", "Needs Analysis", 180000, "USD", head, close=date(2027, 3, 15))
    deal(nb, "IAM cloud migration wave 2", "Negotiation", 420000, "GBP", sales, close=date(2026, 12, 20))
    deal(he, "Billing hyperautomation (RPA + OCR)", "Qualification", 900000, "AED", sales, close=date(2027, 2, 28))
    deal(vf, "DevSecOps release pipeline uplift", "Closed-Lost", 150000, "GBP", head, close=date(2026, 8, 1))

    # --- Vodafone: full lifecycle, T&M
    d_vf = deal(vf, "API Integration Programme - Phase 2", "Closed-Won", 266000, "GBP", head, req="Client Account Manager",
                close=date(2026, 8, 28))
    intake = db.query(PmoIntake).filter(PmoIntake.deal_id == d_vf.id).one()
    intake.status, intake.pm_id = "Accepted", users["sowlead"].id
    p_vf = db.get(Project, intake.project_id)
    p_vf.pm_id = users["sowlead"].id
    tpl_vf = db.query(SowTemplate).filter(SowTemplate.account_id == vf.id).one()
    s_vf = sow_service.create_sow(db, p_vf, tpl_vf, "API Integration Programme - Phase 2", 266000, date(2026, 9, 1),
                                  date(2027, 3, 31), None, None, admin)
    team = [("Tech Lead", "SAN1001", 400, 150, "Integration Core"), ("Senior Integration Engineer", "SAN1002", 330, 115, "Integration Core"),
            ("Integration Engineer", "SAN1003", 260, 85, "Integration Core"), ("QA Automation Engineer", "SAN1004", 230, 78, "Test Automation"),
            ("DevOps Engineer", "SAN1005", 300, 105, "Platform"), ("Solution Architect", "SAN2001", 950, 620, "Architecture")]
    months = ["2026-09", "2026-10", "2026-11", "2026-12", "2027-01", "2027-02", "2027-03"]
    for role, code, bill, cost, t in team:
        days = {m: (8 if role == "Solution Architect" else 20) for m in months}
        db.add(sow_service.ForecastLine(sow_id=s_vf.id, role=role, employee_id=E[code].id, team=t, location="Onshore" if code.startswith("SAN2") else "Offshore",
                                        bill_rate_day=bill, cost_rate_day=cost, mandays=days))
        db.add(RosterEntry(account_id=vf.id, employee_id=E[code].id, sow_id=s_vf.id, team=t, onboard_date=date(2026, 9, 1)))
    db.add_all([JobCodeMap(job_code="VF-API-P2-DEV", sow_id=s_vf.id, team="Integration Core"),
                JobCodeMap(job_code="VF-API-P2-QA", sow_id=s_vf.id, team="Test Automation")])
    for to, c in [("In Review", None), ("Approved", "Commercials checked"), ("Sent to Client", "Uploaded by client to Fieldglass"), ("Signed", None)]:
        sow_service.transition(db, s_vf, to, admin, c, "FG-SOW-884213" if to == "Signed" else None)
    po_vf = db.query(PurchaseOrder).filter(PurchaseOrder.sow_id == s_vf.id).one()
    po_vf.status, po_vf.po_number, po_vf.received_on, po_vf.requested_on = "Received", "ARIBA-PO-4500981234", date(2026, 9, 12), date(2026, 9, 2)
    po_vf.next_follow_up = None
    p_vf.status = "Active"
    db.add(Leave(employee_id=E["SAN1002"].id, day=date(2026, 11, 13), days=1))
    db.add(Leave(employee_id=E["SAN1003"].id, day=date(2026, 10, 16), days=1))
    db.flush()

    # --- Northbridge: fixed price / milestones, PO still being chased
    d_nb = deal(nb, "Integration platform modernisation", "Closed-Won", 300000, "GBP", sales, req="Head of Integration",
                close=date(2026, 10, 10))
    i_nb = db.query(PmoIntake).filter(PmoIntake.deal_id == d_nb.id).one()
    i_nb.status, i_nb.pm_id = "Accepted", users["pmolead"].id
    p_nb = db.get(Project, i_nb.project_id)
    p_nb.pm_id = users["pmolead"].id
    tpl_fp = db.query(SowTemplate).filter(SowTemplate.billing_model == "Milestone").one()
    s_nb = sow_service.create_sow(db, p_nb, tpl_fp, "Integration platform modernisation", 300000, date(2026, 10, 15), date(2027, 4, 30), None, None, admin)
    for n, a, dd in [("Discovery and target architecture", 60000, date(2026, 11, 30)), ("API gateway build", 120000, date(2027, 2, 15)),
                     ("Migration and hypercare", 120000, date(2027, 4, 30))]:
        db.add(Milestone(sow_id=s_nb.id, name=n, amount=a, due_date=dd))
    for role, code, bill, cost in [("Senior Integration Engineer", "SAN1006", 330, 115), ("Integration Engineer", "SAN1007", 260, 85)]:
        db.add(sow_service.ForecastLine(sow_id=s_nb.id, role=role, employee_id=E[code].id, team="Northbridge Core", bill_rate_day=bill,
                                        cost_rate_day=cost, mandays={m: 20 for m in ["2026-11", "2026-12", "2027-01", "2027-02", "2027-03", "2027-04"]}))
        db.add(RosterEntry(account_id=nb.id, employee_id=E[code].id, sow_id=s_nb.id, team="Northbridge Core", onboard_date=date(2026, 11, 2)))
    db.add(JobCodeMap(job_code="NB-IPM-001", sow_id=s_nb.id, team="Northbridge Core"))
    for to in ["In Review", "Approved", "Sent to Client", "Signed"]:
        sow_service.transition(db, s_nb, to, admin, "Signed by client sponsor" if to == "Signed" else None)
    po_nb = db.query(PurchaseOrder).filter(PurchaseOrder.sow_id == s_nb.id).one()
    po_nb.requested_on, po_nb.status, po_nb.next_follow_up = date(2026, 11, 3), "Awaiting Client Approval", date(2026, 12, 3)
    from .models import PoChase
    db.add_all([PoChase(po_id=po_nb.id, channel="Email", contact="Procurement", notes="Sent signed SOW and PO request", next_follow_up=date(2026, 11, 17), user_id=users["pmolead"].id),
                PoChase(po_id=po_nb.id, channel="Call", contact="Head of Integration", notes="PO in client approval queue; chase procurement", next_follow_up=date(2026, 12, 3), user_id=users["pmolead"].id)])
    ms1 = db.query(Milestone).filter(Milestone.sow_id == s_nb.id).order_by(Milestone.due_date).first()
    ms1.status, ms1.completed_on = "Completed", date(2026, 11, 28)

    # --- Helios: just closed, waiting in the PMO inbox
    deal(he, "Hyperautomation of vendor payments", "Closed-Won", 650000, "AED", sales, req="Finance Transformation Lead", close=date(2026, 12, 2))
    db.flush()

    # --- Vodafone extension SOW in draft
    s_ext = sow_service.create_sow(db, p_vf, tpl_vf, "API Integration Programme - Phase 2 extension (Apr-Jun 2027)", 91200,
                                   date(2027, 4, 1), date(2027, 6, 30), s_vf, None, admin)
    for fl in db.query(sow_service.ForecastLine).filter(sow_service.ForecastLine.sow_id == s_ext.id):
        fl.mandays = {m: 20 for m in ["2027-04", "2027-05", "2027-06"]} if fl.role != "Solution Architect" else {}

    # --- timesheets via the (mock) Zoho connector, then month-end reconciliations
    db.flush()
    demo_months, d = [], date(2026, 9, 1)
    while d <= date.today():  # Sep 2026 up to the current month (mock CTR stops at yesterday)
        demo_months.append(d.strftime("%Y-%m"))
        d = date(d.year + d.month // 12, d.month % 12 + 1, 1)
    for m in demo_months:
        zoho.ingest_ctr(db, zoho._mock_ctr(db, m), "zoho_people")
    # a line with a job code nobody has mapped yet, to show the exception
    db.add(Timesheet(employee_id=E["SAN1005"].id, staff_name="Arjun Das", emp_code="SAN1005", work_date=date(2026, 11, 27), hours=4,
                     job_code="VF-INFRA-SUPPORT", project_description="Vodafone infra support", approving_manager="Priya Nair",
                     source="zoho_people", external_id="seed-unmapped-1"))
    db.flush()
    finance = users["finance"]
    for m, paid in [("2026-09", True), ("2026-10", False)]:
        rec = recon_service.build(db, vf.id, m)
        for who in ("sowlead", "pmolead", "pmohead"):  # three levels, three people (story #3)
            recon_service.review(db, rec, users[who], "Reviewed")
        inv = invoice_service.invoice_month(db, s_vf, m, finance)
        invoice_service.transition(db, inv, "Milestone Submitted", finance, fieldglass_ref=f"FG-MS-{m.replace('-', '')}")
        invoice_service.transition(db, inv, "GRN Approved", finance)
        invoice_service.transition(db, inv, "Submitted", finance, ariba_ref=f"ARIBA-INV-{m.replace('-', '')}")
        if paid:
            invoice_service.transition(db, inv, "Paid", finance, paid_date=date(2026, 11, 5))
    rec_nov = recon_service.build(db, vf.id, "2026-11")
    recon_service.review(db, rec_nov, users["sowlead"], "Checked against roster; one unmapped job code to resolve")
    recon_service.build(db, nb.id, "2026-11")
    db.commit()


def seed_sales_reference(db: Session, demo: bool = True):
    """Follow-up cadence rules, WhatsApp templates and (demo) call/WhatsApp history. Idempotent: safe on every start,
    and fills in an existing database created before these features existed."""
    import random
    from datetime import datetime, timedelta

    from .models import Activity, Communication, FollowUp, FollowUpRule, WhatsAppTemplate

    if not db.query(FollowUpRule).first():
        db.add_all([
            FollowUpRule(stage="Qualification", days_after=2, channel="Call", title="Discovery call: {deal}"),
            FollowUpRule(stage="Proposal", days_after=3, channel="Call", title="Chase proposal feedback: {deal}", repeat_every_days=7),
            FollowUpRule(stage="Negotiation", days_after=2, channel="Meeting", title="Commercial review: {deal}", repeat_every_days=5),
            FollowUpRule(stage="Closed-Won", days_after=1, channel="Call", title="Thank the client and introduce PMO: {deal}"),
        ])
    if not db.query(WhatsAppTemplate).first():
        db.add_all([
            WhatsAppTemplate(name="hello_world", language="en_US", body="Hello World", params=0),
            WhatsAppTemplate(name="proposal_follow_up", language="en", params=2,
                             body="Hi {{1}}, following up on our proposal for {{2}}. Would you have 15 minutes this week to discuss?"),
            WhatsAppTemplate(name="meeting_reminder", language="en", params=2,
                             body="Hi {{1}}, a quick reminder of our meeting on {{2}}. Looking forward to speaking with you."),
        ])
    db.flush()
    if not demo or db.query(Communication).first():
        db.commit()
        return

    rnd = random.Random(360)  # noqa: S311  # seeded demo data, reproducible
    users = {u.email.split("@")[0]: u for u in db.query(User)}
    phones = {"accounthead": "+919000010001", "sales": "+447700900101", "sowlead": "+919000010002", "pmolead": "+919000010003",
              "pmohead": "+919000010004", "finance": "+447700900102"}
    for k, ph in phones.items():
        if k in users and not users[k].phone:
            users[k].phone = ph
    accounts = {a.name: a for a in db.query(Account)}
    extra = [("Arcadia Insurance", "VP Quality Engineering", "+12025550143"), ("Helios Energy", "Finance Transformation Lead", "+971501234567"),
             ("Northbridge Bank", "Procurement Manager", "+447700900211")]
    for acc_name, title, ph in extra:
        a = accounts.get(acc_name)
        if a and not db.query(Contact).filter(Contact.account_id == a.id, Contact.title == title).first():
            db.add(Contact(account_id=a.id, name=title, title=title, phone=ph, email=None))
    fill = iter(["+447700900301", "+447700900302", "+447700900303", "+447700900304", "+447700900305"])
    for ct in db.query(Contact).filter(Contact.phone.is_(None)):
        ct.phone = next(fill, None)
    for ct in db.query(Contact):
        ct.whatsapp_opt_in = ct.whatsapp_opt_in or rnd.random() < 0.7
        ct.do_not_record = bool(ct.do_not_record)
    db.flush()

    now = datetime.utcnow()
    span = max(now.day - 1, 6)  # keep most demo history inside the current month so the leaderboard has data
    reps = [u for u in (users.get("accounthead"), users.get("sales")) if u]
    for rep in reps:
        deals = [d for d in db.query(Deal) if (d.account_head_id or d.owner_id) == rep.id]
        contacts = [c for c in db.query(Contact) if any(d.account_id == c.account_id for d in deals)] or db.query(Contact).all()
        n_calls = 26 if rep is reps[0] else 18
        for i in range(n_calls):
            ct = rnd.choice(contacts)
            deal = next((d for d in deals if d.account_id == ct.account_id), None)
            when = now - timedelta(days=rnd.randint(0, span), hours=rnd.randint(0, 8), minutes=rnd.randint(0, 59))
            status = rnd.choices(["completed", "no-answer", "busy"], weights=[7, 2, 1])[0]
            dur = rnd.randint(60, 900) if status == "completed" else 0
            c = Communication(channel="call", direction="outbound", user_id=rep.id, contact_id=ct.id, account_id=ct.account_id,
                              deal_id=deal.id if deal else None, from_number=rep.phone, to_number=ct.phone, status=status, duration_sec=dur,
                              recorded=status == "completed" and not ct.do_not_record,
                              recording_url="mock://recording" if status == "completed" else None, provider="mock",
                              external_id=f"mock-seed-{rep.id}-{i}", outcome=rnd.choice(["Interested", "Call back later", "Sent details", None]) if status == "completed" else None,
                              meta={"activity_logged": True}, created_at=when)
            db.add(c)
            if deal:
                db.add(Activity(deal_id=deal.id, kind="Call", user_id=rep.id, created_at=when,
                                note=f"Call to {ct.name} · {status}" + (f" · {dur // 60}m {dur % 60:02d}s" if dur else "")))
        for i in range(10 if rep is reps[0] else 14):
            ct = rnd.choice([c for c in contacts if c.whatsapp_opt_in] or contacts)
            deal = next((d for d in deals if d.account_id == ct.account_id), None)
            when = now - timedelta(days=rnd.randint(0, span), hours=rnd.randint(1, 8))
            db.add(Communication(channel="whatsapp", direction="outbound", user_id=rep.id, contact_id=ct.id, account_id=ct.account_id,
                                 deal_id=deal.id if deal else None, to_number=ct.phone, status=rnd.choice(["delivered", "read"]), provider="mock",
                                 body=rnd.choice(["Sharing the revised proposal deck now.", "Thanks for your time today. Notes attached.",
                                                  "Could we move our call to Thursday 11am?", "Hi, following up on the SOW draft."]),
                                 external_id=f"wamid.seed.{rep.id}.{i}", created_at=when))
            if rnd.random() < 0.6:
                db.add(Communication(channel="whatsapp", direction="inbound", contact_id=ct.id, account_id=ct.account_id,
                                     deal_id=deal.id if deal else None, from_number=ct.phone, status="received", provider="mock",
                                     body=rnd.choice(["Thanks, will review and revert.", "Thursday works.", "Received, sharing internally.",
                                                      "Can you send the rate card as well?"]),
                                     external_id=f"wamid.seed.in.{rep.id}.{i}", created_at=when + timedelta(minutes=rnd.randint(5, 240))))
        for _ in range(4 if rep is reps[0] else 6):
            deal = rnd.choice(deals) if deals else None
            if deal:
                db.add(Activity(deal_id=deal.id, kind="Meeting", user_id=rep.id, note=rnd.choice(["Workshop with client architects", "Commercial review", "Exec sponsor check-in"]),
                                created_at=now - timedelta(days=rnd.randint(0, span))))
        open_deals = [d for d in deals if d.stage not in ("Closed-Won", "Closed-Lost")] or deals
        for i, (days, done) in enumerate([(-6, True), (-4, True), (-3, True), (-2, False), (-1, False), (0, False), (0, False), (2, False), (5, False)]):
            deal = open_deals[i % len(open_deals)] if open_deals else None
            ct = next((c for c in contacts if deal and c.account_id == deal.account_id), None)
            due = (now + timedelta(days=days)).replace(hour=10 + i % 6, minute=0, second=0, microsecond=0)
            db.add(FollowUp(title=rnd.choice(["Chase SOW comments", "Confirm decision makers", "Share case study", "Book commercial review",
                                              "Check PO status with procurement"]) + (f": {deal.name}" if deal else ""),
                            owner_id=rep.id, deal_id=deal.id if deal else None, account_id=deal.account_id if deal else None,
                            contact_id=ct.id if ct else None, channel=rnd.choice(["Call", "WhatsApp", "Meeting", "Email"]), due_at=due,
                            status="Done" if done else "Open", done_at=due if done else None, outcome="Done" if done else None,
                            repeat_every_days=7 if i == 7 else None, source="manual"))
    db.commit()


def seed_target_reference(db: Session, demo: bool = True):
    """Target-architecture reference data. Idempotent and safe on an existing database: fills only empty fields."""
    from .models import SERVICE_LINES, Budget, Deal, Employee, ForecastLine, Project
    from .services import controls

    defaults = {"UK": ("xero", "OUTPUT2", "200"), "US": ("xero", None, "200"), "IN": ("zoho_books", None, None), "AE": ("zoho_books", None, None)}
    for e in db.query(Entity):
        if e.accounting_system is None and e.code in defaults:
            e.accounting_system, e.accounting_tax_code, e.accounting_account_code = defaults[e.code]
    for e in db.query(Employee).filter(Employee.employment_type.is_(None)):
        e.employment_type = "Employee"
    for d in db.query(Deal).filter(Deal.crm_source.is_(None)):
        d.crm_source = "project360"
    for p in db.query(Project):
        controls.ensure_onboarding(db, p)
    for fl in db.query(ForecastLine).filter(ForecastLine.rate_status.is_(None)):
        sow = db.get(Sow, fl.sow_id)
        if sow and sow.status == "Signed":
            fl.rate_status = "Standard"  # already contracted: not re-checked
        else:
            controls.check_rate(db, fl, None)
    if not demo:
        db.commit()
        return

    from .config import settings
    if settings.crm_source == "zoho_crm":  # demo: everything CRM-side reads as mirrored from Zoho CRM
        from .models import Account, Contact
        for acc in db.query(Account).filter(Account.zoho_id.is_(None)):
            acc.zoho_id = f"zcrm_demo_acc_{acc.id}"
        for c in db.query(Contact).filter(Contact.zoho_id.is_(None)):
            c.zoho_id = f"zcrm_demo_con_{c.id}"
        for d in db.query(Deal).filter(Deal.zoho_id.is_(None)):
            d.zoho_id = f"zcrm_demo_deal_{d.id}"
        for d in db.query(Deal).filter(Deal.crm_source != "zoho_crm"):
            d.crm_source = "zoho_crm"
    lines = {"Vodafone UK": "Integration", "Northbridge Bank": "Integration", "Helios Energy": "Agentic Operations and Automation",
             "Arcadia Insurance": "Digital Transformation"}
    for p in db.query(Project).filter(Project.service_line.is_(None)):
        p.service_line = lines.get(p.account.name)
    for d in db.query(Deal).filter(Deal.service_line.is_(None)):
        d.service_line = lines.get(d.account.name)
    contractor = db.query(Employee).filter(Employee.emp_code == "SAN1007").first()
    if contractor and contractor.employment_type == "Employee" and not db.query(Budget).first():
        contractor.employment_type = "Contractor"
    year = date.today().year
    if not db.query(Budget).filter(Budget.year == year).first():
        plan = {"Integration": (42000, 19000), "Agentic Operations and Automation": (6000, 2500),
                "Digital Transformation": (4000, 1600), "DevSecOps and Cloud": (3000, 1200)}
        for m in range(9 if year == 2026 else 1, 13):  # demo data starts in September 2026
            for sl in SERVICE_LINES:
                rev, cost = plan[sl]
                db.add(Budget(year=year, month=m, service_line=sl, revenue=rev, cost=cost))
    seed_finance_demo(db)
    from .models import Approval, PurchaseOrder
    vf_po = db.query(PurchaseOrder).filter(PurchaseOrder.po_number == "ARIBA-PO-4500981234").first()
    if vf_po and not vf_po.valid_to:
        vf_po.valid_to = date(2027, 3, 31)
    if not db.query(Approval).first():
        ext = db.query(Sow).filter(Sow.sow_type == "Extension", Sow.status == "Draft").first()
        qa = db.query(ForecastLine).filter(ForecastLine.sow_id == ext.id, ForecastLine.role == "QA Automation Engineer").first() if ext else None
        lead = _demo_user(db, "pmo", title="SOW Lead")
        if qa and lead:
            qa.bill_rate_day = 210  # client asked for a discount on the extension: below the 230 rate card
            controls.check_rate(db, qa, lead)
    seed_client_templates(db)
    db.commit()


def seed_client_templates(db: Session):
    """Demo data behind the client templates: Vodafone's bill-to companies and numbering, SOW tracker fields, and an
    invented release-domain SOW whose November 2026 timesheet pack shows a capped month (63 days, 28,800 by timesheet,
    capped at the 28,500 milestone)."""
    from datetime import timedelta

    from .models import BillToCompany, ForecastLine, Timesheet
    from .services import invoice_service, sow_service
    vf = db.query(Account).filter(Account.name == "Vodafone UK").first()
    if not vf or db.query(BillToCompany).filter(BillToCompany.account_id == vf.id).first():
        return
    vf.bu_id, vf.short_code = vf.bu_id or "BU901", vf.short_code or "VF"
    vf.invoice_prefix, vf.invoice_number_format = vf.invoice_prefix or "VF", vf.invoice_number_format or "{prefix}{yyyy}{mm}{dd}{seq:2}"
    ltd = BillToCompany(account_id=vf.id, name="Vodafone Ltd", tax_treatment="standard")
    vpc = BillToCompany(account_id=vf.id, name="Vodafone Procurement Company S.a r.l.", tax_treatment="reverse_charge",
                        invoice_prefix="VPC", address="Luxembourg")
    db.add_all([ltd, vpc])
    db.flush()
    admin = _demo_user(db, "admin")
    pmo = _demo_user(db, "pmo", title="SOW Lead") or admin
    fin = _demo_user(db, "finance") or admin

    s_vf = db.query(Sow).filter(Sow.title == "API Integration Programme - Phase 2", Sow.parent_sow_id.is_(None)).first()
    if s_vf:
        s_vf.client_division, s_vf.procurement_route, s_vf.client_ref = "VF-UK", "Fieldglass", "DEMO-SOW-0001"
        s_vf.client_manager, s_vf.client_po_contact, s_vf.spoc_id, s_vf.bill_to_id = "XA", "XB", pmo.id, ltd.id
        s_vf.sent_on, s_vf.portal_raised_on, s_vf.portal_reviewed_on = date(2026, 8, 24), date(2026, 8, 26), date(2026, 8, 27)
        s_vf.portal_accepted_on, s_vf.portal_approved_on = date(2026, 8, 31), date(2026, 9, 3)
        po = db.query(PurchaseOrder).filter(PurchaseOrder.sow_id == s_vf.id).first()
        if po:
            po.issued_by = "Vodafone"
    p_vf = db.get(Project, s_vf.project_id) if s_vf else None
    if not p_vf:
        return
    tpl = db.query(SowTemplate).filter(SowTemplate.account_id == vf.id).first()

    # ---- Release domain SOW: T&M by client work item, capped at a monthly milestone
    rd = sow_service.create_sow(db, p_vf, tpl, "Release Domain - Release, Deployment and Test Services - FY27 Q3", 85500,
                                 date(2026, 10, 1), date(2026, 12, 31), None, "Time & Material", admin)
    rd.client_division, rd.procurement_route, rd.client_ref = "VF-UK", "Fieldglass", "DEMO-SOW-0002"
    rd.client_manager, rd.client_po_contact, rd.spoc_id, rd.bill_to_id, rd.cap_by_milestone = "XC", "XB", pmo.id, ltd.id, True
    rd.sent_on, rd.portal_raised_on, rd.portal_reviewed_on = date(2026, 9, 10), date(2026, 9, 11), date(2026, 9, 11)
    rd.portal_accepted_on, rd.portal_approved_on = date(2026, 9, 15), date(2026, 9, 17)
    for to in ["In Review", "Approved", "Sent to Client", "Signed"]:
        sow_service.transition(db, rd, to, admin, "Uploaded to Fieldglass" if to == "Signed" else None, "DEMO-SOW-0002" if to == "Signed" else None)
    rd_po = db.query(PurchaseOrder).filter(PurchaseOrder.sow_id == rd.id).first()
    rd_po.status, rd_po.po_number, rd_po.issued_by, rd_po.amount = "Received", "9900000101", "Vodafone", 85500
    rd_po.requested_on, rd_po.received_on, rd_po.valid_to, rd_po.next_follow_up = date(2026, 9, 17), date(2026, 9, 24), date(2026, 12, 31), None
    for m, due in [("October 2026", date(2026, 10, 31)), ("November 2026", date(2026, 11, 30)), ("December 2026", date(2026, 12, 31))]:
        db.add(Milestone(sow_id=rd.id, name=m, amount=28500, due_date=due, status="Planned"))
    rd.status_notes = [{"on": "2026-09-18", "by": "PMO", "text": "Fieldglass SOW approved; PO requested"}]
    people = [("SAN3001", "Anil Prakash", "Release Manager", "DEMO-RD-REL", "RLS-1101", "Release and Deployment", "Release Management",
               "Release Management", "XC", 450, 20),
              ("SAN3002", "Rhea Pillai", "Deployment Manager", "DEMO-RD-DEP", "RLS-1102", "Release and Deployment", "Deployment Management",
               "Deployment Management", "XE", 450, 20),
              ("SAN3003", "Divya Francis", "Test Manager", "DEMO-RD-TEST", "RLS-1103", "Test Management", "Test Management",
               "Test Management", "XF", 450, 20),
              ("SAN3004", "Ravi Desai", "Account Delivery Lead", "DEMO-RD-LEAD", "RLS-1201", "Release and Deployment", "Account Delivery Lead",
               "Release Domain - Service Lead", "XG", 600, 3)]
    weekdays = [date(2026, 11, 1) + timedelta(days=i) for i in range(30) if (date(2026, 11, 1) + timedelta(days=i)).weekday() < 5]
    for code, name, desig, job, client_code, group, desc, comment, lead, rate, days in people:
        e = db.query(Employee).filter(Employee.emp_code == code).first()
        if not e:
            e = Employee(emp_code=code, name=name, designation=desig, location="UK" if code == "SAN3004" else "India",
                         cost_rate_day=180 if code != "SAN3004" else 320, cost_currency="GBP", email=f"{code.lower()}@sandhata.com",
                         employment_type="Employee")
            db.add(e)
            db.flush()
        db.add(JobCodeMap(job_code=job, sow_id=rd.id, team="Release Domain", client_code=client_code, budget_group=group,
                          description=desc, comments=comment, client_lead=lead, bill_rate_day=rate))
        db.add(ForecastLine(sow_id=rd.id, role=desig, employee_id=e.id, team="Release Domain", location="Offshore" if code != "SAN3004" else "Onshore",
                            bill_rate_day=rate, cost_rate_day=e.cost_rate_day, rate_status="Standard",
                            mandays={"2026-10": days, "2026-11": days, "2026-12": days}))
        for d in weekdays[:days]:
            db.add(Timesheet(employee_id=e.id, staff_name=e.name, emp_code=code, work_date=d, hours=8, job_code=job,
                             project_description=desc, approving_manager=lead, approval_status="Approved", sow_id=rd.id,
                             team="Release Domain", source="zoho_people", external_id=f"demo-rd-{code}-{d.isoformat()}"))

    # E09-S07: the Nov-26 pack went to the client on 2 Dec and is still waiting for confirmation (shows in Exceptions)
    from .models import TimesheetPackConfirmation
    db.add(TimesheetPackConfirmation(sow_id=rd.id, month="2026-11", version=1, sent_on=date(2026, 12, 2), sent_by_id=pmo.id,
                                     sent_to="Release domain lead (client)", status="Sent"))

    # ---- VF-GROUP SOW billed to Vodafone Procurement Company: no UK VAT, VPC invoice numbering
    grp = sow_service.create_sow(db, p_vf, tpl, "TaaS Support - FY27 Q3", 45000, date(2026, 10, 1), date(2026, 12, 31), None, "Milestone", admin)
    grp.client_division, grp.procurement_route, grp.client_ref = "VF-GROUP", "Ariba", "DEMO-CPR-0001"
    grp.client_manager, grp.client_po_contact, grp.spoc_id, grp.bill_to_id = "XC", "XD", pmo.id, vpc.id
    grp.sent_on = date(2026, 9, 14)
    for to in ["In Review", "Approved", "Sent to Client", "Signed"]:
        sow_service.transition(db, grp, to, admin, "Signed in Ariba" if to == "Signed" else None, None)
    gpo = db.query(PurchaseOrder).filter(PurchaseOrder.sow_id == grp.id).first()
    gpo.status, gpo.po_number, gpo.issued_by, gpo.amount = "Received", "9900000102", "Vodafone", 45000
    gpo.requested_on, gpo.received_on, gpo.next_follow_up = date(2026, 9, 20), date(2026, 10, 2), None
    gms = Milestone(sow_id=grp.id, name="Q3 support - November 2026", amount=15000, due_date=date(2026, 11, 30), status="Completed",
                    completed_on=date(2026, 11, 30))
    db.add(gms)
    db.flush()
    inv = invoice_service.invoice_milestone(db, gms, fin)
    invoice_service.transition(db, inv, "Submitted", fin, portal_ref="ARIBA-INV-DEMO-202611")  # Ariba route needs the reference (#31)
    inv.issue_date = date(2026, 12, 1)
    db.flush()


def seed_finance_demo(db: Session):
    """Demo CTC for staff (incl. a few support roles) and a ledger built by the mock accounting connector."""
    from .models import Employee, LedgerLine, PayrollCost
    if db.query(PayrollCost).first():
        return
    for code, name, desig, loc in [("SAN9001", "Nandini Iyer", "Finance Executive", "India"), ("SAN9002", "Suresh Babu", "HR Manager", "India"),
                                   ("SAN9003", "Hannah Wright", "Head of Delivery", "UK")]:
        if not db.query(Employee).filter(Employee.emp_code == code).first():
            db.add(Employee(emp_code=code, name=name, designation=desig, location=loc, cost_rate_day=0, cost_currency="GBP",
                            email=f"{code.lower()}@sandhata.com", employment_type="Employee", staff_category="Support"))
    db.flush()
    ctc = {"SAN1001": 260000, "SAN1002": 185000, "SAN1003": 115000, "SAN1004": 105000, "SAN1005": 160000, "SAN1006": 185000,
           "SAN2001": 9800, "SAN9001": 60000, "SAN9002": 110000, "SAN9003": 7000}
    for e in db.query(Employee).filter(Employee.emp_code.in_(list(ctc))):
        db.add(PayrollCost(employee_id=e.id, month="2026-09", ctc=ctc[e.emp_code], currency="GBP" if e.location == "UK" else "INR", source="mock"))
    db.flush()
    from .config import settings
    if settings.accounting_mode == "mock" and not db.query(LedgerLine).first():
        from .services.finance_service import sync_ledger
        sync_ledger(db, ["2026-09", "2026-10", "2026-11"])
