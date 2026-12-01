from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .db import get_db
from .models import User
from .security import decode_token


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get("access_token")
    data = decode_token(token) if token else None
    user = db.get(User, int(data["sub"])) if data else None
    if not user:
        raise HTTPException(401, "Please sign in")
    if data.get("ep", 0) != (user.session_epoch or 0):
        raise HTTPException(401, "Your session has ended. Please sign in again.")
    if not user.is_active:
        raise HTTPException(403, "This account has been suspended. Please contact support.")
    return user


def require_roles(*roles: str):
    def dep(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(403, "You don’t have access to this")
        return user

    return dep
