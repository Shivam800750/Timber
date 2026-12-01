"""Bring the database to the current schema when the app starts.

Three situations, handled in order:

  empty database        run every migration from the beginning
  legacy database       tables exist but Alembic has never seen them (built by create_all before migrations
                        were added). Add the columns the baseline migration expects, record the database as
                        being at the baseline, then migrate forward. Existing rows are kept.
  managed database      already has an alembic_version table; just migrate forward to head

DB_BOOTSTRAP=migrate (default) does the above. DB_BOOTSTRAP=create_all is for the test suite, which builds a
throwaway schema per test. DB_BOOTSTRAP=off leaves the database alone, for production systems where a release
step runs `alembic upgrade head` explicitly.
"""
from __future__ import annotations

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from .config import settings
from .db import Base

log = logging.getLogger("clearbank.bootstrap")
ROOT = Path(__file__).resolve().parent.parent
BASELINE = "4a3839bf3671"  # the first migration

# A database built directly from the models (by an old version, or by create_all) has no migration history, but it
# may already contain later tables. Each migration that adds a table registers it here, newest first, so adoption
# records the database at the newest revision it actually has, rather than replaying migrations onto tables that
# already exist. Add a line here with every migration that creates a table.
MARKERS = [("0ea348f5a94e", "stored_files"), ("7351862982b3", "data_requests"), ("c8f459c0c97e", "fraud_alerts"), ("215848bf1605", "policy_documents"), ("72264ab24812", "documents"),
           ("31a26d5bb4eb", "decision_reviews")]

# Columns the baseline migration has that older create_all databases may be missing.
LEGACY_COLUMNS = {
    "users": [("is_active", "BOOLEAN NOT NULL DEFAULT {true}"), ("google_sub", "VARCHAR(64)")],
    "applications": [("num_late_payments_24m", "INTEGER NOT NULL DEFAULT 0"),
                     ("num_enquiries_6m", "INTEGER NOT NULL DEFAULT 0")],
    "grievances": [("resolution", "TEXT"), ("resolved_by", "INTEGER")],
}


def alembic_config() -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.attributes["skip_logging_config"] = True  # keep uvicorn's log output intact
    return cfg


def adopt_legacy(engine) -> list[str]:
    insp = inspect(engine)
    true = "1" if engine.dialect.name == "sqlite" else "TRUE"
    added = []
    with engine.begin() as conn:
        for table, cols in LEGACY_COLUMNS.items():
            if table not in insp.get_table_names():
                continue
            have = {c["name"] for c in insp.get_columns(table)}
            for name, ddl in cols:
                if name not in have:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl.format(true=true)}"))
                    added.append(f"{table}.{name}")
    return added


def bootstrap(engine) -> str:
    mode = settings.db_bootstrap
    if mode == "off":
        return "off"
    if mode == "create_all":
        Base.metadata.create_all(engine)
        return "create_all"

    tables = set(inspect(engine).get_table_names())
    cfg = alembic_config()
    state = "fresh" if not tables else ("managed" if "alembic_version" in tables else "legacy")
    if state == "legacy":
        added = adopt_legacy(engine)
        # Walk forward from the oldest migration and stop at the first table that's missing: a database can only be
        # recorded as having a migration if it also has everything that came before it.
        point = BASELINE
        for rev, table in reversed(MARKERS):
            if table not in tables:
                break
            point = rev
        command.stamp(cfg, point)
        log.warning("Adopted an existing database into migrations at %s%s", point,
                    f" (added {', '.join(added)})" if added else "")
    command.upgrade(cfg, "head")
    return state
