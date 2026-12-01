"""The audit evidence pack: generated from live data, stored byte for byte, and checkable."""
import io

from pypdf import PdfReader

from app.db import SessionLocal
from app.models import AuditEvent

from .conftest import BAD, make_staff, signup


def login(client, email, pw):
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": email, "password": pw})


def test_only_auditors_and_admins(client):
    signup(client)
    assert client.post("/api/evidence/packs").status_code == 403
    e, pw = make_staff("reviewer", "rev@example.com", "ReviewPass1234")
    login(client, e, pw)
    assert client.get("/api/evidence/packs").status_code == 403


def test_generate_download_and_check(client):
    signup(client)
    client.post("/api/applications", json=BAD)
    e, pw = make_staff()
    login(client, e, pw)
    p = client.post("/api/evidence/packs").json()
    assert p["intact"] and p["summary"]["controls"] >= 15 and len(p["sha256"]) == 64

    pdf = client.get(f"/api/evidence/packs/{p['id']}/pdf")
    assert pdf.headers["content-type"] == "application/pdf" and pdf.content.startswith(b"%PDF")
    text = " ".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf.content)).pages)
    for section in ("AI system evidence pack", "Controls", "Credit decisions", "Customer assistant", "Document reading",
                    "Fraud and AML monitoring", "Drift monitoring", "Human oversight", "Data rights",
                    "Limits of this evidence", p["summary"]["evidence_fingerprint"]):
        assert section in text, section
    assert "1 of 1 stored decisions" in text  # the Hindi parity check covered the real application

    ok = client.post("/api/evidence/check", files={"file": ("pack.pdf", pdf.content, "application/pdf")}).json()
    assert ok["genuine"] and ok["pack_id"] == p["id"]
    edited = client.post("/api/evidence/check", files={"file": ("pack.pdf", pdf.content + b"\n", "application/pdf")}).json()
    assert not edited["genuine"]

    with SessionLocal() as db:
        ev = db.query(AuditEvent).filter_by(event="evidence_pack_generated").one()
        assert ev.detail["sha256"] == p["sha256"]
    assert [x["id"] for x in client.get("/api/evidence/packs").json()] == [p["id"]]


def test_a_failing_evaluation_shows_up_as_a_control_not_met(client, monkeypatch):
    from app.fraud import evaluate
    real = evaluate.run

    def broken(*a, **k):
        r = real(*a, **k)
        r["metrics"]["detection_rate"] = {**r["metrics"]["detection_rate"], "value": 0.5, "pass": False}
        r["passed"] -= 1
        return r

    monkeypatch.setattr(evaluate, "run", broken)
    e, pw = make_staff("admin", "boss@example.com", "AdminPass12345")
    login(client, e, pw)
    p = client.post("/api/evidence/packs").json()
    assert "FR01 / FR02 (not met)" in p["summary"]["attention"]
