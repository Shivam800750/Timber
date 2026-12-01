"""What going live needs: files that survive a restart, the database URLs hosts hand out, email without SMTP."""
import runpy
import sys

import pytest

from app.config import settings
from app.db import SessionLocal, _url
from app.evaluation.documents import payslip
from app.models import StoredFile, User
from app.services import notify

from .conftest import make_staff, signup

SLIP = payslip(58_000, 72_500, "Acme Technologies Pvt Ltd", "October")


def test_host_database_urls_use_psycopg_3():
    neon = "postgresql://u:p@ep-x.ap-southeast-1.aws.neon.tech/neondb?sslmode=require"
    assert _url(neon) == "postgresql+psycopg://u:p@ep-x.ap-southeast-1.aws.neon.tech/neondb?sslmode=require"
    assert _url("postgres://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert _url("postgresql+psycopg://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert _url("sqlite:///./x.db") == "sqlite:///./x.db"


def test_uploads_can_live_in_the_database(client, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "file_storage", "db")
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    signup(client)
    doc = client.post("/api/documents", data={"kind": "payslip"},
                      files={"file": ("slip.pdf", SLIP, "application/pdf")}).json()
    assert list(tmp_path.rglob("*.pdf")) == []  # nothing written to a disk the host may wipe
    with SessionLocal() as db:
        assert db.query(StoredFile).count() == 1
    r = client.get(f"/api/documents/{doc['id']}/file")
    assert r.status_code == 200 and r.content == SLIP and r.headers["content-security-policy"] == "sandbox"
    assert client.delete(f"/api/documents/{doc['id']}").status_code == 204
    with SessionLocal() as db:
        assert db.query(StoredFile).count() == 0


def test_uploads_on_disk_still_work(client, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    signup(client)
    doc = client.post("/api/documents", data={"kind": "payslip"},
                      files={"file": ("slip.pdf", SLIP, "application/pdf")}).json()
    assert len(list(tmp_path.glob("*.pdf"))) == 1
    assert client.get(f"/api/documents/{doc['id']}/file").content == SLIP


class FakeResponse:
    def __init__(self, status, text=""):
        self.status_code, self.text = status, text


@pytest.fixture()
def brevo(monkeypatch):
    sent = []
    monkeypatch.setattr(settings, "brevo_api_key", "xkeysib-test")
    monkeypatch.setattr(settings, "smtp_from", "alerts@example.com")
    monkeypatch.setattr(settings, "smtp_host", "smtp.gmail.com")  # ignored once an API key is set
    monkeypatch.setattr(settings, "notify_customers", True)

    def post(url, **kw):
        sent.append((url, kw))
        return FakeResponse(201)

    import httpx
    monkeypatch.setattr(httpx, "post", post)
    return sent


def test_email_goes_over_https_when_smtp_is_blocked(brevo):
    r = notify.send_to(["asha@example.com"], "Update on C-123456:\r\nBcc: x@y.z", "Hello")
    assert r == {"delivered": True, "mode": "api", "error": None}
    url, kw = brevo[0]
    assert url == "https://api.brevo.com/v3/smtp/email" and kw["headers"]["api-key"] == "xkeysib-test"
    assert kw["json"]["sender"]["email"] == "alerts@example.com" and kw["json"]["to"] == [{"email": "asha@example.com"}]
    assert "\r" not in kw["json"]["subject"] and "\n" not in kw["json"]["subject"]
    assert notify.status()["smtp_host"] == "Brevo HTTPS API"


def test_a_rejected_key_is_explained_not_raised(monkeypatch, brevo):
    import httpx
    monkeypatch.setattr(httpx, "post", lambda url, **kw: FakeResponse(401, "unauthorized"))
    r = notify.send_to(["asha@example.com"], "Hi", "Hello")
    assert not r["delivered"] and "API key" in r["error"]


def test_make_admin_promotes_an_existing_account(client, monkeypatch, capsys):
    signup(client)
    monkeypatch.setattr(sys, "argv", ["make_admin", "Asha@Example.com"])
    runpy.run_module("app.make_admin", run_name="__main__")
    with SessionLocal() as db:
        assert db.query(User).filter_by(email="asha@example.com").one().role == "admin"
    monkeypatch.setattr(sys, "argv", ["make_admin", "nobody@example.com"])
    with pytest.raises(SystemExit, match="Sign in on the site once"):
        runpy.run_module("app.make_admin", run_name="__main__")


def test_without_any_email_service_the_site_says_so(client, monkeypatch):
    monkeypatch.setattr(settings, "notify_customers", True)
    monkeypatch.setattr(settings, "email_outbox", False)  # as on Render without Brevo
    assert client.get("/api/auth/providers").json()["email"] is False
    assert notify.customer_mode() == "off"
    monkeypatch.setattr(settings, "brevo_api_key", "xkeysib-test")
    assert client.get("/api/auth/providers").json()["email"] is True
