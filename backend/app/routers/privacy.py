"""Data rights for customers, and the queue staff work their requests from (DPDP Act 2023, s11 to s14)."""
from datetime import date
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import JSONResponse
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..deps import current_user, require_roles
from ..models import DataRequest, User
from ..privacy import notice, service
from ..services import audit, notify

router = APIRouter(prefix="/api/privacy", tags=["privacy"])
admin = require_roles("admin")


class ConsentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    granted: bool


class NomineeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=100)
    relationship: str = Field(min_length=2, max_length=40)
    email: str = Field(min_length=5, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ProfileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    full_name: str = Field(min_length=2, max_length=100)


class RequestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["correction", "erasure"]
    detail: str = Field(default="", max_length=2000)
    confirm: str = ""


class ResolveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str = Field(default="", max_length=2000)


# ---------------------------------------------------------------- customers

@router.get("")
def overview(user: User = Depends(current_user), db: Session = Depends(get_db)):
    reqs = db.scalars(select(DataRequest).where(DataRequest.user_id == user.id).order_by(DataRequest.id.desc())).all()
    return {"profile": {"full_name": user.full_name, "email": user.email}, "nominee": user.nominee,
            "notice_version": notice.NOTICE_VERSION, "categories": notice.CATEGORIES, "keep_years": notice.KEEP_YEARS,
            "choices": service.consents(db, user.id), "ai_available": bool(settings.anthropic_key),
            "shared_with": notice.SHARED_WITH, "rights": notice.RIGHTS, "excluded": notice.EXCLUDED,
            "response_days": notice.RESPONSE_DAYS, "requests": [service.request_view(r) for r in reqs],
            "erasure_open": any(r.kind == "erasure" and r.status == "received" for r in reqs)}


@router.get("/export")
def export(user: User = Depends(current_user), db: Session = Depends(get_db)):
    data = service.export(db, user)
    audit.record(db, user.id, "data_export", {"sections": [k for k, v in data.items() if isinstance(v, list)]})
    return JSONResponse(jsonable_encoder(data), headers={
        "Content-Disposition": f'attachment; filename="timber-my-data-{date.today():%Y-%m-%d}.json"'})


@router.put("/consents/{purpose}")
def consent(purpose: str, body: ConsentIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if purpose not in notice.PURPOSES:
        raise HTTPException(404, "No such choice")
    service.set_consent(db, user.id, purpose, body.granted)
    audit.record(db, user.id, "consent_changed", {"purpose": purpose, "granted": body.granted})
    return service.consents(db, user.id)[purpose]


@router.put("/nominee")
def set_nominee(body: NomineeIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    user.nominee = {"name": body.name.strip(), "relationship": body.relationship.strip(), "email": body.email.strip()}
    db.commit()
    audit.record(db, user.id, "nominee_changed", {"set": True})
    return user.nominee


@router.delete("/nominee")
def clear_nominee(user: User = Depends(current_user), db: Session = Depends(get_db)):
    user.nominee = None
    db.commit()
    audit.record(db, user.id, "nominee_changed", {"set": False})
    return {"ok": True}


@router.patch("/profile")
def correct_profile(body: ProfileIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    user.full_name = body.full_name.strip()
    db.commit()
    audit.record(db, user.id, "profile_corrected", {"field": "full_name"})
    return {"full_name": user.full_name}


@router.get("/erasure-preview")
def erasure_preview(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return service.plan(db, user)


@router.post("/requests", status_code=201)
def make_request(body: RequestIn, background: BackgroundTasks, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    if body.kind == "erasure":
        if user.role != "customer":
            raise HTTPException(400, "Staff accounts are closed by an admin, not through this form")
        if body.confirm != "ERASE":
            raise HTTPException(400, "Type ERASE to confirm")
        if db.scalar(select(DataRequest.id).where(DataRequest.user_id == user.id, DataRequest.kind == "erasure",
                                                  DataRequest.status == "received")):
            raise HTTPException(409, "You already have an erasure request in progress")
    elif len(body.detail.strip()) < 10:
        raise HTTPException(400, "Tell us what’s wrong and what it should say")
    r = service.new_request(db, user, body.kind, body.detail)
    audit.record(db, user.id, "data_request_created", {"ref": r.ref, "kind": r.kind})
    background.add_task(notify.data_request_received, r.id)
    return service.request_view(r)


# ---------------------------------------------------------------- staff

def _customer(db, uid):
    u = db.get(User, uid)
    return {"id": u.id, "full_name": u.full_name, "email": u.email, "closed": bool(u.erased_at)}


@router.get("/admin/requests")
def queue(status: str = "received", user: User = Depends(admin), db: Session = Depends(get_db)):
    q = select(DataRequest).order_by(DataRequest.due_at)
    if status:
        q = q.where(DataRequest.status == status)
    now = service.utcnow()
    return [{**service.request_view(r), "customer": _customer(db, r.user_id),
             "overdue": r.status == "received" and r.due_at < now} for r in db.scalars(q).all()]


@router.get("/admin/requests/{rid}")
def request_detail(rid: int, user: User = Depends(admin), db: Session = Depends(get_db)):
    r = db.get(DataRequest, rid) or _404()
    customer = db.get(User, r.user_id)
    return {**service.request_view(r), "customer": _customer(db, r.user_id), "outcome": r.outcome,
            "plan": service.plan(db, customer, staff=True) if r.kind == "erasure" else None,
            "handled_by": (db.get(User, r.handled_by).full_name if r.handled_by else None)}


def _404():
    raise HTTPException(404, "No such request")


def _check(r: DataRequest, user: User):
    if r.status != "received":
        raise HTTPException(409, "This request has already been dealt with")
    if r.user_id == user.id:
        raise HTTPException(403, "Someone else has to handle your own request")


@router.post("/admin/requests/{rid}/complete")
def complete(rid: int, body: ResolveIn, background: BackgroundTasks, user: User = Depends(admin),
             db: Session = Depends(get_db)):
    r = db.get(DataRequest, rid) or _404()
    _check(r, user)
    if r.kind == "correction" and len(body.note.strip()) < 10:
        raise HTTPException(400, "Say what you corrected, in at least 10 characters; the customer reads this")
    if r.kind == "erasure":
        r.outcome = service.carry_out_erasure(db, db.get(User, r.user_id))
        r.resolution = body.note.strip() or "Your account is closed. What we had to keep is listed below with dates."
    else:
        r.resolution = body.note.strip()
    r.status, r.handled_by, r.completed_at = "completed", user.id, service.utcnow()
    db.commit()
    audit.record(db, user.id, "data_request_completed", {"ref": r.ref, "kind": r.kind, "customer_id": r.user_id})
    background.add_task(notify.data_request_closed, r.id)
    return service.request_view(r)


@router.post("/admin/requests/{rid}/decline")
def decline(rid: int, body: ResolveIn, background: BackgroundTasks, user: User = Depends(admin),
            db: Session = Depends(get_db)):
    r = db.get(DataRequest, rid) or _404()
    _check(r, user)
    if len(body.note.strip()) < 20:
        raise HTTPException(400, "Explain why, in at least 20 characters; the customer reads this")
    r.status, r.resolution, r.handled_by, r.completed_at = "declined", body.note.strip(), user.id, service.utcnow()
    db.commit()
    audit.record(db, user.id, "data_request_declined", {"ref": r.ref, "kind": r.kind, "customer_id": r.user_id})
    background.add_task(notify.data_request_closed, r.id)
    return service.request_view(r)


@router.get("/admin/retention")
def retention(user: User = Depends(admin), db: Session = Depends(get_db)):
    return service.purge(db, dry_run=True)
