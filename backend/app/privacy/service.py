"""Consent, access, erasure and retention.

The hard part of erasure in a bank is that a customer can ask to be forgotten while the law makes the bank keep
some records for years. So an erasure here is a plan: some things go at once, the rest is locked away (no sign-in,
hidden from staff screens) and erased by `purge` on the day its retention period ends.

Fraud and AML records never appear in anything a customer sees: not in the export, not in the erasure plan. The
customer-facing plan reads the same whether or not an investigation is open, because transactions are kept for
five years either way. Only staff see an investigation hold (PMLA tipping-off rules; DPDP s11(2) and s17(1)(c)).
"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..models import (AlertAction, Application, AuditEvent, ChatLog, Consent, DataRequest, DecisionReview, Document,
                      FraudAlert, Grievance, PasswordReset, Transaction, User)
from .notice import CATEGORIES, KEEP_YEARS, LOG_DAYS, NOTICE_VERSION, PURPOSES, RESPONSE_DAYS

ACTIVE_ALERT = ("open", "escalated", "str_drafted")
ERASED = "[erased]"
# Events a customer's own export may show. An allow-list rather than a deny-list, so a new staff-side event can
# never leak into a customer's download by default.
CUSTOMER_EVENTS = {"register", "login", "login_google", "login_failed", "login_suspended", "password_reset",
                   "password_reset_requested", "decision", "review_requested", "chat", "grievance", "document_uploaded",
                   "document_deleted", "data_export", "consent_changed", "nominee_changed", "profile_corrected",
                   "data_request_created"}


def utcnow():
    return datetime.now(timezone.utc)


def _years(d: datetime, n: int) -> datetime:
    try:
        return d.replace(year=d.year + n)
    except ValueError:  # 29 February
        return d.replace(year=d.year + n, day=28)


# ---------------------------------------------------------------- consent

def consents(db: Session, user_id: int) -> dict:
    """Current state per purpose, with its history. A purpose never answered takes its default: off for consent,
    on for legitimate use (the customer can object)."""
    rows = db.scalars(select(Consent).where(Consent.user_id == user_id).order_by(Consent.id)).all()
    out = {}
    for key, p in PURPOSES.items():
        hist = [r for r in rows if r.purpose == key]
        out[key] = {**p, "granted": hist[-1].granted if hist else p["default"], "answered": bool(hist),
                    "history": [{"granted": r.granted, "at": r.created_at, "notice_version": r.notice_version}
                                for r in hist]}
    return out


def allowed(db: Session, user_id: int, purpose: str) -> bool:
    last = db.scalars(select(Consent).where(Consent.user_id == user_id, Consent.purpose == purpose)
                      .order_by(Consent.id.desc())).first()
    return last.granted if last else PURPOSES[purpose]["default"]


def set_consent(db: Session, user_id: int, purpose: str, granted: bool) -> None:
    if allowed(db, user_id, purpose) == granted and db.scalar(
            select(func.count()).select_from(Consent).where(Consent.user_id == user_id, Consent.purpose == purpose)):
        return  # no change, no new ledger row
    db.add(Consent(user_id=user_id, purpose=purpose, granted=granted, notice_version=NOTICE_VERSION))
    db.commit()


# ---------------------------------------------------------------- access (DPDP s11)

def export(db: Session, user: User) -> dict:
    from ..services.oversight import customer_view
    apps = db.scalars(select(Application).where(Application.user_id == user.id).order_by(Application.id)).all()
    chats = db.scalars(select(ChatLog).where(ChatLog.user_id == user.id).order_by(ChatLog.id)).all()
    griev = db.scalars(select(Grievance).where(Grievance.user_id == user.id).order_by(Grievance.id)).all()
    txns = db.scalars(select(Transaction).where(Transaction.user_id == user.id).order_by(Transaction.ts)).all()
    reqs = db.scalars(select(DataRequest).where(DataRequest.user_id == user.id).order_by(DataRequest.id)).all()
    events = db.scalars(select(AuditEvent).where(AuditEvent.user_id == user.id, AuditEvent.event.in_(CUSTOMER_EVENTS))
                        .order_by(AuditEvent.id)).all()
    return {
        "generated_at": utcnow(), "notice_version": NOTICE_VERSION,
        "profile": {"full_name": user.full_name, "email": user.email, "created_at": user.created_at,
                    "sign_in": ["password"] * bool(user.password_hash) + ["google"] * bool(user.google_sub),
                    "nominee": user.nominee},
        "choices": {k: {"granted": v["granted"], "history": v["history"]} for k, v in consents(db, user.id).items()},
        "applications": [customer_view(db, a) for a in apps],
        "assistant_questions": [{"asked_at": c.created_at, "question": c.question, "answer": c.answer,
                                 "sources": c.sources} for c in chats],
        "complaints_and_requests": [{"ref": g.ref, "kind": g.kind, "subject": g.subject, "description": g.description,
                                     "status": g.status, "reply": g.resolution, "raised_at": g.created_at}
                                    for g in griev],
        "transactions": [{"ref": t.ref, "at": t.ts, "amount": t.amount, "direction": t.direction,
                          "channel": t.channel, "counterparty": t.counterparty, "memo": t.memo} for t in txns],
        "data_requests": [request_view(r) for r in reqs],
        "activity": [{"at": e.ts, "event": e.event} for e in events],
    }


# ---------------------------------------------------------------- erasure (DPDP s12)

def contact_email(user: User) -> str:
    """Where to write to a customer, including one whose account is closed."""
    prefix = f"closed-{user.id}-"
    return user.email[len(prefix):] if user.erased_at and user.email.startswith(prefix) else user.email


def held(db: Session, user_id: int) -> bool:
    """An open investigation keeps everything, whatever the dates say. Staff-only."""
    return bool(db.scalar(select(func.count()).select_from(FraudAlert)
                          .where(FraudAlert.user_id == user_id, FraudAlert.status.in_(ACTIVE_ALERT))))


def _counts(db: Session, uid: int) -> dict:
    c = lambda m, *w: db.scalar(select(func.count()).select_from(m).where(m.user_id == uid, *w))
    return {"applications": c(Application), "documents": c(Document), "transactions": c(Transaction),
            "complaints": c(Grievance), "chat": c(ChatLog, ChatLog.question != ERASED), "consents": c(Consent),
            "logs": c(AuditEvent)}


def plan(db: Session, user: User, staff: bool = False) -> dict:
    """What erasure does to each category of this customer's data, with dates. For an account already closed it
    describes what is still kept."""
    closed = user.erased_at or utcnow()
    counts = _counts(db, user.id)
    last_txn = db.scalar(select(func.max(Transaction.ts)).where(Transaction.user_id == user.id))
    rows = []
    for c in CATEGORIES:
        n = counts.get(c["key"])
        if c["key"] == "nominee":
            n = int(bool(user.nominee))
        elif c["key"] in ("sign_in", "identity"):
            n = 1
        if c["keep"] == "now":
            action, until = "erase now", None
        elif c["keep"] == "closure":
            action, until = "keep", _years(closed, KEEP_YEARS)
        elif c["keep"] == "transaction":
            action, until = "keep", _years(last_txn, KEEP_YEARS) if last_txn else None
        else:
            action, until = "keep", closed + timedelta(days=LOG_DAYS)
        if n == 0:
            action, until = "nothing held", None
        rows.append({"key": c["key"], "what": c["what"], "count": n, "action": action, "until": until,
                     "basis": c["basis"],
                     "note": "Each one is kept 5 years from its own date; this is when the last one goes."
                             if c["keep"] == "transaction" and n else ""})
    out = {"closed_at": user.erased_at, "rows": rows}
    if staff:
        out["hold"] = held(db, user.id)
        out["hold_note"] = ("Investigation open: everything is kept until the case is closed, whatever the dates "
                            "below say (DPDP s17(1)(c), PMLA). Never mention this to the customer.") if out["hold"] else ""
    return out


def new_request(db: Session, user: User, kind: str, detail: str) -> DataRequest:
    now = utcnow()
    r = DataRequest(ref=f"DR-{secrets.randbelow(900000) + 100000}", user_id=user.id, kind=kind, detail=detail.strip(),
                    created_at=now, due_at=now + timedelta(days=RESPONSE_DAYS))
    db.add(r)
    db.commit()
    return r


def request_view(r: DataRequest) -> dict:
    return {"id": r.id, "ref": r.ref, "kind": r.kind, "detail": r.detail, "status": r.status,
            "resolution": r.resolution, "created_at": r.created_at, "due_at": r.due_at,
            "completed_at": r.completed_at,
            "kept": [x for x in (r.outcome or {}).get("rows", []) if x["action"] == "keep"]}


def carry_out_erasure(db: Session, user: User) -> dict:
    """Erase what can go now, lock away the rest. Returns the plan as carried out, which is stored on the request."""
    now = utcnow()
    for purpose in PURPOSES:
        if allowed(db, user.id, purpose) and PURPOSES[purpose]["basis"] == "consent":
            db.add(Consent(user_id=user.id, purpose=purpose, granted=False, notice_version=NOTICE_VERSION))
    chats = db.scalars(select(ChatLog).where(ChatLog.user_id == user.id, ChatLog.question != ERASED)).all()
    for c in chats:
        c.question, c.answer, c.sources = ERASED, ERASED, []
    db.execute(delete(PasswordReset).where(PasswordReset.user_id == user.id))
    user.password_hash = None
    user.google_sub = None
    user.nominee = None
    # The address is kept (identity record) but moved aside, so it no longer signs in or blocks the customer from
    # opening a new account with the same email later.
    user.email = f"closed-{user.id}-{user.email}"[:254]
    user.is_active = False
    user.session_epoch += 1
    user.erased_at = now
    db.commit()
    from fastapi.encoders import jsonable_encoder  # dates as ISO text, so the outcome can be stored as JSON
    return jsonable_encoder({**plan(db, user), "erased": {"chat_messages": len(chats), "sign_in": True}})


# ---------------------------------------------------------------- retention (run daily, or by hand)

def purge(db: Session, as_of: datetime | None = None, dry_run: bool = False) -> dict:
    """Erase what closed accounts no longer have to keep. `as_of` lets you see what a future date would erase."""
    from ..services import files
    as_of = as_of or utcnow()
    report = {"as_of": as_of, "closed_accounts": 0, "held": 0, "fully_erased": 0, "transactions": 0, "logs": 0,
              "dry_run": dry_run}
    for u in db.scalars(select(User).where(User.erased_at.is_not(None))).all():
        report["closed_accounts"] += 1
        if held(db, u.id):
            report["held"] += 1
            continue
        old_txn = select(Transaction.id).where(Transaction.user_id == u.id, Transaction.ts <= _years(as_of, -KEEP_YEARS))
        old_log = select(AuditEvent.id).where(AuditEvent.user_id == u.id, AuditEvent.ts <= as_of - timedelta(days=LOG_DAYS))
        report["transactions"] += len(db.execute(old_txn).all())
        report["logs"] += len(db.execute(old_log).all())
        due = _years(u.erased_at, KEEP_YEARS) <= as_of and u.full_name != "Erased customer"
        report["fully_erased"] += due
        if dry_run:
            continue
        db.execute(delete(Transaction).where(Transaction.id.in_(old_txn)))
        db.execute(delete(AuditEvent).where(AuditEvent.id.in_(old_log)))
        if due:
            app_ids = [a for (a,) in db.execute(select(Application.id).where(Application.user_id == u.id))]
            for d in db.scalars(select(Document).where(Document.user_id == u.id)).all():
                files.delete_file("documents", d.stored_name)
                db.delete(d)
            db.execute(delete(DecisionReview).where(DecisionReview.application_id.in_(app_ids)))
            db.execute(delete(Application).where(Application.id.in_(app_ids)))
            db.execute(delete(Grievance).where(Grievance.user_id == u.id))
            db.execute(delete(Consent).where(Consent.user_id == u.id))
            closed = [a for (a,) in db.execute(select(FraudAlert.id).where(FraudAlert.user_id == u.id))]
            db.execute(delete(AlertAction).where(AlertAction.alert_id.in_(closed)))
            db.execute(delete(FraudAlert).where(FraudAlert.id.in_(closed)))
            u.full_name, u.email = "Erased customer", f"erased-{u.id}@erased.invalid"
        db.commit()
    return report
