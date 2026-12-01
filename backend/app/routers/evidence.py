"""One-click audit evidence pack: generate, list, download, and check a copy is genuine and unaltered."""
import hashlib

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import require_roles
from ..evidence.collect import collect
from ..evidence.pdf import render
from ..models import EvidencePack, User
from ..services import audit, ratelimit

router = APIRouter(prefix="/api/evidence", tags=["evidence"])
staff = require_roles("auditor", "admin")
MAX_CHECK_BYTES = 10 * 1024 * 1024


def _row(p: EvidencePack, names: dict) -> dict:
    return {"id": p.id, "created_at": p.created_at, "created_by": names.get(p.created_by, "unknown"),
            "sha256": p.sha256, "size": len(p.pdf), "summary": p.summary,
            "intact": hashlib.sha256(p.pdf).hexdigest() == p.sha256}


@router.post("/packs", status_code=201)
def generate(user: User = Depends(staff), db: Session = Depends(get_db)):
    if not ratelimit.allow(f"evidence:{user.id}", limit=3):
        raise HTTPException(429, "A pack takes a few seconds of work; please wait a minute before the next one")
    data = collect(db, user)
    pack = EvidencePack(created_by=user.id, sha256="", summary={}, pdf=b"")
    db.add(pack)
    db.flush()  # the id is printed in the PDF, so it's needed before rendering
    pdf = render(data, pack.id)
    c = data["controls"]
    pack.pdf, pack.sha256 = pdf, hashlib.sha256(pdf).hexdigest()
    pack.summary = {"controls_met": sum(x["status"] == "Met" for x in c), "controls": len(c),
                    "attention": [f"{x['control']} ({x['status'].lower()})" for x in c if x["status"] != "Met"],
                    "evidence_fingerprint": data["fingerprint"]}
    db.commit()
    audit.record(db, user.id, "evidence_pack_generated", {"pack_id": pack.id, "sha256": pack.sha256})
    return _row(pack, {user.id: user.full_name})


@router.get("/packs")
def packs(user: User = Depends(staff), db: Session = Depends(get_db)):
    names = {u.id: u.full_name for u in db.scalars(select(User).where(User.role.in_(("auditor", "admin")))).all()}
    return [_row(p, names) for p in db.scalars(select(EvidencePack).order_by(EvidencePack.id.desc()).limit(50)).all()]


@router.get("/packs/{pid}/pdf")
def download(pid: int, user: User = Depends(staff), db: Session = Depends(get_db)):
    p = db.get(EvidencePack, pid)
    if not p:
        raise HTTPException(404, "No such pack")
    audit.record(db, user.id, "evidence_pack_downloaded", {"pack_id": p.id})
    return Response(p.pdf, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="timber-evidence-pack-{p.id}-{p.created_at:%Y-%m-%d}.pdf"'})


@router.post("/check")
async def check(file: UploadFile, user: User = Depends(staff), db: Session = Depends(get_db)):
    """Is this PDF one the system produced, byte for byte? Any edit, even re-saving, changes the fingerprint."""
    body = await file.read(MAX_CHECK_BYTES + 1)
    if len(body) > MAX_CHECK_BYTES:
        raise HTTPException(413, "That file is larger than any pack this system makes")
    digest = hashlib.sha256(body).hexdigest()
    p = db.scalar(select(EvidencePack).where(EvidencePack.sha256 == digest))
    audit.record(db, user.id, "evidence_pack_checked", {"sha256": digest, "match": p.id if p else None})
    return {"sha256": digest, "genuine": bool(p), "pack_id": p.id if p else None,
            "created_at": p.created_at if p else None}
