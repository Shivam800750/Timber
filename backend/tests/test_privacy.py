"""Data rights (DPDP Act 2023): choices, access, correction, erasure, and retention, without ever tipping off."""
import email
import email.policy
import json
from datetime import datetime, timedelta, timezone

import pytest

from app.config import settings
from app.db import SessionLocal
from app.models import (AuditEvent, ChatLog, Consent, DataRequest, FraudAlert, Transaction, User)
from app.privacy import service
from app.services import notify

from .conftest import BAD, make_staff, signup


@pytest.fixture()
def outbox(tmp_path, monkeypatch):
    monkeypatch.setattr(notify, "OUTBOX", tmp_path)
    monkeypatch.setattr(settings, "notify_customers", True)
    monkeypatch.setattr(settings, "smtp_host", "")
    monkeypatch.setattr(settings, "alert_emails", "")
    return tmp_path


def inbox(folder, to):
    out = []
    for p in sorted(folder.glob("*.eml")):
        m = email.message_from_bytes(p.read_bytes(), policy=email.policy.default)
        if m["To"] == to:
            out.append((m["Subject"], m.get_body().get_content()))
    return out


def login(client, email_, pw):
    client.post("/api/auth/logout")
    return client.post("/api/auth/login", json={"email": email_, "password": pw})


def uid(email_):
    with SessionLocal() as db:
        return db.query(User).filter(User.email.in_([email_]) | User.email.like(f"closed-%-{email_}")).one().id


def give_transactions(user_id, alert=False):
    base = datetime(2026, 11, 1, 10, tzinfo=timezone.utc)
    with SessionLocal() as db:
        for i in range(4):
            db.add(Transaction(ref=f"T{user_id}{i:04d}", user_id=user_id, ts=base + timedelta(days=i), amount=48000,
                               direction="credit", channel="CASH", counterparty="Branch deposit", memo="",
                               device_new=False))
        if alert:
            db.add(FraudAlert(key=f"k{user_id}", user_id=user_id, rule="STRUCTURING", title="Cash deposits just under "
                              "the PAN level", facts={"count": 4}, transaction_refs=[f"T{user_id}0000"], score=45,
                              severity="medium", status="str_drafted", narrative="Suspicious structuring.",
                              narrative_source="template", findings=[], str_draft="SUSPICIOUS TRANSACTION REPORT"))
            db.add(AuditEvent(user_id=None, event="fraud_scan", detail={"customer": user_id}))
        db.commit()


def admin_login(client, email_="boss@example.com"):
    e, pw = make_staff("admin", email_, "AdminPass12345")
    login(client, e, pw)


def request_erasure(client):
    return client.post("/api/privacy/requests", json={"kind": "erasure", "confirm": "ERASE"})


# ---------------------------------------------------------------- choices

def test_defaults_ai_needs_a_yes_and_email_updates_can_be_refused(client):
    signup(client)
    o = client.get("/api/privacy").json()
    assert o["choices"]["ai_wording"]["granted"] is False and o["choices"]["ai_wording"]["basis"] == "consent"
    assert o["choices"]["email_updates"]["granted"] is True and o["choices"]["email_updates"]["basis"] == "legitimate_use"
    assert {c["key"] for c in o["categories"]} >= {"identity", "transactions", "chat"} and o["response_days"] == 90


def test_choices_are_an_append_only_ledger(client):
    signup(client)
    for g in (True, True, False):
        client.put("/api/privacy/consents/ai_wording", json={"granted": g})
    h = client.get("/api/privacy").json()["choices"]["ai_wording"]["history"]
    assert [x["granted"] for x in h] == [True, False]  # repeating the same answer adds nothing
    assert client.put("/api/privacy/consents/selling_data", json={"granted": True}).status_code == 404


def test_switching_off_updates_stops_them_but_not_emails_the_customer_asked_for(client, outbox):
    signup(client)
    client.put("/api/privacy/consents/email_updates", json={"granted": False})
    client.post("/api/grievances", json={"kind": "complaint", "subject": "Charges", "description": "Why was I charged twice?"})
    client.post("/api/privacy/requests", json={"kind": "correction", "detail": "My surname is spelt wrongly."})
    subjects = [s for s, _ in inbox(outbox, "asha@example.com")]
    assert not any("complaint" in s for s in subjects) and any(s.startswith("We’ve received your request DR-")
                                                             for s in subjects)
    with SessionLocal() as db:
        assert db.query(AuditEvent).filter_by(event="customer_email_skipped").count() == 1


# ---------------------------------------------------------------- access

def test_export_has_everything_of_theirs_and_nothing_about_an_investigation(client):
    signup(client)
    client.post("/api/applications", json=BAD)
    client.post("/api/chat", json={"question": "What is the processing fee on a personal loan?"})
    client.put("/api/privacy/nominee", json={"name": "Ravi Verma", "relationship": "Brother", "email": "ravi@example.com"})
    give_transactions(uid("asha@example.com"), alert=True)
    r = client.get("/api/privacy/export")
    assert "attachment" in r.headers["content-disposition"]
    data = r.json()
    assert data["profile"]["nominee"]["name"] == "Ravi Verma" and len(data["applications"]) == 1
    assert len(data["transactions"]) == 4 and len(data["assistant_questions"]) == 1
    text = json.dumps(data).lower()
    for word in ("alert", "fraud", "suspicious", "structuring", "str_", "investigat"):
        assert word not in text, word


def test_name_can_be_corrected_directly(client):
    signup(client)
    assert client.patch("/api/privacy/profile", json={"full_name": "Asha K. Verma"}).json()["full_name"] == "Asha K. Verma"
    assert client.get("/api/auth/me").json()["full_name"] == "Asha K. Verma"


# ---------------------------------------------------------------- erasure

def test_the_customer_preview_reads_the_same_with_or_without_an_investigation(client):
    signup(client)
    give_transactions(uid("asha@example.com"), alert=True)
    held = client.get("/api/privacy/erasure-preview").json()
    client.post("/api/auth/logout")
    signup(client, email="ravi@example.com")
    give_transactions(uid("ravi@example.com"))
    clean = client.get("/api/privacy/erasure-preview").json()
    strip = lambda p: [(r["key"], r["action"], r["count"], r["basis"], str(r["until"])[:10]) for r in p["rows"]]
    assert strip(held) == strip(clean) and "hold" not in held
    admin_login(client)
    with SessionLocal() as db:
        a, b = (db.get(User, uid(e)) for e in ("asha@example.com", "ravi@example.com"))
        assert service.plan(db, a, staff=True)["hold"] and not service.plan(db, b, staff=True)["hold"]


def test_erasure_request_rules(client):
    signup(client)
    assert client.post("/api/privacy/requests", json={"kind": "erasure", "confirm": "yes"}).status_code == 400
    assert request_erasure(client).status_code == 201
    assert request_erasure(client).status_code == 409
    e, pw = make_staff("auditor")
    login(client, e, pw)
    assert request_erasure(client).status_code == 400  # staff accounts aren't closed through the customer form


def test_carrying_out_an_erasure(client, outbox):
    signup(client)
    client.post("/api/applications", json=BAD)
    client.post("/api/chat", json={"question": "What is the processing fee on a personal loan?"})
    client.put("/api/privacy/consents/ai_wording", json={"granted": True})
    rid = request_erasure(client).json()["id"]
    customer_cookie = client.cookies.get("access_token")
    admin_login(client)
    q = client.get("/api/privacy/admin/requests").json()
    assert [r["id"] for r in q] == [rid] and q[0]["customer"]["email"] == "asha@example.com"
    assert client.get(f"/api/privacy/admin/requests/{rid}").json()["plan"]["hold"] is False
    done = client.post(f"/api/privacy/admin/requests/{rid}/complete", json={"note": ""}).json()
    assert done["status"] == "completed"
    kept = {r["key"]: r["until"] for r in done["kept"]}
    assert "identity" in kept and "applications" in kept and "chat" not in kept
    assert kept["identity"][:4] == str(datetime.now(timezone.utc).year + 5)

    with SessionLocal() as db:
        u = db.query(User).filter(User.email.like("closed-%asha@example.com")).one()
        assert u.erased_at and not u.is_active and u.password_hash is None and u.nominee is None
        assert {c.question for c in db.query(ChatLog).filter_by(user_id=u.id)} == {"[erased]"}
        last = db.query(Consent).filter_by(user_id=u.id, purpose="ai_wording").order_by(Consent.id.desc()).first()
        assert last.granted is False  # consent withdrawn, and the ledger itself kept as proof
    assert login(client, "asha@example.com", "Sunshine2026x").status_code == 401
    client.cookies.set("access_token", customer_cookie)
    assert client.get("/api/auth/me").status_code == 401  # the old session is gone too
    mail = inbox(outbox, "asha@example.com")
    assert any("until" in body for s, body in mail if s.startswith("Your request DR-"))
    assert signup(client).status_code in (200, 201)  # the same email can open a new account


def test_closed_accounts_are_hidden_and_stay_closed(client):
    signup(client)
    rid = request_erasure(client).json()["id"]
    admin_login(client)
    client.post(f"/api/privacy/admin/requests/{rid}/complete", json={"note": ""})
    target = uid("asha@example.com")
    row = [u for u in client.get("/api/admin/users").json() if u["id"] == target][0]
    assert row["full_name"] == "Closed account" and row["email"] == "restricted"
    assert client.patch(f"/api/admin/users/{target}/active", json={"is_active": True}).status_code == 409
    assert client.patch(f"/api/admin/users/{target}/role", json={"role": "admin"}).status_code == 409


def test_correction_and_decline_need_reasons_the_customer_can_read(client):
    signup(client)
    assert client.post("/api/privacy/requests", json={"kind": "correction", "detail": "wrong"}).status_code == 400
    c = client.post("/api/privacy/requests", json={"kind": "correction",
                                                   "detail": "My income on application 1 should be 72,000."}).json()
    e = request_erasure(client).json()
    admin_login(client)
    assert client.post(f"/api/privacy/admin/requests/{c['id']}/complete", json={"note": "ok"}).status_code == 400
    client.post(f"/api/privacy/admin/requests/{c['id']}/complete",
                json={"note": "Corrected the income on application 1 to 72,000 and re-ran the decision."})
    assert client.post(f"/api/privacy/admin/requests/{e['id']}/decline", json={"note": "no"}).status_code == 400
    client.post(f"/api/privacy/admin/requests/{e['id']}/decline",
                json={"note": "You have a loan with us that is still being repaid; we can close it once it is."})
    login(client, "asha@example.com", "Sunshine2026x")
    mine = {r["kind"]: r for r in client.get("/api/privacy").json()["requests"]}
    assert mine["correction"]["status"] == "completed" and "72,000" in mine["correction"]["resolution"]
    assert mine["erasure"]["status"] == "declined"


def test_nobody_handles_their_own_request(client):
    e, pw = make_staff("admin", "self@example.com", "AdminPass12345")
    login(client, e, pw)
    rid = client.post("/api/privacy/requests", json={"kind": "correction", "detail": "My name is spelt wrongly."}).json()["id"]
    assert client.post(f"/api/privacy/admin/requests/{rid}/complete", json={"note": "Fixed the spelling."}).status_code == 403


def test_overdue_requests_are_flagged(client):
    signup(client)
    rid = client.post("/api/privacy/requests", json={"kind": "correction", "detail": "My surname is spelt wrongly."}).json()["id"]
    with SessionLocal() as db:
        db.get(DataRequest, rid).due_at = datetime.now(timezone.utc) - timedelta(days=1)
        db.commit()
    admin_login(client)
    assert client.get("/api/privacy/admin/requests").json()[0]["overdue"] is True


# ---------------------------------------------------------------- retention

def _close(client, email_, alert=False):
    give_transactions(uid(email_), alert=alert)
    client.post("/api/applications", json=BAD)
    rid = request_erasure(client).json()["id"]
    admin_login(client, f"boss-{email_}")
    client.post(f"/api/privacy/admin/requests/{rid}/complete", json={"note": ""})
    client.post("/api/auth/logout")


def test_purge_erases_only_when_the_law_allows(client):
    signup(client)
    _close(client, "asha@example.com")
    signup(client, email="ravi@example.com")
    _close(client, "ravi@example.com", alert=True)
    with SessionLocal() as db:
        now = service.purge(db, dry_run=True)
        assert now["closed_accounts"] == 2 and now["held"] == 1 and now["fully_erased"] == 0
        later = datetime.now(timezone.utc) + timedelta(days=5 * 366 + 2)
        r = service.purge(db, as_of=later)
        assert r["fully_erased"] == 1 and r["held"] == 1 and r["transactions"] == 4
    with SessionLocal() as db:
        asha = db.query(User).filter(User.email.like("erased-%")).one()
        ravi = db.get(User, uid("ravi@example.com"))
        assert asha.full_name == "Erased customer"
        assert db.query(Transaction).filter_by(user_id=asha.id).count() == 0
        assert db.query(Transaction).filter_by(user_id=ravi.id).count() == 4  # under investigation: all kept
        assert ravi.full_name == "Asha Verma"  # signup() names everyone Asha; untouched because held
