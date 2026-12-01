"""Create staff accounts: python -m app.seed  (set SEED_AUDITOR_PASSWORD and SEED_ADMIN_PASSWORD first)."""
import os
import sys

from sqlalchemy import select

from .bootstrap import bootstrap
from .db import SessionLocal, engine
from .models import User
from .security import hash_password

bootstrap(engine)  # build or upgrade the schema through migrations, never around them
accounts = [("auditor@clearbank.test", "Audit Reviewer", "auditor", os.getenv("SEED_AUDITOR_PASSWORD", "")),
            ("admin@clearbank.test", "Site Admin", "admin", os.getenv("SEED_ADMIN_PASSWORD", ""))]
with SessionLocal() as db:
    for email, name, role, pw in accounts:
        if len(pw) < 10:
            sys.exit(f"Set a password of 10+ characters for {role} (see .env.example)")
        if not db.scalar(select(User).where(User.email == email)):
            db.add(User(email=email, full_name=name, role=role, password_hash=hash_password(pw)))
            print("created", email)
    db.commit()
