"""Email alerts: they arrive with the right content, they can't be hijacked, and they never cost a customer
their complaint."""
import email
import email.policy
import smtplib

import pytest

from app.config import settings
from app.services import notify

from .conftest import BAD, make_staff, signup


@pytest.fixture()
def outbox(tmp_path, monkeypatch):
    monkeypatch.setattr(notify, "OUTBOX", tmp_path)
    monkeypatch.setattr(settings, "alert_emails", "owner@example.com")
    monkeypatch.setattr(settings, "smtp_host", "")
    monkeypatch.setattr(settings, "notify_on", "complaint,wrong_answer,callback,review_request")
    return tmp_path


def mails(folder):
    # policy.default unfolds wrapped headers, as a mail client does when it displays them
    return [email.message_from_bytes(p.read_bytes(), policy=email.policy.default) for p in sorted(folder.glob("*.eml"))]


def body(m):
    return m.get_body().get_content()


def complain(client, subject="Charged twice for annual fee", description="Two charges of 500 on my statement."):
    return client.post("/api/grievances", json={"kind": "complaint", "subject": subject, "description": description})


def test_complaint_sends_an_alert_with_everything_needed_to_act(client, outbox):
    signup(client)
    ref = complain(client).json()["ref"]
    [m] = mails(outbox)
    assert m["To"] == "owner@example.com"
    assert ref in m["Subject"] and "New complaint" in m["Subject"]
    text = body(m)
    for expected in (ref, "Asha Verma", "asha@example.com", "Charged twice", "Two charges of 500", "/admin"):
        assert expected in text


def test_nothing_is_sent_without_recipients(client, outbox, monkeypatch):
    monkeypatch.setattr(settings, "alert_emails", "")
    signup(client)
    assert complain(client).status_code == 201
    assert mails(outbox) == []


def test_header_injection_through_the_subject_is_neutralised(client, outbox):
    signup(client)
    complain(client, subject="Refund please\r\nBcc: attacker@evil.example")
    [m] = mails(outbox)
    assert m["Bcc"] is None and "\n" not in m["Subject"] and "\r" not in m["Subject"]
    assert m["To"] == "owner@example.com"
    assert "attacker@evil.example" in m["Subject"]  # the text survives, harmlessly, as part of the subject


def test_kinds_can_be_switched_off(client, outbox, monkeypatch):
    monkeypatch.setattr(settings, "notify_on", "complaint")
    signup(client)
    client.post("/api/grievances", json={"kind": "callback", "subject": "Please call me"})
    assert mails(outbox) == []
    complain(client)
    assert len(mails(outbox)) == 1


def test_review_request_sends_an_alert(client, outbox):
    signup(client)
    app_id = client.post("/api/applications", json=BAD).json()["id"]
    client.post(f"/api/applications/{app_id}/request-review")
    [m] = mails(outbox)
    assert f"application #{app_id}" in m["Subject"] and "/reviews" in body(m)


class FakeSMTP:
    sent, logins, tls = [], [], []
    fail = None

    def __init__(self, host, port, timeout=None, **kw):
        self.host, self.port = host, port

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, context=None):
        FakeSMTP.tls.append(True)

    def login(self, user, pw):
        if FakeSMTP.fail:
            raise FakeSMTP.fail
        FakeSMTP.logins.append((user, pw))

    def send_message(self, msg):
        FakeSMTP.sent.append(msg)


@pytest.fixture()
def smtp(monkeypatch):
    FakeSMTP.sent, FakeSMTP.logins, FakeSMTP.tls, FakeSMTP.fail = [], [], [], None
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    for k, v in {"alert_emails": "owner@example.com, deputy@example.com", "smtp_host": "smtp.gmail.com",
                 "smtp_port": 587, "smtp_username": "owner@example.com", "smtp_password": "abcdefghijklmnop",
                 "smtp_from": "", "notify_on": "complaint"}.items():
        monkeypatch.setattr(settings, k, v)
    return FakeSMTP


def test_smtp_delivery_uses_tls_and_logs_in(client, smtp):
    signup(client)
    complain(client)
    assert smtp.tls == [True] and smtp.logins == [("owner@example.com", "abcdefghijklmnop")]
    [m] = smtp.sent
    assert m["To"] == "owner@example.com, deputy@example.com" and m["From"] == "owner@example.com"


def test_a_mail_failure_never_costs_the_customer_their_complaint(client, smtp):
    smtp.fail = smtplib.SMTPAuthenticationError(535, b"Username and Password not accepted")
    signup(client)
    r = complain(client)
    assert r.status_code == 201 and r.json()["ref"].startswith("CMP-")
    assert len(client.get("/api/grievances").json()) == 1
    make_staff(role="admin", email="boss@example.com", pw="AdminPass12345")
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": "boss@example.com", "password": "AdminPass12345"})
    [ev] = client.get("/api/admin/audit-trail?event=notification_failed").json()["events"]
    assert "App Password" in ev["detail"]["error"]


def test_admin_can_check_settings_without_seeing_the_password(client, smtp):
    make_staff(role="admin", email="boss@example.com", pw="AdminPass12345")
    client.post("/api/auth/login", json={"email": "boss@example.com", "password": "AdminPass12345"})
    s = client.get("/api/admin/notifications").json()
    assert s["mode"] == "smtp" and s["recipients"] == ["owner@example.com", "deputy@example.com"]
    assert s["password_set"] is True and "abcdefghijklmnop" not in str(s)
    r = client.post("/api/admin/notifications/test").json()
    assert r["delivered"] is True and "Test alert" in smtp.sent[-1]["Subject"]


def test_test_email_reports_a_bad_password_clearly(client, smtp):
    smtp.fail = smtplib.SMTPAuthenticationError(535, b"Username and Password not accepted")
    make_staff(role="admin", email="boss@example.com", pw="AdminPass12345")
    client.post("/api/auth/login", json={"email": "boss@example.com", "password": "AdminPass12345"})
    r = client.post("/api/admin/notifications/test").json()
    assert r["delivered"] is False and "App Password" in r["error"]


def test_notification_settings_are_admin_only(client, outbox):
    signup(client)
    assert client.get("/api/admin/notifications").status_code == 403
    assert client.post("/api/admin/notifications/test").status_code == 403


@pytest.mark.parametrize("exc, expected", [
    (smtplib.SMTPServerDisconnected("Connection unexpectedly closed"), "hung up during sign-in"),
    (smtplib.SMTPAuthenticationError(535, b"no"), "App Password"),
    (TimeoutError(), "Timed out"),
    (ConnectionRefusedError(), "refused the connection"),
])
def test_each_failure_is_named_correctly(exc, expected, smtp):
    """A hang-up during login once showed as 'Couldn't reach the server', which sent a user chasing ports."""
    smtp.fail = exc
    assert expected in notify.send("x", "y")["error"]


def test_gmail_password_length_is_checked(monkeypatch, smtp):
    monkeypatch.setattr(settings, "smtp_password", "your16letterapppassword")
    assert "16 letters" in notify.status()["password_hint"]
    monkeypatch.setattr(settings, "smtp_password", "abcd efgh ijkl mnop")
    assert "spaces" in notify.status()["password_hint"]
    monkeypatch.setattr(settings, "smtp_password", "abcdefghijklmnop")
    assert notify.status()["password_hint"] is None
