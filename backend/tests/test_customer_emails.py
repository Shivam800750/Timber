"""Customers hear back by email: their complaint is acknowledged, and they're told when it's resolved or when a
person has reviewed their application."""
import email
import email.policy

import pytest

from app.config import settings
from app.services import notify

from .conftest import BAD, make_staff, signup

NOTE = "Income verified from payslips is higher than declared; affordability is fine on the corrected figure."


@pytest.fixture()
def outbox(tmp_path, monkeypatch):
    monkeypatch.setattr(notify, "OUTBOX", tmp_path)
    monkeypatch.setattr(settings, "notify_customers", True)
    monkeypatch.setattr(settings, "smtp_host", "")
    monkeypatch.setattr(settings, "alert_emails", "")  # staff alerts off, so only customer mail lands here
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
    client.post("/api/auth/login", json={"email": email_, "password": pw})


def test_complaint_is_acknowledged(client, outbox):
    signup(client)
    ref = client.post("/api/grievances", json={"kind": "complaint", "subject": "Wrong fee"}).json()["ref"]
    [(subject, body)] = inbox(outbox, "asha@example.com")
    assert ref in subject and "30 days" in body and "Ombudsman" in body and "Dear Asha" in body


def test_resolution_is_emailed_with_what_was_done(client, outbox):
    signup(client)
    client.post("/api/grievances", json={"kind": "complaint", "subject": "Wrong fee"})
    make_staff(role="admin", email="boss@example.com", pw="AdminPass12345")
    login(client, "boss@example.com", "AdminPass12345")
    gid = client.get("/api/admin/grievances").json()[0]["id"]
    client.patch(f"/api/admin/grievances/{gid}", json={"status": "resolved", "resolution": "Fee of 500 refunded."})
    subjects = [s for s, _ in inbox(outbox, "asha@example.com")]
    assert any("resolved" in s for s in subjects)
    assert any("Fee of 500 refunded." in b for _, b in inbox(outbox, "asha@example.com"))


def test_review_decision_is_emailed(client, outbox):
    signup(client)
    app_id = client.post("/api/applications", json=BAD).json()["id"]
    client.post(f"/api/applications/{app_id}/request-review")
    make_staff(role="reviewer", email="rev@example.com", pw="ReviewerPass99")
    login(client, "rev@example.com", "ReviewerPass99")
    client.post(f"/api/reviews/{app_id}/claim")
    client.post(f"/api/reviews/{app_id}/decide", json={"action": "overturn", "note": NOTE})
    mails = inbox(outbox, "asha@example.com")
    assert any(f"#{app_id}" in s for s, _ in mails)
    assert any("approved" in b and NOTE in b for _, b in mails)


def test_switch_off(client, outbox, monkeypatch):
    monkeypatch.setattr(settings, "notify_customers", False)
    signup(client)
    client.post("/api/grievances", json={"kind": "complaint", "subject": "Wrong fee"})
    assert inbox(outbox, "asha@example.com") == []
