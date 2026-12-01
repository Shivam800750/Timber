from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_user
from ..models import Application, Document, User
from ..schemas import ApplicationIn, ApplicationOut
from ..services import audit, decision, documents, notify, oversight

router = APIRouter(prefix="/api/applications", tags=["applications"])


def _own(db: Session, app_id: int, user: User) -> Application:
    app = db.get(Application, app_id)
    if not app or app.user_id != user.id:  # same answer for "missing" and "not yours"
        raise HTTPException(404, "Application not found")
    return app


@router.post("", response_model=ApplicationOut, status_code=201)
def create(body: ApplicationIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    data = body.model_dump()
    doc_ids = data.pop("document_ids")
    docs = []
    for did in dict.fromkeys(doc_ids):
        doc = db.get(Document, did)
        if not doc or doc.user_id != user.id:
            raise HTTPException(404, "One of the documents wasn’t found.")
        if doc.application_id:
            raise HTTPException(409, "One of the documents is already part of another application.")
        if doc.status == "unreadable":
            raise HTTPException(422, f"We couldn’t read {doc.filename}. Remove it or upload a different copy.")
        docs.append(doc)
    d = decision.decide(data)
    app = Application(user_id=user.id, outcome=d["outcome"], decision=d, **data)
    oversight.route_new_application(app)
    if docs:
        app.evidence = documents.cross_check(data["monthly_income"], data["existing_emi"], docs)
        oversight.route_on_evidence(app)
    db.add(app)
    db.flush()
    for doc in docs:
        doc.application_id = app.id
    db.commit()
    audit.record(db, user.id, "decision", {"application_id": app.id, "outcome": d["outcome"],
                                           "model_version": d["model_version"],
                                           "reason_keys": [r["key"] for r in d["reasons"]],
                                           "routed_to_review": app.review_status == "pending",
                                           "review_reason": app.review_reason, "documents": [x.id for x in docs]})
    return oversight.customer_view(db, app)


@router.get("", response_model=list[ApplicationOut])
def mine(user: User = Depends(current_user), db: Session = Depends(get_db)):
    apps = db.scalars(select(Application).where(Application.user_id == user.id).order_by(Application.id.desc())).all()
    return [oversight.customer_view(db, a) for a in apps]


@router.get("/{app_id}", response_model=ApplicationOut)
def one(app_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return oversight.customer_view(db, _own(db, app_id, user))


@router.get("/{app_id}/explain")
def explain(app_id: int, lang: str = "hi", user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The decision in another language, rendered from the stored record. `ok` is false when the Hindi failed the
    parity check, and then the page keeps showing English."""
    if lang != "hi":
        raise HTTPException(400, "Only Hindi is available besides English")
    from ..services import hindi
    from ..services.assistant import APP_FIELDS
    app = _own(db, app_id, user)
    out = hindi.render(app.decision, {c: getattr(app, c) for c in APP_FIELDS})
    if not out["ok"]:
        audit.record(db, user.id, "translation_parity_failed", {"application_id": app.id, "problems": out["problems"]})
        out.update(reasons=[], fixes=[], letter="")
    return {**out, "review_note": hindi.REVIEW_NOTE}


@router.post("/{app_id}/request-review", response_model=ApplicationOut)
def request_review(app_id: int, background: BackgroundTasks, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    """The customer's right to have a person look at an automated decline."""
    app = _own(db, app_id, user)
    if app.outcome != "declined":
        raise HTTPException(400, "Only a declined application can be sent for review.")
    if app.review_status == "pending":
        raise HTTPException(409, "A person is already reviewing this application.")
    if app.review_status in ("upheld", "overturned"):
        raise HTTPException(409, "This application has already been reviewed by a person.")
    app.review_status, app.review_reason, app.review_requested_at = "pending", "customer_request", oversight.now()
    db.commit()
    audit.record(db, user.id, "review_requested", {"application_id": app.id})
    background.add_task(notify.review_alert, app.id)
    return oversight.customer_view(db, app)
