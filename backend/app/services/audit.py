import re

from sqlalchemy.orm import Session

from ..models import AuditEvent

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_LONGNUM = re.compile(r"\d{6,}")


def redact(text: str) -> str:
    """Keep personal identifiers out of stored logs."""
    return _LONGNUM.sub("[number]", _EMAIL.sub("[email]", text))


def record(db: Session, user_id: int | None, event: str, detail: dict | None = None) -> None:
    db.add(AuditEvent(user_id=user_id, event=event, detail=detail or {}))
    db.commit()
