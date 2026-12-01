"""Password reset: works, can't be used to discover accounts, links are single-use and short-lived, and a reset
signs the account out everywhere."""
from datetime import datetime, timedelta, timezone

import pytest

from app.config import settings
from app.db import SessionLocal
from app.models import PasswordReset
from app.services import notify

from .conftest import signup

NEW = "BrandNewPass2027"


@pytest.fixture()
def outbox(tmp_path, monkeypatch):
    monkeypatch.setattr(notify, "OUTBOX", tmp_path)
    monkeypatch.setattr(settings, "notify_customers", True)
    monkeypatch.setattr(settings, "smtp_host", "")
    return tmp_path


def link_from(outbox):
    import email
    import email.policy
    mails = [email.message_from_bytes(p.read_bytes(), policy=email.policy.default) for p in sorted(outbox.glob("*.eml"))]
    body = mails[-1].get_body().get_content()
    return mails[-1], body.split("#token=")[1].split()[0] if "#token=" in body else None


def test_full_reset_flow(client, outbox):
    signup(client)
    client.post("/api/auth/logout")
    assert client.post("/api/auth/forgot", json={"email": "asha@example.com"}).json()["ok"]
    mail, token = link_from(outbox)
    assert mail["To"] == "asha@example.com" and token
    assert client.post("/api/auth/reset", json={"token": token, "password": NEW}).json() == {"ok": True}
    assert client.post("/api/auth/login", json={"email": "asha@example.com", "password": "Sunshine2026x"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "asha@example.com", "password": NEW}).status_code == 200


def test_link_is_in_the_fragment_so_servers_never_log_it(client, outbox):
    signup(client)
    client.post("/api/auth/forgot", json={"email": "asha@example.com"})
    _, token = link_from(outbox)
    body = sorted(outbox.glob("*.eml"))[-1].read_text()
    assert "/reset#token=" in body and "?token=" not in body


def test_same_answer_whether_or_not_the_account_exists(client, outbox):
    signup(client)
    a = client.post("/api/auth/forgot", json={"email": "asha@example.com"}).json()
    b = client.post("/api/auth/forgot", json={"email": "nobody@example.com"}).json()
    assert a == b
    assert len(list(outbox.glob("*.eml"))) == 1  # only the real account got an email


def test_link_works_once(client, outbox):
    signup(client)
    client.post("/api/auth/forgot", json={"email": "asha@example.com"})
    _, token = link_from(outbox)
    assert client.post("/api/auth/reset", json={"token": token, "password": NEW}).status_code == 200
    assert client.post("/api/auth/reset", json={"token": token, "password": "AnotherPass999"}).status_code == 400


def test_expired_link_is_refused(client, outbox):
    signup(client)
    client.post("/api/auth/forgot", json={"email": "asha@example.com"})
    _, token = link_from(outbox)
    with SessionLocal() as db:
        row = db.query(PasswordReset).one()
        row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    assert client.post("/api/auth/reset", json={"token": token, "password": NEW}).status_code == 400


def test_made_up_token_is_refused(client):
    assert client.post("/api/auth/reset", json={"token": "x" * 43, "password": NEW}).status_code == 400


def test_only_a_hash_of_the_token_is_stored(client, outbox):
    signup(client)
    client.post("/api/auth/forgot", json={"email": "asha@example.com"})
    _, token = link_from(outbox)
    with SessionLocal() as db:
        assert db.query(PasswordReset).one().token_hash != token


def test_reset_signs_out_every_other_session(client, outbox):
    signup(client)  # this browser is signed in
    assert client.get("/api/auth/me").status_code == 200
    client.post("/api/auth/forgot", json={"email": "asha@example.com"})
    _, token = link_from(outbox)
    client.post("/api/auth/reset", json={"token": token, "password": NEW})
    r = client.get("/api/auth/me")
    assert r.status_code == 401 and "session has ended" in r.json()["detail"]


def test_one_reset_spends_every_outstanding_link(client, outbox):
    signup(client)
    client.post("/api/auth/forgot", json={"email": "asha@example.com"})
    _, first = link_from(outbox)
    client.post("/api/auth/forgot", json={"email": "asha@example.com"})
    _, second = link_from(outbox)
    client.post("/api/auth/reset", json={"token": second, "password": NEW})
    assert client.post("/api/auth/reset", json={"token": first, "password": "AnotherPass999"}).status_code == 400


def test_weak_new_password_refused(client, outbox):
    signup(client)
    client.post("/api/auth/forgot", json={"email": "asha@example.com"})
    _, token = link_from(outbox)
    assert client.post("/api/auth/reset", json={"token": token, "password": "short"}).status_code == 422


def test_requests_are_rate_limited(client, outbox):
    codes = [client.post("/api/auth/forgot", json={"email": "asha@example.com"}).status_code for _ in range(5)]
    assert codes[:3] == [200] * 3 and 429 in codes[3:]


def test_password_change_notice_is_sent(client, outbox):
    signup(client)
    client.post("/api/auth/forgot", json={"email": "asha@example.com"})
    _, token = link_from(outbox)
    client.post("/api/auth/reset", json={"token": token, "password": NEW})
    mail, _ = link_from(outbox)
    assert "password was changed" in mail["Subject"]
