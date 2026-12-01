"""Fraud and AML alerts, for reviewers and admins only.

Nothing here is reachable by a customer, and no customer-facing page, email or assistant answer mentions an
alert: telling a customer they are under suspicion is "tipping off", an offence in itself (kit FR05). Every
action is taken by a person, with a reason, and recorded. A suspicious transaction report needs two people: one
drafts it, and a different admin approves it (kit FR10).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import require_roles
from ..fraud import narrative, rules, service
from ..models import AlertAction, FraudAlert, Transaction, User
from ..services import audit

router = APIRouter(prefix="/api/fraud", tags=["fraud"])
investigator = require_roles("reviewer", "admin")
admin = require_roles("admin")
MIN_NOTE = 30


class ActIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: str = Field(pattern="^(close|escalate|draft_str|approve_str)$")
    note: str = Field(default="", max_length=2000)


def _txn(t: Transaction, cited: set) -> dict:
    return {"ref": t.ref, "ts": t.ts, "amount": t.amount, "direction": t.direction, "channel": t.channel,
            "counterparty": t.counterparty, "memo": t.memo, "device_new": t.device_new, "cited": t.ref in cited}


def _summary(a: FraudAlert, names: dict) -> dict:
    return {"id": a.id, "customer": names.get(a.user_id, "unknown"), "rule": a.rule, "title": a.title,
            "severity": a.severity, "score": a.score, "status": a.status, "created_at": a.created_at,
            "assigned_to": names.get(a.assigned_to), "assigned_to_id": a.assigned_to,
            "memo_warning": bool(a.findings)}


def _names(db):
    return {u.id: u.full_name for u in db.scalars(select(User)).all()}


def _get(db, aid) -> FraudAlert:
    a = db.get(FraudAlert, aid)
    if not a:
        raise HTTPException(404, "Alert not found")
    return a


@router.get("/alerts")
def alerts(status: str = "", user: User = Depends(investigator), db: Session = Depends(get_db)):
    stmt = select(FraudAlert).order_by(FraudAlert.score.desc(), FraudAlert.id)
    if status == "active":
        stmt = stmt.where(FraudAlert.status.in_(("open", "escalated", "str_drafted")))
    elif status:
        stmt = stmt.where(FraudAlert.status == status)
    names = _names(db)
    return [_summary(a, names) for a in db.scalars(stmt.limit(300)).all()]


@router.get("/stats")
def stats(user: User = Depends(investigator), db: Session = Depends(get_db)):
    rows = db.scalars(select(FraudAlert)).all()
    active = [a for a in rows if a.status in ("open", "escalated", "str_drafted")]
    return {"active": len(active), "by_severity": {s: sum(a.severity == s for a in active) for s in ("high", "medium", "low")},
            "closed": sum(a.status == "closed" for a in rows), "str_drafted": sum(a.status == "str_drafted" for a in rows),
            "str_approved": sum(a.status == "str_approved" for a in rows),
            "memo_warnings": sum(bool(a.findings) for a in active),
            "transactions": db.scalar(select(func.count()).select_from(Transaction)),
            "by_rule": {r: sum(a.rule == r for a in rows) for r in rules.DESCRIPTIONS}}


@router.get("/alerts/{aid}")
def detail(aid: int, user: User = Depends(investigator), db: Session = Depends(get_db)):
    a = _get(db, aid)
    names = _names(db)
    customer = db.get(User, a.user_id)
    cited = set(a.transaction_refs)
    cited_txns = db.scalars(select(Transaction).where(Transaction.ref.in_(cited))).all()
    recent = db.scalars(select(Transaction).where(Transaction.user_id == a.user_id)
                        .order_by(Transaction.ts.desc()).limit(40)).all()
    actions = db.scalars(select(AlertAction).where(AlertAction.alert_id == a.id).order_by(AlertAction.id)).all()
    return {**_summary(a, names), "facts": a.facts, "rule_description": rules.DESCRIPTIONS[a.rule],
            "customer_email": customer.email if customer else None,
            "narrative": a.narrative, "narrative_source": a.narrative_source, "findings": a.findings,
            "faithful": rules.recheck(a.rule, cited_txns),
            "cited": [_txn(t, cited) for t in sorted(cited_txns, key=lambda t: t.ts)],
            "recent": [_txn(t, cited) for t in recent],
            "str_draft": a.str_draft, "str_drafted_by": names.get(a.str_drafted_by),
            "str_drafted_by_id": a.str_drafted_by, "str_approved_by": names.get(a.str_approved_by),
            "actions": [{"who": names.get(x.user_id), "action": x.action, "note": x.note, "at": x.created_at}
                        for x in actions]}


@router.post("/alerts/{aid}/claim")
def claim(aid: int, user: User = Depends(investigator), db: Session = Depends(get_db)):
    a = _get(db, aid)
    if a.status in ("closed", "str_approved"):
        raise HTTPException(409, "This alert is finished.")
    if a.assigned_to and a.assigned_to != user.id:
        raise HTTPException(409, "Another investigator is working on this.")
    if a.user_id == user.id:
        raise HTTPException(403, "You can’t investigate an alert on your own account.")
    if a.assigned_to != user.id:
        a.assigned_to = user.id
        db.add(AlertAction(alert_id=a.id, user_id=user.id, action="claim"))
        db.commit()
        audit.record(db, user.id, "fraud_alert_claimed", {"alert_id": a.id})
    return {"id": a.id, "assigned_to_id": user.id}


@router.post("/alerts/{aid}/act")
def act(aid: int, body: ActIn, user: User = Depends(investigator), db: Session = Depends(get_db)):
    a = _get(db, aid)
    note = body.note.strip()
    if a.user_id == user.id:
        raise HTTPException(403, "You can’t act on an alert on your own account.")

    if body.action == "approve_str":
        if user.role != "admin":
            raise HTTPException(403, "Only an admin can approve a suspicious transaction report.")
        if a.status != "str_drafted":
            raise HTTPException(409, "There’s no drafted report to approve.")
        if a.str_drafted_by == user.id:
            raise HTTPException(403, "A different person must approve the report you drafted.")
        a.status, a.str_approved_by = "str_approved", user.id
    else:
        if a.status not in ("open", "escalated"):
            raise HTTPException(409, f"This alert is {a.status.replace('_', ' ')}, so it can’t be changed that way.")
        if a.assigned_to != user.id:
            raise HTTPException(409, "Take this alert before acting on it.")
        if body.action == "close":
            if len(note) < MIN_NOTE:
                raise HTTPException(422, f"Explain in at least {MIN_NOTE} characters why this isn’t suspicious.")
            a.status = "closed"
        elif body.action == "escalate":
            if len(note) < 10:
                raise HTTPException(422, "Say why you’re escalating it.")
            a.status = "escalated"
        else:  # draft_str
            customer = db.get(User, a.user_id)
            cited = db.scalars(select(Transaction).where(Transaction.ref.in_(a.transaction_refs))).all()
            a.str_draft = narrative.str_draft(a, customer, cited, user.full_name)
            a.status, a.str_drafted_by = "str_drafted", user.id
    db.add(AlertAction(alert_id=a.id, user_id=user.id, action=body.action, note=note))
    db.commit()
    audit.record(db, user.id, f"fraud_{body.action}", {"alert_id": a.id, "status": a.status})
    return {"id": a.id, "status": a.status}


@router.post("/scan")
def scan(user: User = Depends(admin), db: Session = Depends(get_db)):
    return service.scan_all(db, user.id)


@router.post("/evaluate")
def evaluate(user: User = Depends(require_roles("auditor", "admin")), db: Session = Depends(get_db)):
    from ..fraud import evaluate as fraud_eval
    r = fraud_eval.run()
    audit.record(db, user.id, "fraud_evaluation", {"passed": r["passed"], "total": r["total"]})
    return r
