import secrets

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_user
from ..models import ChatLog, Grievance, User
from ..schemas import GrievanceIn, GrievanceOut
from ..services import audit, notify

router = APIRouter(prefix="/api/grievances", tags=["grievances"])
PREFIX = {"complaint": "CMP", "wrong_answer": "FLG", "callback": "CBK"}


@router.post("", response_model=GrievanceOut, status_code=201)
def create(body: GrievanceIn, background: BackgroundTasks, user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    if body.chat_log_id is not None:
        log = db.get(ChatLog, body.chat_log_id)
        if not log or log.user_id != user.id:
            raise HTTPException(404, "That conversation wasn’t found")
    ref = f"{PREFIX[body.kind]}-{secrets.randbelow(900000) + 100000}"
    g = Grievance(ref=ref, user_id=user.id, kind=body.kind, subject=body.subject.strip(), description=body.description.strip(), chat_log_id=body.chat_log_id)
    db.add(g)
    db.commit()
    audit.record(db, user.id, "grievance", {"ref": ref, "kind": body.kind, "chat_log_id": body.chat_log_id})
    background.add_task(notify.grievance_alert, g.id)  # sent after the response; a mail failure can't lose the complaint
    background.add_task(notify.complaint_received, g.id)
    return g


@router.get("", response_model=list[GrievanceOut])
def mine(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return db.scalars(select(Grievance).where(Grievance.user_id == user.id).order_by(Grievance.id.desc())).all()
