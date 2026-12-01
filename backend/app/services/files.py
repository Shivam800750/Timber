"""Where uploaded PDFs are kept.

FILE_STORAGE=disk (default): a folder, UPLOAD_DIR. Right for your own computer or a server with a real disk.
FILE_STORAGE=db: in the database. For hosts that wipe local files on every restart, such as Render's free tier,
where a payslip saved to disk would vanish the next time the service went to sleep.
"""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import delete, select

from ..config import settings

AREAS = {"documents": "", "policies": "policies"}  # same folder layout as before, so existing files still open


def _path(area: str, name: str) -> Path:
    folder = Path(settings.upload_dir) / AREAS[area]
    folder.mkdir(parents=True, exist_ok=True)
    return folder / name


def save(area: str, name: str, data: bytes) -> None:
    if settings.file_storage == "db":
        from ..db import SessionLocal
        from ..models import StoredFile
        with SessionLocal() as db:
            db.add(StoredFile(area=area, name=name, data=data))
            db.commit()
    else:
        _path(area, name).write_bytes(data)


def load(area: str, name: str) -> bytes | None:
    if settings.file_storage == "db":
        from ..db import SessionLocal
        from ..models import StoredFile
        with SessionLocal() as db:
            return db.scalar(select(StoredFile.data).where(StoredFile.area == area, StoredFile.name == name))
    p = _path(area, name)
    return p.read_bytes() if p.exists() else None


def delete_file(area: str, name: str) -> None:
    if settings.file_storage == "db":
        from ..db import SessionLocal
        from ..models import StoredFile
        with SessionLocal() as db:
            db.execute(delete(StoredFile).where(StoredFile.area == area, StoredFile.name == name))
            db.commit()
    else:
        _path(area, name).unlink(missing_ok=True)
