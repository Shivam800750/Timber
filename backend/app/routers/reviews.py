"""The reviewer queue: a person sees a decision, the model's reasons, and the applicant's data, and either
upholds it or overturns it with a written reason the customer will read.

Guards, each with a test:
  - only reviewers and admins can work the queue
  - a reviewer must claim a case before deciding it, so two people never decide the same one
  - nobody can review their own application
  - every decision needs a note of at least MIN_NOTE characters
  - reviews are append-only and every one is in the audit trail
"""
from __future__ import annotations

import statistics

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import require_roles
from ..models import Application, DecisionReview, User
from ..services import audit, notify, oversight

router = APIRouter(prefix="/api/reviews", tags=["reviews"])
reviewer = require_roles("reviewer", "admin")


class DecideIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: str = Field(pattern="^(uphold|overturn)$")
    note: str = Field(min_length=oversight.MIN_NOTE, max_length=2000)


def _case(db: Session, app_id: int) -> Application:
    app = db.get(Application, app_id)
    if not app:
        raise HTTPException(404, "Application not found")
    return app


def _summary(app: Application, names: dict) -> dict:
    d = app.decision
    return {"id": app.id, "amount": app.loan_amount, "tenure": app.tenure_months, "outcome": app.outcome,
            "probability": d.get("probability"), "cutoff": d.get("cutoff"), "engine": d.get("engine"),
            "reason": app.review_reason, "requested_at": app.review_requested_at,
            "claimed_by": names.get(app.review_claimed_by), "claimed_by_id": app.review_claimed_by,
            "status": app.review_status}


@router.get("/queue")
def queue(user: User = Depends(reviewer), db: Session = Depends(get_db)):
    rows = db.scalars(select(Application).where(Application.review_status == "pending")
                      .order_by(Application.review_requested_at)).all()
    names = {u.id: u.full_name for u in db.scalars(select(User)).all()}
    # Customer requests first (someone is waiting on an answer), then oldest first.
    rows.sort(key=lambda a: (a.review_reason != "customer_request", oversight.aware(a.review_requested_at)))
    return [_summary(a, names) for a in rows]


@router.get("/history")
def history(user: User = Depends(reviewer), db: Session = Depends(get_db)):
    rows = db.scalars(select(DecisionReview).order_by(DecisionReview.id.desc()).limit(50)).all()
    names = {u.id: u.full_name for u in db.scalars(select(User)).all()}
    return [{"id": r.id, "application_id": r.application_id, "reviewer": names.get(r.reviewer_id),
             "action": r.action, "outcome_before": r.outcome_before, "outcome_after": r.outcome_after,
             "note": r.note, "seconds_spent": r.seconds_spent, "at": r.created_at} for r in rows]


@router.get("/stats")
def stats(user: User = Depends(reviewer), db: Session = Depends(get_db)):
    """Override monitoring (kit HUM-03): too few overturns at speed suggests rubber-stamping; too many suggests
    the model is failing. Both are signals to investigate, not verdicts."""
    reviews = db.scalars(select(DecisionReview)).all()
    names = {u.id: u.full_name for u in db.scalars(select(User)).all()}
    pending = db.scalars(select(Application).where(Application.review_status == "pending")).all()
    oldest = min((oversight.aware(a.review_requested_at) for a in pending if a.review_requested_at), default=None)

    by = {}
    for r in reviews:
        by.setdefault(r.reviewer_id, []).append(r)
    people, flags = [], []
    for rid, rs in by.items():
        secs = [r.seconds_spent for r in rs if r.seconds_spent is not None]
        over = sum(r.action == "overturn" for r in rs)
        fast = sum(1 for s in secs if s < oversight.FAST_REVIEW_SECONDS)
        row = {"reviewer": names.get(rid, f"user {rid}"), "reviews": len(rs),
               "overturn_rate": round(over / len(rs), 4),
               "median_seconds": round(statistics.median(secs), 1) if secs else None, "fast_reviews": fast}
        people.append(row)
        if len(rs) >= 5 and over == 0 and fast / len(rs) > 0.5:
            flags.append(f"{row['reviewer']} has upheld all {len(rs)} decisions, most in under "
                         f"{oversight.FAST_REVIEW_SECONDS:.0f} seconds. Check for rubber-stamping.")

    total = len(reviews)
    rate = sum(r.action == "overturn" for r in reviews) / total if total else 0.0
    if total >= 10 and rate > 0.3:
        flags.append(f"Reviewers overturned {rate:.0%} of reviewed decisions. The model may be declining "
                     f"applications it shouldn't; consider recalibrating or retraining.")
    return {"pending": len(pending),
            "pending_customer_requests": sum(a.review_reason == "customer_request" for a in pending),
            "oldest_pending": oldest, "reviewed": total, "overturn_rate": round(rate, 4),
            "borderline_margin": oversight.BORDERLINE_MARGIN,
            "fast_review_seconds": oversight.FAST_REVIEW_SECONDS, "by_reviewer": people, "flags": flags}


@router.get("/{app_id}")
def case(app_id: int, user: User = Depends(reviewer), db: Session = Depends(get_db)):
    app = _case(db, app_id)
    names = {u.id: u.full_name for u in db.scalars(select(User)).all()}
    prior = db.scalars(select(DecisionReview).where(DecisionReview.application_id == app_id)
                       .order_by(DecisionReview.id)).all()
    return {**_summary(app, names),
            "own_application": app.user_id == user.id,
            "applicant": {k: getattr(app, k) for k in (
                "loan_amount", "tenure_months", "monthly_income", "existing_emi", "card_limit", "card_balance",
                "credit_history_months", "num_late_payments_24m", "num_enquiries_6m")},
            "decision": app.decision,
            "evidence": app.evidence,
            "documents": oversight.documents_for(db, app.id),
            "reviews": [{"action": r.action, "note": r.note, "reviewer": names.get(r.reviewer_id),
                         "at": r.created_at} for r in prior]}


@router.post("/{app_id}/claim")
def claim(app_id: int, user: User = Depends(reviewer), db: Session = Depends(get_db)):
    app = _case(db, app_id)
    if app.user_id == user.id:
        raise HTTPException(403, "You can’t review your own application.")
    if app.review_status != "pending":
        raise HTTPException(409, "This application isn’t waiting for review.")
    if app.review_claimed_by and app.review_claimed_by != user.id:
        raise HTTPException(409, "Another reviewer is already working on this.")
    if app.review_claimed_by != user.id:
        app.review_claimed_by, app.review_claimed_at = user.id, oversight.now()
        db.commit()
        audit.record(db, user.id, "review_claimed", {"application_id": app.id})
    return {"id": app.id, "claimed_by_id": user.id}


@router.post("/{app_id}/release")
def release(app_id: int, user: User = Depends(reviewer), db: Session = Depends(get_db)):
    app = _case(db, app_id)
    if app.review_claimed_by != user.id:
        raise HTTPException(409, "You haven’t claimed this application.")
    app.review_claimed_by = app.review_claimed_at = None
    db.commit()
    audit.record(db, user.id, "review_released", {"application_id": app.id})
    return {"id": app.id}


@router.post("/{app_id}/decide")
def decide(app_id: int, body: DecideIn, background: BackgroundTasks, user: User = Depends(reviewer),
           db: Session = Depends(get_db)):
    app = _case(db, app_id)
    if app.user_id == user.id:
        raise HTTPException(403, "You can’t review your own application.")
    if app.review_status != "pending":
        raise HTTPException(409, "This application isn’t waiting for review.")
    if app.review_claimed_by != user.id:
        raise HTTPException(409, "Claim this application before deciding it.")
    note = body.note.strip()
    if len(note) < oversight.MIN_NOTE:
        raise HTTPException(422, f"Write at least {oversight.MIN_NOTE} characters explaining the decision.")

    before = app.final_outcome or app.outcome
    after = oversight.overturned(before) if body.action == "overturn" else before
    started = oversight.aware(app.review_claimed_at)
    spent = (oversight.now() - started).total_seconds() if started else None
    db.add(DecisionReview(application_id=app.id, reviewer_id=user.id, action=body.action, outcome_before=before,
                          outcome_after=after, note=note, model_probability=app.decision.get("probability"),
                          seconds_spent=spent))
    app.final_outcome = after
    app.review_status = "overturned" if body.action == "overturn" else "upheld"
    app.review_claimed_by = app.review_claimed_at = None
    db.commit()
    audit.record(db, user.id, "review_decided", {"application_id": app.id, "action": body.action,
                                                 "outcome_before": before, "outcome_after": after,
                                                 "seconds_spent": round(spent, 1) if spent is not None else None})
    background.add_task(notify.review_decided, app.id)
    return {"id": app.id, "status": app.review_status, "final_outcome": after}
