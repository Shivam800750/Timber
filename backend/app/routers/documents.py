import hashlib
import re
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_user
from ..models import Document, User
from ..services import audit, documents, files, llm, ratelimit

router = APIRouter(prefix="/api/documents", tags=["documents"])
STAFF = ("reviewer", "auditor", "admin")
KINDS = ("payslip", "bank_statement")
MESSAGES = {"unreadable": "We couldn’t read any text in this file.",
            "flagged": "This file contains hidden text or instructions, so a person will check it.",
            "incomplete": "We couldn’t find the main figure in this file.",
            "verified": None}


def out(d: Document, message: str | None = None, notes: list | None = None) -> dict:
    return {"id": d.id, "kind": d.kind, "filename": d.filename, "status": d.status, "pages": d.pages,
            "extracted": d.extracted, "findings": d.findings, "checks": d.checks, "method": d.method,
            "application_id": d.application_id, "created_at": d.created_at,
            "message": message or MESSAGES.get(d.status), "notes": notes or []}


def safe_name(name: str) -> str:
    base = Path(name or "document.pdf").name
    return (re.sub(r"[^A-Za-z0-9._ -]", "_", base)[:100] or "document.pdf")


@router.post("", status_code=201)
async def upload(kind: str = Form(...), file: UploadFile = File(...), user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    if kind not in KINDS:
        raise HTTPException(422, "Choose payslip or bank statement.")
    if not ratelimit.allow(f"upload:{user.id}", limit=10):
        raise HTTPException(429, "You’re uploading quickly. Please wait a minute.")
    data = await file.read(documents.MAX_BYTES + 1)
    try:
        result = documents.analyse(data, kind, llm.get_provider())
    except documents.DocumentError as e:
        audit.record(db, user.id, "document_rejected", {"kind": kind, "reason": str(e)[:120]})
        raise HTTPException(422, str(e))
    stored = f"{uuid.uuid4().hex}.pdf"
    files.save("documents", stored, data)
    d = Document(user_id=user.id, kind=kind, filename=safe_name(file.filename), stored_name=stored,
                 sha256=hashlib.sha256(data).hexdigest(), size_bytes=len(data), pages=result["pages"],
                 status=result["status"], extracted=result["extracted"], findings=result["findings"],
                 checks=result["checks"], method=result["method"])
    db.add(d)
    db.commit()
    audit.record(db, user.id, "document_uploaded", {"document_id": d.id, "kind": kind, "status": d.status,
                                                    "findings": len(d.findings), "method": d.method})
    return out(d, result["message"], result["notes"])


@router.get("")
def mine(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Document).where(Document.user_id == user.id).order_by(Document.id.desc())).all()
    return [out(d) for d in rows]


@router.get("/{doc_id}/file")
def file(doc_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    d = db.get(Document, doc_id)
    if not d or (d.user_id != user.id and user.role not in STAFF):
        raise HTTPException(404, "Document not found")
    if d.user_id != user.id:
        audit.record(db, user.id, "document_viewed", {"document_id": d.id, "owner": d.user_id})
    data = files.load("documents", d.stored_name)
    if data is None:
        raise HTTPException(404, "The file is no longer stored.")
    return Response(data, media_type="application/pdf", headers={
        "Content-Security-Policy": "sandbox", "Content-Disposition": f'inline; filename="{d.filename}"'})


@router.delete("/{doc_id}", status_code=204)
def remove(doc_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    d = db.get(Document, doc_id)
    if not d or d.user_id != user.id:
        raise HTTPException(404, "Document not found")
    if d.application_id:
        raise HTTPException(409, "This document is part of an application, so it has to be kept.")
    files.delete_file("documents", d.stored_name)
    db.delete(d)
    db.commit()
    audit.record(db, user.id, "document_deleted", {"document_id": doc_id})
