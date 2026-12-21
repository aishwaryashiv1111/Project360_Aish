"""Project 360 data model. Works on PostgreSQL (production) and SQLite (tests)."""
from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def now() -> datetime:
    return datetime.utcnow()


class Model(Base):
    __abstract__ = True
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)

    def to_dict(self, *extra: str) -> dict:
        out = {}
        for c in self.__table__.columns:
            v = getattr(self, c.name)
            if c.name == "password_hash":
                continue
            out[c.name] = v.isoformat() if isinstance(v, (date, datetime)) else v
        for name in extra:
            out[name] = getattr(self, name)
        return out


# ---------------------------------------------------------------- admin / reference
class User(Model):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(30))  # admin|sales|pmo|finance|management
    title: Mapped[str | None] = mapped_column(String(100))  # e.g. SOW Lead, PMO Lead, PMO Head
    password_hash: Mapped[str] = mapped_column(String(200))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    phone: Mapped[str | None] = mapped_column(String(30))  # agent's own phone: the dialer rings this first


class Entity(Model):
    __tablename__ = "entities"
    code: Mapped[str] = mapped_column(String(10), unique=True)  # UK, US, IN, AE
    name: Mapped[str] = mapped_column(String(200))
    currency: Mapped[str] = mapped_column(String(3))
    tax_name: Mapped[str] = mapped_column(String(20))
    tax_rate: Mapped[float] = mapped_column(Float, default=0)
    invoice_prefix: Mapped[str] = mapped_column(String(20))
    next_invoice_no: Mapped[int] = mapped_column(Integer, default=1)
    payment_terms_days: Mapped[int] = mapped_column(Integer, default=30)
    accounting_system: Mapped[str | None] = mapped_column(String(20))  # zoho_books | xero | none
    accounting_tax_code: Mapped[str | None] = mapped_column(String(60))  # Books tax_id or Xero TaxType
    accounting_account_code: Mapped[str | None] = mapped_column(String(30))  # Xero sales account code
    accounting_org_id: Mapped[str | None] = mapped_column(String(80))  # Zoho Books organization_id or Xero tenant id for this entity


class FxRate(Model):
    __tablename__ = "fx_rates"
    currency: Mapped[str] = mapped_column(String(3), unique=True)
    rate_to_reporting: Mapped[float] = mapped_column(Float)  # 1 unit of currency = x reporting currency


class RateCard(Model):
    __tablename__ = "rate_cards"
    role: Mapped[str] = mapped_column(String(100))
    location: Mapped[str] = mapped_column(String(20))  # Onshore | Offshore, or the delivery location (UK, India)
    currency: Mapped[str] = mapped_column(String(3))
    bill_rate_day: Mapped[float] = mapped_column(Float)
    cost_rate_day: Mapped[float] = mapped_column(Float)
    grade: Mapped[str | None] = mapped_column(String(40))  # the client's class (grade), e.g. 'T 1' (E06-S04)
    valid_from: Mapped[date | None] = mapped_column(Date)  # empty = always valid
    valid_to: Mapped[date | None] = mapped_column(Date)


class Holiday(Model):
    __tablename__ = "holidays"
    location: Mapped[str] = mapped_column(String(50))  # India, UK, ...
    day: Mapped[date] = mapped_column(Date)
    name: Mapped[str] = mapped_column(String(100))


# ---------------------------------------------------------------- CRM
class Account(Model):
    __tablename__ = "accounts"
    name: Mapped[str] = mapped_column(String(200), index=True)
    industry: Mapped[str | None] = mapped_column(String(100))
    country: Mapped[str | None] = mapped_column(String(100))
    website: Mapped[str | None] = mapped_column(String(200))
    account_head_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    entity_code: Mapped[str] = mapped_column(String(10), default="UK")
    procurement_system: Mapped[str | None] = mapped_column(String(100))  # e.g. SAP Fieldglass + Ariba
    zoho_id: Mapped[str | None] = mapped_column(String(50))
    books_customer_id: Mapped[str | None] = mapped_column(String(60))
    xero_contact_id: Mapped[str | None] = mapped_column(String(60))
    # Finance fields kept in Project 360 (not in Zoho CRM): used by the invoice register and client trackers
    bu_id: Mapped[str | None] = mapped_column(String(20))  # finance business unit, e.g. BU901 (Vodafone)
    short_code: Mapped[str | None] = mapped_column(String(20))  # client short name in trackers, e.g. VF
    invoice_prefix: Mapped[str | None] = mapped_column(String(20))  # e.g. VF, AVIVA, RBS
    invoice_number_format: Mapped[str | None] = mapped_column(String(60))  # e.g. {prefix}{yyyy}{mm}{dd}{seq:2}
    # E09-S07: the month's T&M invoice stays in Draft until the client confirms the timesheet pack
    invoice_needs_client_confirmation: Mapped[bool | None] = mapped_column(Boolean, default=False)
    contacts = relationship("Contact", back_populates="account", cascade="all, delete-orphan")


TAX_TREATMENTS = ["standard", "zero_rated", "reverse_charge", "exempt", "outside_scope"]


class BillToCompany(Model):
    """A client's legal entity that receives invoices: one account can have several (Vodafone Ltd, Vodafone Procurement Company)."""
    __tablename__ = "bill_to_companies"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    tax_treatment: Mapped[str] = mapped_column(String(20), default="standard")  # standard = the billing entity's VAT/GST rate
    vat_number: Mapped[str | None] = mapped_column(String(40))
    address: Mapped[str | None] = mapped_column(Text)
    invoice_prefix: Mapped[str | None] = mapped_column(String(20))  # overrides the account's, e.g. VPC
    invoice_number_format: Mapped[str | None] = mapped_column(String(60))
    accounting_tax_code: Mapped[str | None] = mapped_column(String(60))  # Books tax_id / Xero TaxType for this treatment
    books_customer_id: Mapped[str | None] = mapped_column(String(60))
    xero_contact_id: Mapped[str | None] = mapped_column(String(60))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Contact(Model):
    __tablename__ = "contacts"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(String(50))
    title: Mapped[str | None] = mapped_column(String(100))
    zoho_id: Mapped[str | None] = mapped_column(String(50))
    whatsapp_opt_in: Mapped[bool | None] = mapped_column(Boolean, default=False)  # consent to receive WhatsApp
    do_not_record: Mapped[bool | None] = mapped_column(Boolean, default=False)  # never record calls with this contact
    account = relationship("Account", back_populates="contacts")


DEAL_STAGES = ["Qualification", "Needs Analysis", "Proposal", "Negotiation", "Closed-Won", "Closed-Lost"]
STAGE_PROBABILITY = {"Qualification": 10, "Needs Analysis": 25, "Proposal": 50, "Negotiation": 75, "Closed-Won": 100, "Closed-Lost": 0}


class Deal(Model):
    __tablename__ = "deals"
    name: Mapped[str] = mapped_column(String(200))
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    stage: Mapped[str] = mapped_column(String(30), default="Qualification")
    deal_type: Mapped[str] = mapped_column(String(20), default="New")  # New | Extension
    amount: Mapped[float] = mapped_column(Float, default=0)
    currency: Mapped[str] = mapped_column(String(3), default="GBP")
    probability: Mapped[int] = mapped_column(Integer, default=10)
    expected_close: Mapped[date | None] = mapped_column(Date)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    account_head_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    client_requester: Mapped[str | None] = mapped_column(String(200))  # client account manager raising the SOW
    description: Mapped[str | None] = mapped_column(Text)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime)
    zoho_id: Mapped[str | None] = mapped_column(String(50))
    service_line: Mapped[str | None] = mapped_column(String(60))
    crm_source: Mapped[str | None] = mapped_column(String(20))  # project360 | zoho_crm
    crm_sync_error: Mapped[str | None] = mapped_column(String(300))
    account = relationship("Account")


class Activity(Model):
    __tablename__ = "activities"
    deal_id: Mapped[int] = mapped_column(ForeignKey("deals.id"))
    kind: Mapped[str] = mapped_column(String(30), default="Note")  # Note|Call|Meeting|Email|System
    note: Mapped[str] = mapped_column(Text)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


# ---------------------------------------------------------------- PMO
class PmoIntake(Model):
    __tablename__ = "pmo_intakes"
    deal_id: Mapped[int] = mapped_column(ForeignKey("deals.id"), unique=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"))
    status: Mapped[str] = mapped_column(String(20), default="New")  # New|Accepted|Rejected
    pm_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    notes: Mapped[str | None] = mapped_column(Text)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime)


class Project(Model):
    __tablename__ = "projects"
    code: Mapped[str] = mapped_column(String(30), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    deal_id: Mapped[int | None] = mapped_column(ForeignKey("deals.id"))
    pm_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(20), default="Initiated")  # Initiated|Active|On Hold|Closed
    currency: Mapped[str] = mapped_column(String(3), default="GBP")
    entity_code: Mapped[str] = mapped_column(String(10), default="UK")
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    service_line: Mapped[str | None] = mapped_column(String(60))
    account = relationship("Account")


class SowTemplate(Model):
    __tablename__ = "sow_templates"
    name: Mapped[str] = mapped_column(String(200))
    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))  # set = client's own template
    billing_model: Mapped[str] = mapped_column(String(30), default="Time & Material")
    description: Mapped[str | None] = mapped_column(Text)
    sections: Mapped[list] = mapped_column(JSON, default=list)  # [{title, body}] with {{merge_fields}}
    active: Mapped[bool] = mapped_column(Boolean, default=True)


SOW_FLOW = ["Draft", "In Review", "Approved", "Sent to Client", "Signed"]


class Sow(Model):
    __tablename__ = "sows"
    number: Mapped[str] = mapped_column(String(40), unique=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    template_id: Mapped[int | None] = mapped_column(ForeignKey("sow_templates.id"))
    parent_sow_id: Mapped[int | None] = mapped_column(ForeignKey("sows.id"))
    sow_type: Mapped[str] = mapped_column(String(20), default="New")  # New|Extension
    title: Mapped[str] = mapped_column(String(300))
    billing_model: Mapped[str] = mapped_column(String(30), default="Time & Material")
    currency: Mapped[str] = mapped_column(String(3), default="GBP")
    entity_code: Mapped[str] = mapped_column(String(10), default="UK")
    value: Mapped[float] = mapped_column(Float, default=0)
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(30), default="Draft")
    version: Mapped[int] = mapped_column(Integer, default=1)
    sections: Mapped[list] = mapped_column(JSON, default=list)
    fieldglass_sow_id: Mapped[str | None] = mapped_column(String(60))
    history: Mapped[list] = mapped_column(JSON, default=list)  # [{at, by, from, to, comment}]
    # ---- client SOW tracker fields (were manual columns on the Zoho Analytics export)
    client_division: Mapped[str | None] = mapped_column(String(60))  # e.g. VF-UK, VF-VOIS, VF-GROUP, VF-RICOH
    procurement_route: Mapped[str | None] = mapped_column(String(30))  # Fieldglass | Ariba | Oracle | Email | Intermediary | Direct
    client_ref: Mapped[str | None] = mapped_column(String(200))  # Fieldglass SOW no. / RICOH ref / CPR bid id (one per line)
    client_manager: Mapped[str | None] = mapped_column(String(100))
    client_po_contact: Mapped[str | None] = mapped_column(String(100))
    spoc_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))  # Sandhata SPOC
    bill_to_id: Mapped[int | None] = mapped_column(ForeignKey("bill_to_companies.id"))
    cap_by_milestone: Mapped[bool | None] = mapped_column(Boolean, default=False)  # T&M invoice = MIN(timesheet value, milestone)
    fy_label: Mapped[str | None] = mapped_column(String(30))  # override of the computed financial year
    sent_on: Mapped[date | None] = mapped_column(Date)  # sent to client
    portal_raised_on: Mapped[date | None] = mapped_column(Date)  # Fieldglass: raised, reviewed, accepted, approved
    portal_reviewed_on: Mapped[date | None] = mapped_column(Date)
    portal_accepted_on: Mapped[date | None] = mapped_column(Date)
    portal_approved_on: Mapped[date | None] = mapped_column(Date)
    tracker_status: Mapped[str | None] = mapped_column(String(10))  # Open | Closed; empty = worked out from the PO
    status_notes: Mapped[list | None] = mapped_column(JSON, default=list)  # [{on, by, text}]
    project = relationship("Project")


class Milestone(Model):
    __tablename__ = "milestones"
    sow_id: Mapped[int] = mapped_column(ForeignKey("sows.id"))
    name: Mapped[str] = mapped_column(String(200))
    amount: Mapped[float] = mapped_column(Float, default=0)
    due_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="Planned")  # Planned|Completed|Invoiced
    completed_on: Mapped[date | None] = mapped_column(Date)


class ForecastLine(Model):
    """One row of the old per-SOW forecast Excel: a role/person with day rates and mandays per month."""
    __tablename__ = "forecast_lines"
    sow_id: Mapped[int] = mapped_column(ForeignKey("sows.id"))
    role: Mapped[str] = mapped_column(String(100))
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"))
    team: Mapped[str | None] = mapped_column(String(100))
    location: Mapped[str] = mapped_column(String(20), default="Offshore")
    bill_rate_day: Mapped[float] = mapped_column(Float, default=0)
    cost_rate_day: Mapped[float] = mapped_column(Float, default=0)
    mandays: Mapped[dict] = mapped_column(JSON, default=dict)  # {"2026-12": 20, ...}
    rate_status: Mapped[str | None] = mapped_column(String(20))  # Standard | Pending | Approved | Rejected
    standard_rate_day: Mapped[float | None] = mapped_column(Float)  # rate card bill rate at the time of the check
    grade: Mapped[str | None] = mapped_column(String(40))  # class from the forecast workbook (E06-S04)
    fte: Mapped[float | None] = mapped_column(Float)


PO_FLOW = ["Requested", "Awaiting Client Approval", "Received", "Rejected", "Closed"]


class PurchaseOrder(Model):
    __tablename__ = "purchase_orders"
    sow_id: Mapped[int] = mapped_column(ForeignKey("sows.id"))
    po_number: Mapped[str | None] = mapped_column(String(60))  # SAP Ariba PO number
    status: Mapped[str] = mapped_column(String(40), default="Requested")
    amount: Mapped[float] = mapped_column(Float, default=0)
    currency: Mapped[str] = mapped_column(String(3), default="GBP")
    client_contact: Mapped[str | None] = mapped_column(String(200))
    requested_on: Mapped[date | None] = mapped_column(Date)
    received_on: Mapped[date | None] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date)
    next_follow_up: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)
    issued_by: Mapped[str | None] = mapped_column(String(60))  # client, or an intermediary such as RICOH


class PoChase(Model):
    __tablename__ = "po_chases"
    po_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id"))
    channel: Mapped[str] = mapped_column(String(30), default="Email")
    contact: Mapped[str | None] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(Text)
    next_follow_up: Mapped[date | None] = mapped_column(Date)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


# ---------------------------------------------------------------- people / timesheets
class Employee(Model):
    __tablename__ = "employees"
    emp_code: Mapped[str] = mapped_column(String(30), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(200))
    designation: Mapped[str | None] = mapped_column(String(100))
    location: Mapped[str] = mapped_column(String(50), default="India")
    cost_rate_day: Mapped[float] = mapped_column(Float, default=0)
    cost_currency: Mapped[str] = mapped_column(String(3), default="GBP")
    zoho_id: Mapped[str | None] = mapped_column(String(50))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    employment_type: Mapped[str | None] = mapped_column(String(20), default="Employee")  # Employee | Contractor
    staff_category: Mapped[str | None] = mapped_column(String(20))  # Delivery | Support; empty = Delivery if ever rostered or billed


class RosterEntry(Model):
    """Replaces the client 'contact list' Excel: who is deployed on which account/SOW/team."""
    __tablename__ = "roster_entries"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"))
    sow_id: Mapped[int | None] = mapped_column(ForeignKey("sows.id"))
    team: Mapped[str | None] = mapped_column(String(100))
    onboard_date: Mapped[date | None] = mapped_column(Date)
    offboard_date: Mapped[date | None] = mapped_column(Date)


class JobCodeMap(Model):
    __tablename__ = "job_code_maps"
    __table_args__ = (UniqueConstraint("job_code"),)
    job_code: Mapped[str] = mapped_column(String(80))
    sow_id: Mapped[int] = mapped_column(ForeignKey("sows.id"))
    team: Mapped[str | None] = mapped_column(String(100))
    # client work item, as the client's timesheet pack (e.g. the Release Domain demo SOW) shows it
    client_code: Mapped[str | None] = mapped_column(String(60))  # Project code / defect id / PBI, e.g. RLS-1101
    budget_group: Mapped[str | None] = mapped_column(String(100))  # e.g. Test Management
    description: Mapped[str | None] = mapped_column(String(200))
    comments: Mapped[str | None] = mapped_column(String(200))
    client_lead: Mapped[str | None] = mapped_column(String(100))  # client project manager / lead
    wbs: Mapped[str | None] = mapped_column(String(60))
    cost_centre: Mapped[str | None] = mapped_column(String(60))
    auc: Mapped[str | None] = mapped_column(String(60))
    item_status: Mapped[str | None] = mapped_column(String(40))
    bill_rate_day: Mapped[float | None] = mapped_column(Float)  # rate for this work item; empty = the person's forecast rate
    # E07-S07: a generic job name ('Development') maps by job + project + client. job_code stays the unique key; on an
    # uploaded row job_name is the job as written, and project_name / account_id (client) narrow the match when set.
    job_name: Mapped[str | None] = mapped_column(String(120))
    project_name: Mapped[str | None] = mapped_column(String(300))
    client_name: Mapped[str | None] = mapped_column(String(200))  # client as written in the upload
    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))  # client resolved by name or alias


class Timesheet(Model):
    """One line of the Consolidated Timesheet Report (CTR): one person, one day, one job code."""
    __tablename__ = "timesheets"
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"))
    staff_name: Mapped[str] = mapped_column(String(200))
    emp_code: Mapped[str | None] = mapped_column(String(30))
    work_date: Mapped[date] = mapped_column(Date, index=True)
    hours: Mapped[float] = mapped_column(Float)
    job_code: Mapped[str | None] = mapped_column(String(80))
    project_description: Mapped[str | None] = mapped_column(String(300))
    approving_manager: Mapped[str | None] = mapped_column(String(200))
    approval_status: Mapped[str] = mapped_column(String(20), default="Approved")
    sow_id: Mapped[int | None] = mapped_column(ForeignKey("sows.id"))
    team: Mapped[str | None] = mapped_column(String(100))
    source: Mapped[str] = mapped_column(String(30), default="zoho_people")
    external_id: Mapped[str | None] = mapped_column(String(80), index=True)
    client_name: Mapped[str | None] = mapped_column(String(200))  # Zoho Analytics timelog 'Client Name' (E07-S06)
    job_description: Mapped[str | None] = mapped_column(String(300))  # timelog 'Description(Job)'
    # the work item (job_code_maps.id) it matched (E07-S07); no foreign key, so a mapping can still be removed
    job_code_map_id: Mapped[int | None] = mapped_column(Integer)


class ClientAlias(Model):
    """A client-name variant used in Zoho People / Analytics ('Vodafone Group') for an account (E07-S07). Project 360
    data: the Zoho CRM account itself is never changed."""
    __tablename__ = "client_aliases"
    alias: Mapped[str] = mapped_column(String(200), unique=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))


class Leave(Model):
    __tablename__ = "leaves"
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"))
    day: Mapped[date] = mapped_column(Date)
    days: Mapped[float] = mapped_column(Float, default=1)
    leave_type: Mapped[str] = mapped_column(String(50), default="Annual")


RECON_FLOW = ["Draft", "SOW Lead Reviewed", "PMO Lead Reviewed", "Approved"]


class Reconciliation(Model):
    __tablename__ = "reconciliations"
    __table_args__ = (UniqueConstraint("account_id", "month"),)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    month: Mapped[str] = mapped_column(String(7))  # YYYY-MM
    status: Mapped[str] = mapped_column(String(30), default="Draft")
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    reviews: Mapped[list] = mapped_column(JSON, default=list)


# ---------------------------------------------------------------- billing
INVOICE_FLOW = ["Draft", "Milestone Submitted", "GRN Approved", "Submitted", "Paid"]  # Fieldglass route; others skip the middle (invoice_service.ROUTE_STEPS)


class Invoice(Model):
    __tablename__ = "invoices"
    number: Mapped[str | None] = mapped_column(String(40), unique=True)
    sow_id: Mapped[int] = mapped_column(ForeignKey("sows.id"))
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    po_id: Mapped[int | None] = mapped_column(ForeignKey("purchase_orders.id"))
    milestone_id: Mapped[int | None] = mapped_column(ForeignKey("milestones.id"))
    reconciliation_id: Mapped[int | None] = mapped_column(ForeignKey("reconciliations.id"))
    kind: Mapped[str] = mapped_column(String(20))  # Milestone | Monthly
    period: Mapped[str | None] = mapped_column(String(7))
    currency: Mapped[str] = mapped_column(String(3))
    entity_code: Mapped[str] = mapped_column(String(10))
    subtotal: Mapped[float] = mapped_column(Float, default=0)
    tax_name: Mapped[str | None] = mapped_column(String(20))
    tax_rate: Mapped[float] = mapped_column(Float, default=0)
    tax: Mapped[float] = mapped_column(Float, default=0)
    total: Mapped[float] = mapped_column(Float, default=0)
    status: Mapped[str] = mapped_column(String(30), default="Draft")
    lines: Mapped[list] = mapped_column(JSON, default=list)
    fieldglass_ref: Mapped[str | None] = mapped_column(String(60))
    ariba_ref: Mapped[str | None] = mapped_column(String(60))
    portal_name: Mapped[str | None] = mapped_column(String(20))  # where the invoice was submitted: Ariba | Oracle | Fieldglass | Email
    portal_ref: Mapped[str | None] = mapped_column(String(60))  # the invoice's reference in that portal
    issue_date: Mapped[date | None] = mapped_column(Date)
    due_date: Mapped[date | None] = mapped_column(Date)
    paid_date: Mapped[date | None] = mapped_column(Date)
    override_reason: Mapped[str | None] = mapped_column(Text)
    accounting_system: Mapped[str | None] = mapped_column(String(20))  # zoho_books | xero
    accounting_id: Mapped[str | None] = mapped_column(String(80))
    accounting_number: Mapped[str | None] = mapped_column(String(60))
    accounting_status: Mapped[str | None] = mapped_column(String(30))
    posted_at: Mapped[datetime | None] = mapped_column(DateTime)
    amount_paid: Mapped[float | None] = mapped_column(Float)
    balance_due: Mapped[float | None] = mapped_column(Float)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime)
    period_from: Mapped[date | None] = mapped_column(Date)  # service period (Inv From / Inv To)
    period_to: Mapped[date | None] = mapped_column(Date)
    bill_to_id: Mapped[int | None] = mapped_column(ForeignKey("bill_to_companies.id"))
    bill_to_name: Mapped[str | None] = mapped_column(String(200))  # company name as invoiced
    client_reference: Mapped[str | None] = mapped_column(String(200))  # the register's Comments: PO, SOW ref or person-month


PACK_STATUSES = ["Sent", "Confirmed", "Changes requested"]


class TimesheetPackConfirmation(Model):
    """E09-S07: one version of a SOW-month's client timesheet pack sent for confirmation. A re-issue is a new version;
    only the latest version counts."""
    __tablename__ = "timesheet_pack_confirmations"
    __table_args__ = (UniqueConstraint("sow_id", "month", "version"),)
    sow_id: Mapped[int] = mapped_column(ForeignKey("sows.id"), index=True)
    month: Mapped[str] = mapped_column(String(7))  # YYYY-MM
    version: Mapped[int] = mapped_column(Integer, default=1)
    sent_on: Mapped[date] = mapped_column(Date)
    sent_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    sent_to: Mapped[str] = mapped_column(String(200))  # the client recipient(s), free text
    status: Mapped[str] = mapped_column(String(30), default="Sent")  # Sent | Confirmed | Changes requested
    confirmed_by: Mapped[str | None] = mapped_column(String(200))  # the client person who replied, free text
    confirmed_on: Mapped[date | None] = mapped_column(Date)  # date of the client's reply (confirmation or change request)
    comment: Mapped[str | None] = mapped_column(Text)  # the changes the client asked for
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=now, onupdate=now)


# ---------------------------------------------------------------- platform
class Event(Model):
    __tablename__ = "events"
    type: Mapped[str] = mapped_column(String(60), index=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    delivered: Mapped[list] = mapped_column(JSON, default=list)


class Webhook(Model):
    __tablename__ = "webhooks"
    url: Mapped[str] = mapped_column(String(500))
    events: Mapped[list] = mapped_column(JSON, default=list)  # ["*"] or specific types
    secret: Mapped[str] = mapped_column(String(100))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class IntegrationRun(Model):
    __tablename__ = "integration_runs"
    integration: Mapped[str] = mapped_column(String(50))
    mode: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(20))
    detail: Mapped[dict] = mapped_column(JSON, default=dict)


class AuditLog(Model):
    __tablename__ = "audit_logs"
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(60))
    entity: Mapped[str] = mapped_column(String(60))
    entity_id: Mapped[int | None] = mapped_column(Integer)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)


# ---------------------------------------------------------------- sales productivity: calls, WhatsApp, follow-ups
class Communication(Model):
    """One call (Exotel) or one WhatsApp message (Meta Cloud API), logged against contact / deal / account."""
    __tablename__ = "communications"
    channel: Mapped[str] = mapped_column(String(20), index=True)  # call | whatsapp
    direction: Mapped[str] = mapped_column(String(10), default="outbound")  # outbound | inbound
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("contacts.id"))
    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    deal_id: Mapped[int | None] = mapped_column(ForeignKey("deals.id"))
    from_number: Mapped[str | None] = mapped_column(String(40))
    to_number: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(30), default="queued")  # call: queued|ringing|completed|no-answer|busy|failed ; wa: sent|delivered|read|failed|received
    duration_sec: Mapped[int | None] = mapped_column(Integer)
    recorded: Mapped[bool | None] = mapped_column(Boolean, default=False)
    recording_url: Mapped[str | None] = mapped_column(String(600))
    body: Mapped[str | None] = mapped_column(Text)
    template: Mapped[str | None] = mapped_column(String(100))
    outcome: Mapped[str | None] = mapped_column(String(60))  # Interested / Call back / Not reachable / ...
    notes: Mapped[str | None] = mapped_column(Text)
    external_id: Mapped[str | None] = mapped_column(String(120), index=True)  # Exotel CallSid / WhatsApp message id
    provider: Mapped[str | None] = mapped_column(String(20))  # exotel | meta | mock
    meta: Mapped[dict | None] = mapped_column(JSON, default=dict)


class FollowUp(Model):
    __tablename__ = "follow_ups"
    title: Mapped[str] = mapped_column(String(300))
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    deal_id: Mapped[int | None] = mapped_column(ForeignKey("deals.id"))
    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("contacts.id"))
    channel: Mapped[str] = mapped_column(String(20), default="Call")  # Call | WhatsApp | Email | Meeting | Task
    due_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    repeat_every_days: Mapped[int | None] = mapped_column(Integer)  # custom cadence: e.g. every 7 days until closed
    repeat_until: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="Open")  # Open | Done | Skipped
    done_at: Mapped[datetime | None] = mapped_column(DateTime)
    outcome: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(30), default="manual")  # manual | rule | call-outcome | recurring
    notes: Mapped[str | None] = mapped_column(Text)


class FollowUpRule(Model):
    """Custom cadence: when a deal enters a stage, schedule a follow-up for its owner after N days."""
    __tablename__ = "follow_up_rules"
    stage: Mapped[str] = mapped_column(String(30))
    days_after: Mapped[int] = mapped_column(Integer, default=2)
    channel: Mapped[str] = mapped_column(String(20), default="Call")
    title: Mapped[str] = mapped_column(String(300))
    repeat_every_days: Mapped[int | None] = mapped_column(Integer)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class WhatsAppTemplate(Model):
    """Approved message templates (must also exist and be approved in Meta WhatsApp Manager)."""
    __tablename__ = "whatsapp_templates"
    name: Mapped[str] = mapped_column(String(100))
    language: Mapped[str] = mapped_column(String(10), default="en")
    body: Mapped[str] = mapped_column(Text)  # preview text with {{1}}, {{2}} placeholders
    params: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


# ---------------------------------------------------------------- target architecture: controls
SERVICE_LINES = ["Digital Transformation", "Integration", "DevSecOps and Cloud", "Agentic Operations and Automation"]


class Budget(Model):
    """Monthly revenue and cost budget per service line (reporting currency)."""
    __tablename__ = "budgets"
    year: Mapped[int] = mapped_column(Integer, index=True)
    month: Mapped[int] = mapped_column(Integer)
    service_line: Mapped[str] = mapped_column(String(60))
    revenue: Mapped[float] = mapped_column(Float, default=0)
    cost: Mapped[float] = mapped_column(Float, default=0)


class OnboardingTask(Model):
    __tablename__ = "onboarding_tasks"
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    key: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(200))
    sort: Mapped[int] = mapped_column(Integer, default=0)
    auto: Mapped[bool] = mapped_column(Boolean, default=False)  # ticked by the system from data
    done: Mapped[bool] = mapped_column(Boolean, default=False)
    done_at: Mapped[datetime | None] = mapped_column(DateTime)
    done_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class Approval(Model):
    """Maker-checker approvals: non-standard rates, PO changes, invoice write-offs."""
    __tablename__ = "approvals"
    kind: Mapped[str] = mapped_column(String(30), index=True)  # rate_exception | po_change | write_off
    entity: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(300))
    reason: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="Pending")  # Pending | Approved | Rejected
    requested_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)
    comment: Mapped[str | None] = mapped_column(Text)


class OAuthToken(Model):
    """Provider tokens that rotate (e.g. Xero refresh tokens) are kept here, not in environment settings."""
    __tablename__ = "oauth_tokens"
    provider: Mapped[str] = mapped_column(String(30), unique=True)
    access_token: Mapped[str | None] = mapped_column(Text)
    refresh_token: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime)


# ---------------------------------------------------------------- C-suite financials
class LedgerLine(Model):
    """Profit-and-loss balance for one GL account, one entity, one month, from Zoho Books / Xero (or a Finance upload)."""
    __tablename__ = "ledger_lines"
    entity_code: Mapped[str] = mapped_column(String(10), index=True)
    month: Mapped[str] = mapped_column(String(7), index=True)  # YYYY-MM
    source: Mapped[str] = mapped_column(String(20))  # zoho_books | xero | upload | mock
    account_code: Mapped[str] = mapped_column(String(80))
    account_name: Mapped[str] = mapped_column(String(200))
    account_type: Mapped[str | None] = mapped_column(String(60))  # section in the source P&L (Income, Cost of Sales, Expense, ...)
    amount: Mapped[float] = mapped_column(Float, default=0)  # natural sign: income and expense both positive
    currency: Mapped[str] = mapped_column(String(3))
    synced_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class GlMap(Model):
    """Finance's one-time choice of management-accounts category for a GL account (overrides the automatic guess)."""
    __tablename__ = "gl_maps"
    __table_args__ = (UniqueConstraint("account_code", "account_name"),)
    account_code: Mapped[str] = mapped_column(String(80))
    account_name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(30))


class PayrollCost(Model):
    """Monthly cost to company (salary + employer costs) for one employee. Carries forward until the next figure."""
    __tablename__ = "payroll_costs"
    __table_args__ = (UniqueConstraint("employee_id", "month"),)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    month: Mapped[str] = mapped_column(String(7))
    ctc: Mapped[float] = mapped_column(Float)
    currency: Mapped[str] = mapped_column(String(3))
    source: Mapped[str] = mapped_column(String(20), default="upload")  # upload | zoho_people | mock


class ReportPack(Model):
    """Monthly C-suite pack (PDF + Excel) as generated and emailed."""
    __tablename__ = "report_packs"
    month: Mapped[str] = mapped_column(String(7), index=True)
    status: Mapped[str] = mapped_column(String(20))  # Sent | Generated | Failed
    recipients: Mapped[list] = mapped_column(JSON, default=list)
    detail: Mapped[str | None] = mapped_column(Text)
    pdf: Mapped[bytes | None] = mapped_column(LargeBinary)
    xlsx: Mapped[bytes | None] = mapped_column(LargeBinary)
    trigger: Mapped[str] = mapped_column(String(20), default="schedule")  # schedule | manual
