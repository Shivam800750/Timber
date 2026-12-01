"""Startup migration: a fresh database, a managed one, and a legacy one built before migrations existed."""
import json
import sqlite3

import pytest
from sqlalchemy import create_engine, inspect

from app import bootstrap as boot
from app.config import settings


@pytest.fixture()
def db_file(tmp_path, monkeypatch):
    path = tmp_path / "live.db"
    url = f"sqlite:///{path}"
    monkeypatch.setattr(settings, "database_url", url)
    monkeypatch.setattr(settings, "db_bootstrap", "migrate")
    return path, create_engine(url)


def head_revision():
    from alembic.script import ScriptDirectory
    return ScriptDirectory.from_config(boot.alembic_config()).get_current_head()


def version(path):
    return sqlite3.connect(path).execute("select version_num from alembic_version").fetchone()[0]


def test_fresh_database_is_migrated_to_head(db_file):
    path, engine = db_file
    assert boot.bootstrap(engine) == "fresh"
    assert version(path) == head_revision()
    assert "decision_reviews" in inspect(engine).get_table_names()


def test_second_start_is_a_no_op(db_file):
    path, engine = db_file
    boot.bootstrap(engine)
    assert boot.bootstrap(engine) == "managed" and version(path) == head_revision()


def test_legacy_database_is_adopted_and_keeps_its_rows(db_file):
    """The shape of a v3 database: created by create_all, no alembic_version, missing is_active and the
    grievance resolution columns. Its users, roles and applications must survive the upgrade."""
    path, engine = db_file
    c = sqlite3.connect(path)
    c.executescript("""
      CREATE TABLE users (id INTEGER PRIMARY KEY, email VARCHAR(254) NOT NULL UNIQUE, full_name VARCHAR(100) NOT NULL,
        password_hash VARCHAR(100), google_sub VARCHAR(64), role VARCHAR(20) NOT NULL, created_at DATETIME NOT NULL);
      CREATE TABLE applications (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, loan_amount FLOAT NOT NULL,
        tenure_months INTEGER NOT NULL, monthly_income FLOAT NOT NULL, existing_emi FLOAT NOT NULL,
        card_limit FLOAT NOT NULL, card_balance FLOAT NOT NULL, credit_history_months INTEGER NOT NULL,
        num_late_payments_24m INTEGER NOT NULL, num_enquiries_6m INTEGER NOT NULL, outcome VARCHAR(20) NOT NULL,
        decision JSON NOT NULL, created_at DATETIME NOT NULL);
      CREATE TABLE chat_logs (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, question TEXT NOT NULL,
        route VARCHAR(30) NOT NULL, answer TEXT NOT NULL, sources JSON NOT NULL, checks JSON NOT NULL,
        withheld BOOLEAN NOT NULL, model_version VARCHAR(60) NOT NULL, prompt_version VARCHAR(20) NOT NULL,
        corpus_version VARCHAR(20) NOT NULL, created_at DATETIME NOT NULL);
      CREATE TABLE grievances (id INTEGER PRIMARY KEY, ref VARCHAR(20) NOT NULL UNIQUE, user_id INTEGER NOT NULL,
        kind VARCHAR(20) NOT NULL, subject VARCHAR(150) NOT NULL, description TEXT NOT NULL, chat_log_id INTEGER,
        status VARCHAR(20) NOT NULL, created_at DATETIME NOT NULL);
      CREATE TABLE audit_events (id INTEGER PRIMARY KEY, ts DATETIME NOT NULL, user_id INTEGER,
        event VARCHAR(40) NOT NULL, detail JSON NOT NULL);
      INSERT INTO users VALUES (1, 'shivam@example.com', 'Shivam Kumar', NULL, 'g-123', 'admin', '2026-11-30');
    """)
    c.execute("INSERT INTO applications VALUES (1,1,520052,30,60000,31000,200000,156000,14,3,2,'declined',?,'2026-11-30')",
              (json.dumps({"outcome": "declined", "reasons": []}),))
    c.commit()
    c.close()

    assert boot.bootstrap(engine) == "legacy"
    c = sqlite3.connect(path)
    assert c.execute("select email, role, is_active from users").fetchall() == [("shivam@example.com", "admin", 1)]
    assert c.execute("select id, outcome, review_status from applications").fetchall() == [(1, "declined", "none")]
    assert {"resolution", "resolved_by"} <= {r[1] for r in c.execute("pragma table_info(grievances)")}
    assert version(path) == head_revision()
    assert boot.bootstrap(engine) == "managed"  # and it never re-adopts


def test_off_leaves_the_database_alone(db_file, monkeypatch):
    path, engine = db_file
    monkeypatch.setattr(settings, "db_bootstrap", "off")
    assert boot.bootstrap(engine) == "off"
    assert inspect(engine).get_table_names() == []


def test_database_built_from_current_models_is_adopted_at_head(db_file):
    """What `python -m app.seed` used to do on a fresh database: create every table directly. The next start must
    not try to create them again."""
    from app.db import Base
    path, engine = db_file
    Base.metadata.create_all(engine)
    assert boot.bootstrap(engine) == "legacy"
    assert version(path) == head_revision()


def test_database_from_an_intermediate_version_is_adopted_where_it_stands(db_file):
    """A v5-era database: has decision_reviews but not documents. Adopted at the review migration, then upgraded."""
    from app.db import Base
    path, engine = db_file
    later = ("documents", "password_resets", "policy_documents", "policy_chunks", "transactions", "fraud_alerts",
             "alert_actions", "consents", "data_requests", "evidence_packs", "stored_files")  # every table added after v5
    Base.metadata.create_all(engine, tables=[t for n, t in Base.metadata.tables.items() if n not in later])
    with engine.begin() as c:
        from sqlalchemy import text
        c.execute(text("ALTER TABLE applications DROP COLUMN evidence"))
        c.execute(text("ALTER TABLE users DROP COLUMN session_epoch"))
        c.execute(text("ALTER TABLE users DROP COLUMN nominee"))
        c.execute(text("ALTER TABLE users DROP COLUMN erased_at"))
    assert boot.bootstrap(engine) == "legacy"
    assert version(path) == head_revision()
    assert set(later) <= set(inspect(engine).get_table_names())


def test_seed_on_a_fresh_database_then_start(db_file, monkeypatch):
    import runpy
    path, engine = db_file
    monkeypatch.setenv("SEED_AUDITOR_PASSWORD", "AuditorPass1234")
    monkeypatch.setenv("SEED_ADMIN_PASSWORD", "AdminPass12345")
    monkeypatch.setattr("app.db.engine", engine)
    from app import db as dbmod
    from sqlalchemy.orm import sessionmaker
    monkeypatch.setattr(dbmod, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    runpy.run_module("app.seed", run_name="__main__")
    assert boot.bootstrap(engine) == "managed" and version(path) == head_revision()


def test_no_migration_imports_application_code():
    """Migrations run against old schemas; if one imports app code it breaks the day that code changes."""
    for f in (boot.ROOT / "migrations" / "versions").glob("*.py"):
        assert "app." not in f.read_text(), f"{f.name} references application code"


def test_a_gap_stops_adoption_at_the_last_complete_version(db_file):
    """If a later table exists but an earlier one doesn't, adopt before the gap, never after it."""
    from app.db import Base
    path, engine = db_file
    Base.metadata.create_all(engine, tables=[t for n, t in Base.metadata.tables.items()
                                             if n not in ("documents", "password_resets")])
    with engine.begin() as c:
        from sqlalchemy import text
        c.execute(text("ALTER TABLE applications DROP COLUMN evidence"))
        c.execute(text("ALTER TABLE users DROP COLUMN session_epoch"))
    from app.bootstrap import MARKERS
    stamped = []
    real_stamp = boot.command.stamp
    boot.command.stamp = lambda cfg, rev: (stamped.append(rev), real_stamp(cfg, rev))[1]
    try:
        try:
            boot.bootstrap(engine)
        except Exception:
            pass  # later tables already exist, so replaying their migrations may fail; the stamp is what matters
    finally:
        boot.command.stamp = real_stamp
    assert stamped == ["31a26d5bb4eb"]  # the review migration, the last one before the missing documents table
