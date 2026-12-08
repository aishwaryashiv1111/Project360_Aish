from datetime import datetime

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..models import DEAL_STAGES, STAGE_PROBABILITY, Account, Activity, Deal, PmoIntake, Project, User
from . import events


def change_stage(db: Session, deal: Deal, stage: str, user: User | None) -> Deal:
    if stage not in DEAL_STAGES:
        raise HTTPException(400, f"Unknown stage {stage}")
    if stage == deal.stage:
        return deal
    if stage == "Closed-Won":  # BR-01
        missing = [f for f, v in {"account": deal.account_id, "amount": deal.amount, "currency": deal.currency,
                                   "account head": deal.account_head_id}.items() if not v]
        if missing:
            raise HTTPException(400, f"Cannot close as won: missing {', '.join(missing)}")
    old = deal.stage
    deal.stage = stage
    deal.probability = STAGE_PROBABILITY[stage]
    deal.closed_at = datetime.utcnow() if stage in ("Closed-Won", "Closed-Lost") else None
    db.add(Activity(deal_id=deal.id, kind="System", note=f"Stage changed {old} → {stage}", user_id=user.id if user else None))
    events.emit(db, "deal.stage_changed", {"deal_id": deal.id, "from": old, "to": stage})
    if stage == "Closed-Won":
        events.emit(db, "deal.closed_won", {"deal_id": deal.id, "account_id": deal.account_id,
                                            "amount": deal.amount, "currency": deal.currency})
    return deal


@events.on("deal.closed_won")
def create_handoff(db: Session, payload: dict):
    """BR-02: Closed-Won creates one PMO intake + project shell (idempotent)."""
    deal = db.get(Deal, payload["deal_id"])
    if db.query(PmoIntake).filter(PmoIntake.deal_id == deal.id).first():
        return
    account = db.get(Account, deal.account_id)
    project = Project(code=f"TMP-{deal.id}", name=deal.name, account_id=deal.account_id, deal_id=deal.id,
                      currency=deal.currency, entity_code=account.entity_code if account else "UK", service_line=deal.service_line)
    db.add(project)
    db.flush()
    project.code = f"P360-{datetime.utcnow():%Y}-{project.id:04d}"
    db.add(PmoIntake(deal_id=deal.id, project_id=project.id, status="New",
                     notes=f"Auto-created from Closed-Won deal '{deal.name}'."))
    db.add(Activity(deal_id=deal.id, kind="System", note=f"PMO intake raised; project {project.code} created"))
