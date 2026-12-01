"""Human oversight of credit decisions.

A decision reaches a person in two ways: the customer asks (their right under RBI FREE-AI and the kit's TRN-02),
or the model was close to its cutoff and the system routes it automatically. A borderline score is where a model
is least reliable and a wrong decline is most likely, so it is the cheapest place to spend reviewer time.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone

from ..models import Application, DecisionReview

# Declines scored within this distance of the cutoff go to a person automatically.
BORDERLINE_MARGIN = float(os.getenv("BORDERLINE_MARGIN", "0.05"))
# A review decided faster than this is counted as "fast" in the reviewer statistics.
FAST_REVIEW_SECONDS = float(os.getenv("FAST_REVIEW_SECONDS", "30"))
MIN_NOTE = 30


def now():
    return datetime.now(timezone.utc)


def aware(dt):
    """SQLite drops timezone info on read; treat stored times as UTC so subtraction works on both databases."""
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def is_borderline(decision: dict) -> bool:
    p, c = decision.get("probability"), decision.get("cutoff")
    return decision.get("outcome") == "declined" and p is not None and c is not None and p - c < BORDERLINE_MARGIN


def route_new_application(app: Application) -> None:
    app.final_outcome = app.outcome
    if is_borderline(app.decision):
        app.review_status, app.review_reason, app.review_requested_at = "pending", "borderline", now()


def route_on_evidence(app: Application) -> None:
    """Documents that disagree with the application, or that try to instruct the system, go to a person. This
    applies to approvals too: an approval based on an overstated income is exactly the risk documents catch."""
    ev = app.evidence or {}
    reason = "document_flagged" if ev.get("flagged") else ("document_mismatch" if ev.get("mismatch") else None)
    if reason:
        app.review_status, app.review_reason = "pending", reason
        app.review_requested_at = app.review_requested_at or now()


def overturned(outcome: str) -> str:
    return "approved" if outcome == "declined" else "declined"


def latest_review(db, app_id: int) -> DecisionReview | None:
    from sqlalchemy import select
    return db.scalars(select(DecisionReview).where(DecisionReview.application_id == app_id)
                      .order_by(DecisionReview.id.desc())).first()


def customer_view(db, app: Application) -> dict:
    """What the applicant is allowed to see about the review: outcome and the reviewer's note, not who."""
    r = latest_review(db, app.id) if app.review_status in ("upheld", "overturned") else None
    return {"id": app.id, "loan_amount": app.loan_amount, "tenure_months": app.tenure_months,
            "monthly_income": app.monthly_income, "existing_emi": app.existing_emi, "card_limit": app.card_limit,
            "card_balance": app.card_balance, "credit_history_months": app.credit_history_months,
            "num_late_payments_24m": app.num_late_payments_24m, "num_enquiries_6m": app.num_enquiries_6m,
            "outcome": app.outcome, "final_outcome": app.final_outcome or app.outcome,
            "review_status": app.review_status, "review_reason": app.review_reason,
            "review_requested_at": app.review_requested_at,
            "review": {"action": r.action, "outcome_after": r.outcome_after, "note": r.note,
                       "decided_at": r.created_at} if r else None,
            "evidence": app.evidence, "documents": documents_for(db, app.id),
            "decision": app.decision, "created_at": app.created_at}


def documents_for(db, app_id: int) -> list[dict]:
    from sqlalchemy import select
    from ..models import Document
    return [{"id": d.id, "kind": d.kind, "filename": d.filename, "status": d.status, "extracted": d.extracted,
             "findings": d.findings, "checks": d.checks, "method": d.method}
            for d in db.scalars(select(Document).where(Document.application_id == app_id)).all()]
