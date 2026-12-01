from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import require_roles
from ..models import User
from ..monitoring import drift

router = APIRouter(prefix="/api/monitoring", tags=["monitoring"])
staff = require_roles("auditor", "admin")


@router.get("")
def monitoring(days: int = Query(30, ge=1, le=365), user: User = Depends(staff), db: Session = Depends(get_db)):
    return drift.report(db, days)
