from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from .config import settings

ALGO = "HS256"
_DUMMY = bcrypt.hashpw(b"dummy-password-for-timing", bcrypt.gensalt()).decode()


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()


def verify_password(pw: str, hashed: str | None) -> bool:
    """Always runs one bcrypt check, so an unknown email costs the same time as a wrong password.
    Returns False when hashed is None: a Google-only account has no password to match."""
    ok = bcrypt.checkpw(pw.encode(), (hashed or _DUMMY).encode())
    return ok and hashed is not None


def create_token(user_id: int, role: str, epoch: int = 0) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=settings.token_minutes)
    return jwt.encode({"sub": str(user_id), "role": role, "ep": epoch, "exp": exp}, settings.secret_key,
                      algorithm=ALGO)


def decode_token(token: str) -> dict | None:
    try:
        return jwt.decode(token, settings.secret_key, algorithms=[ALGO])
    except jwt.PyJWTError:
        return None
