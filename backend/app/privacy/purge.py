"""Erase what closed accounts no longer have to keep. Run it daily (Task Scheduler or cron), or by hand:

    python -m app.privacy.purge --dry-run                  # what would go today
    python -m app.privacy.purge --as-of 2032-01-01 --dry-run   # what would go on a future date
    python -m app.privacy.purge                             # do it
"""
import argparse
from datetime import datetime, timezone

from ..bootstrap import bootstrap
from ..db import SessionLocal, engine
from ..services import audit
from .service import purge

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--as-of", help="YYYY-MM-DD, default today")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    bootstrap(engine)
    when = datetime.strptime(a.as_of, "%Y-%m-%d").replace(tzinfo=timezone.utc) if a.as_of else None
    with SessionLocal() as db:
        r = purge(db, when, a.dry_run)
        if not a.dry_run:
            audit.record(db, None, "retention_purge", {k: v for k, v in r.items() if k != "as_of"})
    verb = "Would erase" if a.dry_run else "Erased"
    print(f"As of {r['as_of']:%Y-%m-%d}: {r['closed_accounts']} closed accounts, {r['held']} on hold.")
    print(f"{verb}: {r['fully_erased']} accounts in full, {r['transactions']} old transactions, {r['logs']} old log entries.")
