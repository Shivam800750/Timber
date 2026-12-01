"""Give an existing account the admin role, for example your own Google sign-in on the live site.

    python -m app.make_admin you@gmail.com

Run it on your computer with DATABASE_URL pointing at the live database. The person must have signed in once.
"""
import sys

from .bootstrap import bootstrap
from .db import SessionLocal, engine
from .models import User
from .services import audit

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python -m app.make_admin you@example.com")
    bootstrap(engine)
    with SessionLocal() as db:
        u = db.query(User).filter(User.email == sys.argv[1].strip().lower()).one_or_none()
        if not u:
            sys.exit(f"No account for {sys.argv[1]}. Sign in on the site once first, then run this again.")
        if u.erased_at:
            sys.exit("That account was closed on an erasure request.")
        before, u.role = u.role, "admin"
        db.commit()
        audit.record(db, None, "admin_role_change", {"target_user": u.id, "from": before, "to": "admin",
                                                     "via": "command line"})
        print(f"{u.full_name} ({u.email}) is now an admin.")
