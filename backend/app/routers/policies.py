"""The policy library: admins upload approved policies and regulator circulars, check what was read, and
publish them for the assistant to answer from.

Lifecycle: draft (uploaded, checked, previewable, invisible to customers) -> live -> superseded or retired. A PDF
with hidden text is quarantined and can never be published. Published documents are never edited; a new version
is uploaded under the same code and replaces the old one when it goes live.
"""
import hashlib
import re
import uuid
from datetime import date, datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import require_roles
from ..models import PolicyChunk, PolicyDocument, User
from ..services import audit, documents, files, policies
from ..services.corpus import CURRENT

router = APIRouter(prefix="/api/policies", tags=["policies"])
admin = require_roles("admin")
staff = require_roles("auditor", "admin")
CODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9./_\- ]{1,39}$")


def out(d: PolicyDocument, db: Session, with_chunks: bool = False) -> dict:
    chunks = db.scalars(select(PolicyChunk).where(PolicyChunk.document_id == d.id).order_by(PolicyChunk.seq)).all() \
        if with_chunks else []
    count = len(chunks) if with_chunks else len(db.scalars(select(PolicyChunk.id).where(PolicyChunk.document_id == d.id)).all())
    r = {"id": d.id, "code": d.code, "title": d.title, "version": d.version, "effective": d.effective,
         "category": d.category, "supersedes": d.supersedes, "status": d.status, "filename": d.filename,
         "pages": d.pages, "findings": d.findings, "passages": count, "created_at": d.created_at,
         "published_at": d.published_at, "source": "uploaded"}
    if with_chunks:
        r["chunks"] = [{"page": c.page, "seq": c.seq, "text": c.text} for c in
                       sorted(chunks, key=lambda c: (c.page, c.seq))[:60]]
    return r


@router.get("")
def library(user: User = Depends(staff), db: Session = Depends(get_db)):
    uploaded = db.scalars(select(PolicyDocument).order_by(PolicyDocument.id.desc())).all()
    live = [d for d in uploaded if d.status == "live"]
    replaced_by = {}
    for d in live:
        for code in filter(None, {d.supersedes, d.code}):
            replaced_by[code] = f"{d.code} v{d.version}"
    builtin = [{"code": b.id, "title": b.title, "version": b.version, "effective": b.effective, "category": "policy",
                "status": "superseded" if b.id in replaced_by else "live", "replaced_by": replaced_by.get(b.id),
                "source": "built-in sample", "passages": 1} for b in CURRENT]
    return {"uploaded": [out(d, db) for d in uploaded], "builtin": builtin}


@router.post("", status_code=201)
async def upload(code: str = Form(...), title: str = Form(...), version: str = Form(...), effective: str = Form(...),
                 category: str = Form("policy"), supersedes: str = Form(""), file: UploadFile = File(...),
                 user: User = Depends(admin), db: Session = Depends(get_db)):
    code, title, version, supersedes = code.strip(), title.strip(), version.strip(), supersedes.strip() or None
    if not CODE.match(code):
        raise HTTPException(422, "Use a short code of letters, numbers and . / - _, for example RBI/2025-26/45.")
    if not 3 <= len(title) <= 200 or not 1 <= len(version) <= 20:
        raise HTTPException(422, "Give a title (3 to 200 characters) and a version (up to 20).")
    if category not in ("policy", "circular"):
        raise HTTPException(422, "Category must be policy or circular.")
    try:
        date.fromisoformat(effective)
    except ValueError:
        raise HTTPException(422, "Effective date must look like 2026-04-01.")
    if supersedes and not CODE.match(supersedes):
        raise HTTPException(422, "The code this replaces doesn’t look valid.")

    data = await file.read(policies.MAX_BYTES + 1)
    try:
        result = policies.analyse(data)
    except documents.DocumentError as e:
        raise HTTPException(422, str(e).replace("employer’s or bank’s", "regulator’s or bank’s"))
    if not result["chunks"] and not result["quarantine"]:
        raise HTTPException(422, "No passages could be made from this PDF.")
    stored = f"{uuid.uuid4().hex}.pdf"
    files.save("policies", stored, data)
    d = PolicyDocument(code=code, title=title, version=version, effective=effective, category=category,
                       supersedes=supersedes, status="quarantined" if result["quarantine"] else "draft",
                       filename=Path(file.filename or "policy.pdf").name[:120], stored_name=stored,
                       sha256=hashlib.sha256(data).hexdigest(), pages=result["pages"], findings=result["findings"],
                       uploaded_by=user.id)
    db.add(d)
    db.flush()
    for page, seq, text in result["chunks"]:
        db.add(PolicyChunk(document_id=d.id, page=page, seq=seq, text=text))
    db.commit()
    audit.record(db, user.id, "policy_uploaded", {"policy_id": d.id, "code": code, "version": version,
                                                  "status": d.status, "passages": len(result["chunks"])})
    return out(d, db, with_chunks=True)


@router.get("/{pid}")
def detail(pid: int, user: User = Depends(staff), db: Session = Depends(get_db)):
    d = db.get(PolicyDocument, pid)
    if not d:
        raise HTTPException(404, "Policy not found")
    return out(d, db, with_chunks=True)


@router.post("/{pid}/publish")
def publish(pid: int, user: User = Depends(admin), db: Session = Depends(get_db)):
    d = db.get(PolicyDocument, pid)
    if not d:
        raise HTTPException(404, "Policy not found")
    if d.status == "quarantined":
        raise HTTPException(409, "This PDF contains hidden text, so it can’t be published. Upload a clean copy.")
    if d.status != "draft":
        raise HTTPException(409, f"Only drafts can be published; this one is {d.status}.")
    replaced = []
    for old in db.scalars(select(PolicyDocument).where(PolicyDocument.status == "live")).all():
        if old.code in {d.code, d.supersedes}:
            old.status = "superseded"
            replaced.append(f"{old.code} v{old.version}")
    d.status, d.published_by, d.published_at = "live", user.id, datetime.now(timezone.utc)
    db.commit()
    audit.record(db, user.id, "policy_published", {"policy_id": d.id, "code": d.code, "version": d.version,
                                                   "replaced": replaced, "supersedes": d.supersedes})
    return out(d, db)


@router.post("/{pid}/retire")
def retire(pid: int, user: User = Depends(admin), db: Session = Depends(get_db)):
    d = db.get(PolicyDocument, pid)
    if not d or d.status != "live":
        raise HTTPException(409, "Only a live policy can be retired.")
    d.status = "retired"
    db.commit()
    audit.record(db, user.id, "policy_retired", {"policy_id": d.id, "code": d.code, "version": d.version})
    return out(d, db)


@router.delete("/{pid}", status_code=204)
def delete(pid: int, user: User = Depends(admin), db: Session = Depends(get_db)):
    d = db.get(PolicyDocument, pid)
    if not d:
        raise HTTPException(404, "Policy not found")
    if d.status not in ("draft", "quarantined"):
        raise HTTPException(409, "A policy that has been published is kept for the record. Retire it instead.")
    for c in db.scalars(select(PolicyChunk).where(PolicyChunk.document_id == d.id)).all():
        db.delete(c)
    files.delete_file("policies", d.stored_name)
    db.delete(d)
    db.commit()
    audit.record(db, user.id, "policy_deleted", {"policy_id": pid, "code": d.code})


@router.get("/{pid}/file")
def file(pid: int, user: User = Depends(staff), db: Session = Depends(get_db)):
    d = db.get(PolicyDocument, pid)
    data = files.load("policies", d.stored_name) if d else None
    if data is None:
        raise HTTPException(404, "Policy file not found")
    return Response(data, media_type="application/pdf", headers={
        "Content-Security-Policy": "sandbox", "Content-Disposition": f'inline; filename="{d.filename}"'})
