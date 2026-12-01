"""Admin console.

Two rules shape every endpoint here. Nothing that an audit trail depends on is deletable: a user is suspended
rather than removed, because deleting one would orphan the decisions and chat logs that the kit requires to be
reconstructable (LOG-02, LOG-03). And every change is written to the audit trail with the admin who made it.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import require_roles
from ..models import Application, AuditEvent, ChatLog, Grievance, User
from ..services import audit, notify

router = APIRouter(prefix="/api/admin", tags=["admin"])
admin = require_roles("admin")
ROLES = ("customer", "reviewer", "auditor", "admin")
STATUSES = ("open", "in_progress", "resolved", "closed")


class RoleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: str = Field(pattern="^(customer|reviewer|auditor|admin)$")


class ActiveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    is_active: bool


class GrievanceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str = Field(pattern="^(open|in_progress|resolved|closed)$")
    resolution: str = Field(default="", max_length=2000)


def _user_row(db: Session, u: User) -> dict:
    if u.erased_at:  # closed on an erasure request: kept only because the law says so, so not on show
        return {"id": u.id, "email": "restricted", "full_name": "Closed account", "role": u.role, "is_active": False,
                "sign_in": "none", "created_at": u.created_at, "closed_at": u.erased_at, "applications": 0,
                "questions": 0, "open_grievances": 0}
    return {"id": u.id, "email": u.email, "full_name": u.full_name, "role": u.role, "is_active": u.is_active,
            "sign_in": "google" if u.google_sub and not u.password_hash else
                       ("google + password" if u.google_sub else "password"),
            "created_at": u.created_at,
            "applications": db.scalar(select(func.count()).select_from(Application).where(Application.user_id == u.id)),
            "questions": db.scalar(select(func.count()).select_from(ChatLog).where(ChatLog.user_id == u.id)),
            "open_grievances": db.scalar(select(func.count()).select_from(Grievance)
                                         .where(Grievance.user_id == u.id, Grievance.status.in_(("open", "in_progress"))))}


@router.get("/overview")
def overview(user: User = Depends(admin), db: Session = Depends(get_db)):
    since = datetime.now(timezone.utc) - timedelta(days=7)
    count = lambda model, *w: db.scalar(select(func.count()).select_from(model).where(*w)) if w else \
        db.scalar(select(func.count()).select_from(model))
    from ..monitoring.drift import SIMULATED
    from ..fraud.simulate import DOMAIN
    # Demo accounts aren't people, so they aren't counted as people.
    real = (User.email != SIMULATED) & ~User.email.like(f"%@{DOMAIN}")
    return {
        "users": {"total": count(User, real), "suspended": count(User, User.is_active.is_(False), real),
                  "by_role": {r: count(User, User.role == r, real) for r in ROLES}},
        "applications": {"total": count(Application),
                         "declined": count(Application, Application.outcome == "declined"),
                         "last_7_days": count(Application, Application.created_at >= since)},
        "assistant": {"answers": count(ChatLog), "withheld": count(ChatLog, ChatLog.withheld.is_(True))},
        "grievances": {s: count(Grievance, Grievance.status == s) for s in STATUSES},
    }


@router.get("/users")
def users(q: str = "", limit: int = 100, user: User = Depends(admin), db: Session = Depends(get_db)):
    stmt = select(User).order_by(User.id.desc()).limit(min(limit, 500))
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(func.lower(User.email).like(like) | func.lower(User.full_name).like(like))
    return [_user_row(db, u) for u in db.scalars(stmt).all()]


@router.patch("/users/{user_id}/role")
def set_role(user_id: int, body: RoleIn, user: User = Depends(admin), db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(404, "User not found")
    if target.id == user.id:
        # Without this an admin can lock every admin out of the console by demoting themselves.
        raise HTTPException(400, "You can’t change your own role. Ask another admin.")
    if target.erased_at:
        raise HTTPException(409, "This account was closed on the customer’s erasure request")
    before, target.role = target.role, body.role
    db.commit()
    audit.record(db, user.id, "admin_role_change", {"target_user": target.id, "from": before, "to": body.role})
    return _user_row(db, target)


@router.patch("/users/{user_id}/active")
def set_active(user_id: int, body: ActiveIn, user: User = Depends(admin), db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(404, "User not found")
    if target.id == user.id:
        raise HTTPException(400, "You can’t suspend your own account.")
    if target.erased_at:
        raise HTTPException(409, "This account was closed on the customer’s erasure request and can’t be reopened")
    target.is_active = body.is_active
    db.commit()
    audit.record(db, user.id, "admin_suspend" if not body.is_active else "admin_reinstate",
                 {"target_user": target.id})
    return _user_row(db, target)


@router.get("/users/{user_id}")
def user_detail(user_id: int, user: User = Depends(admin), db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(404, "User not found")
    if target.erased_at:
        return {"user": _user_row(db, target), "applications": [], "questions": []}
    apps = db.scalars(select(Application).where(Application.user_id == user_id)
                      .order_by(Application.id.desc()).limit(20)).all()
    chats = db.scalars(select(ChatLog).where(ChatLog.user_id == user_id)
                       .order_by(ChatLog.id.desc()).limit(20)).all()
    return {
        "user": _user_row(db, target),
        "applications": [{"id": a.id, "amount": a.loan_amount, "tenure": a.tenure_months, "outcome": a.outcome,
                          "engine": a.decision.get("engine"), "at": a.created_at,
                          "reasons": [r["label"] for r in a.decision.get("reasons", [])]} for a in apps],
        "questions": [{"id": c.id, "at": c.created_at, "question": c.question, "route": c.route,
                       "withheld": c.withheld} for c in chats],
    }


@router.get("/grievances")
def grievances(status: str = "", user: User = Depends(admin), db: Session = Depends(get_db)):
    stmt = select(Grievance).order_by(Grievance.id.desc()).limit(200)
    if status:
        stmt = stmt.where(Grievance.status == status)
    rows = db.scalars(stmt).all()
    emails = {u.id: u.email for u in db.scalars(select(User)).all()}
    return [{"id": g.id, "ref": g.ref, "kind": g.kind, "subject": g.subject, "description": g.description,
             "status": g.status, "resolution": g.resolution, "chat_log_id": g.chat_log_id,
             "customer": emails.get(g.user_id, "unknown"), "created_at": g.created_at} for g in rows]


@router.patch("/grievances/{gid}")
def update_grievance(gid: int, body: GrievanceUpdate, background: BackgroundTasks, user: User = Depends(admin),
                     db: Session = Depends(get_db)):
    g = db.get(Grievance, gid)
    if not g:
        raise HTTPException(404, "Request not found")
    if body.status in ("resolved", "closed") and not body.resolution.strip():
        raise HTTPException(400, "Write what was done before resolving or closing this.")
    g.status, g.resolution, g.resolved_by = body.status, body.resolution.strip() or None, user.id
    db.commit()
    audit.record(db, user.id, "admin_grievance_update", {"ref": g.ref, "status": g.status})
    if g.status in ("resolved", "closed"):
        background.add_task(notify.request_closed, g.id)
    return {"id": g.id, "ref": g.ref, "status": g.status, "resolution": g.resolution}


@router.get("/audit-trail")
def audit_trail(event: str = "", limit: int = 200, user: User = Depends(admin), db: Session = Depends(get_db)):
    stmt = select(AuditEvent).order_by(AuditEvent.id.desc()).limit(min(limit, 1000))
    if event:
        stmt = stmt.where(AuditEvent.event == event)
    rows = db.scalars(stmt).all()
    return {"events": [{"id": e.id, "at": e.ts, "user_id": e.user_id, "event": e.event, "detail": e.detail}
                       for e in rows],
            "kinds": sorted({e.event for e in db.scalars(select(AuditEvent)).all()})}


@router.get("/notifications")
def notification_settings(user: User = Depends(admin)):
    """Where staff alerts go. Read-only here: addresses and passwords live in .env, not in the database."""
    return notify.status()


@router.post("/notifications/test")
def notification_test(user: User = Depends(admin), db: Session = Depends(get_db)):
    """Send a test email now and report exactly what happened, so a bad password shows up here rather than
    the first time a real complaint arrives."""
    result = notify.send("[Timber] Test alert",
                         f"This is a test alert sent by {user.full_name} from the Timber admin console.\n\n"
                         "If you can read this, complaint alerts will reach this inbox.")
    audit.record(db, user.id, "notification_test", {"mode": result["mode"], "delivered": result["delivered"],
                                                    "error": result["error"]})
    return {**result, "recipients": notify.recipients()}
