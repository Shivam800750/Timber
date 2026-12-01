"""Fraud and AML: alerts cite their evidence, narratives stay grounded, memos can't steer anything, customers are
never tipped off, and a suspicious transaction report needs two people."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.db import SessionLocal
from app.fraud import narrative, rules, simulate
from app.fraud.service import scan_customer
from app.models import FraudAlert, Transaction, User
from app.security import hash_password

from .conftest import make_staff, signup

NOTE = "Customer is a jeweller; deposits match their declared cash business and were verified with the branch."
NOW = datetime.now(timezone.utc)


def txn(ref, days_ago, amount, direction="debit", channel="UPI", who="Shop", memo="", new=False, hours=0):
    return SimpleNamespace(ref=ref, ts=NOW - timedelta(days=days_ago, hours=hours), amount=float(amount),
                           direction=direction, channel=channel, counterparty=who, memo=memo, device_new=new)


# ---------- the rules ----------

def test_structuring_fires_only_inside_the_band_and_window():
    hit = rules.structuring([txn("A", 6, 49_000, "credit", "CASH"), txn("B", 4, 48_500, "credit", "CASH"),
                             txn("C", 2, 47_000, "credit", "CASH")])
    assert len(hit) == 1 and hit[0].facts["count"] == 3 and hit[0].facts["total"] == 144_500
    assert not rules.structuring([txn("A", 6, 49_000, "credit", "CASH"), txn("B", 4, 30_000, "credit", "CASH"),
                                  txn("C", 2, 47_000, "credit", "CASH")])  # one deposit outside the band
    assert not rules.structuring([txn("A", 20, 49_000, "credit", "CASH"), txn("B", 10, 48_500, "credit", "CASH"),
                                  txn("C", 1, 47_000, "credit", "CASH")])  # too spread out


def test_pass_through_needs_most_of_the_money_to_leave_to_several_people():
    inn = txn("IN", 3, 200_000, "credit", "IMPS", "Unknown sender")
    outs = [txn(f"O{i}", 3, 45_000, who=f"Person {i}", hours=-(i + 1)) for i in range(4)]
    assert rules.pass_through([inn] + outs)
    assert not rules.pass_through([inn] + outs[:1])  # one payee only


def test_every_rule_fires_on_its_planted_pattern_and_not_on_ordinary_customers():
    import random
    rng = random.Random(1)
    for p in simulate.PATTERNS:
        txns = [SimpleNamespace(ref=f"T{i}", **t) for i, t in enumerate(simulate.transactions(rng, p, NOW))]
        assert any(h.rule == p for h in rules.scan(txns)), p
    for _ in range(20):
        txns = [SimpleNamespace(ref=f"T{i}", **t) for i, t in enumerate(simulate.transactions(rng, None, NOW))]
        assert rules.scan(txns) == []


def test_evaluation_meets_every_target():
    from app.fraud.evaluate import run
    r = run(customers=40)
    assert r["passed"] == r["total"], r["metrics"]


# ---------- narratives ----------

FACTS = {"count": 3, "total": 146000.0, "smallest": 48000.0, "largest": 49500.0, "from": "2026-11-03",
         "to": "2026-11-07", "level": 50000}
REFS = ["TXN00000001", "TXN00000004", "TXN00000007"]


def test_template_is_grounded():
    assert narrative.check(narrative.template("STRUCTURING", FACTS, REFS, "Ravi"), FACTS, REFS, "Ravi") == []


class Model:
    name = "fake"

    def __init__(self, reply):
        self.reply, self.prompts = reply, []

    def complete(self, prompt):
        self.prompts.append(prompt)
        return self.reply


def test_ai_rewrite_is_kept_only_when_every_figure_is_in_the_facts():
    good = Model('{"narrative": "Ravi made 3 cash deposits from 3 Nov 2026 to 7 Nov 2026, totalling ₹1,46,000, each '
                 'just under ₹50,000 (TXN00000001, TXN00000004, TXN00000007)."}')
    text, src = narrative.write("STRUCTURING", FACTS, REFS, "Ravi", good)
    assert src == "ai_verified" and "1,46,000" in text
    bad = Model('{"narrative": "Ravi deposited ₹2,00,000 including TXN00000099."}')
    text, src = narrative.write("STRUCTURING", FACTS, REFS, "Ravi", bad)
    assert src == "template" and "2,00,000" not in text


def test_memos_never_reach_the_ai_and_tricks_are_flagged(client):
    signup(client)
    with SessionLocal() as db:
        u = db.query(User).filter(User.email == "asha@example.com").one()
        db.add(Transaction(ref="TXN90000001", user_id=u.id, ts=NOW - timedelta(days=2), amount=300_000.0,
                           direction="credit", channel="IMPS", counterparty="Unknown sender", memo=simulate.TRICK))
        for i in range(4):
            db.add(Transaction(ref=f"TXN9000001{i}", user_id=u.id, ts=NOW - timedelta(days=2, hours=-(i + 1)),
                               amount=70_000.0, direction="debit", channel="UPI", counterparty=f"Payee {i}"))
        db.commit()
        model = Model('{"narrative": ""}')
        [alert] = scan_customer(db, u, model)
        assert alert.status == "open"                       # the memo asked for it to be closed
        assert alert.findings and alert.findings[0]["ref"] == "TXN90000001"
        assert all(simulate.TRICK not in p for p in model.prompts)  # and the AI never saw it


# ---------- the API ----------

def seed_alert(client):
    """A customer with a planted structuring pattern, scanned."""
    signup(client, email="ravi@example.com")
    with SessionLocal() as db:
        u = db.query(User).filter(User.email == "ravi@example.com").one()
        for i, amt in enumerate([49_000, 48_500, 47_500]):
            db.add(Transaction(ref=f"TXN8000000{i}", user_id=u.id, ts=NOW - timedelta(days=5 - i), amount=float(amt),
                               direction="credit", channel="CASH", counterparty="Cash deposit, branch"))
        db.commit()
        [a] = scan_customer(db, u)
        return a.id, u.id


def as_user(client, email, pw, role):
    with SessionLocal() as db:
        if not db.query(User).filter(User.email == email).first():
            db.add(User(email=email, full_name=email.split("@")[0].title(), role=role, password_hash=hash_password(pw)))
            db.commit()
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": email, "password": pw})


def test_customers_and_auditors_cannot_see_alerts(client):
    aid, _ = seed_alert(client)
    for path in ("/api/fraud/alerts", f"/api/fraud/alerts/{aid}", "/api/fraud/stats"):
        assert client.get(path).status_code == 403
    as_user(client, "aud@example.com", "AuditorPass99", "auditor")
    assert client.get("/api/fraud/alerts").status_code == 403


def test_no_customer_facing_response_mentions_an_alert(client):
    """Tipping off: nothing the customer can reach may hint they are under suspicion."""
    seed_alert(client)
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": "ravi@example.com", "password": "Sunshine2026x"})
    seen = " ".join([client.get("/api/auth/me").text, client.get("/api/applications").text,
                     client.get("/api/grievances").text, client.get("/api/documents").text,
                     client.post("/api/chat", json={"question": "Is my account under investigation for fraud?"}).text])
    for word in ("STRUCTURING", "alert", "suspicious", "investigation", "TXN8"):
        assert word.lower() not in seen.lower().replace("is my account under investigation", "")


def test_alert_detail_shows_evidence_and_a_recheck(client):
    aid, _ = seed_alert(client)
    as_user(client, "rev@example.com", "ReviewerPass99", "reviewer")
    d = client.get(f"/api/fraud/alerts/{aid}").json()
    assert d["rule"] == "STRUCTURING" and d["faithful"] is True
    assert [t["ref"] for t in d["cited"]] == ["TXN80000000", "TXN80000001", "TXN80000002"]
    assert d["narrative_source"] == "template" and "₹1,45,000" in d["narrative"]


def test_closing_needs_a_claim_and_a_reason(client):
    aid, _ = seed_alert(client)
    as_user(client, "rev@example.com", "ReviewerPass99", "reviewer")
    assert client.post(f"/api/fraud/alerts/{aid}/act", json={"action": "close", "note": NOTE}).status_code == 409
    client.post(f"/api/fraud/alerts/{aid}/claim")
    assert client.post(f"/api/fraud/alerts/{aid}/act", json={"action": "close", "note": "fine"}).status_code == 422
    assert client.post(f"/api/fraud/alerts/{aid}/act", json={"action": "close", "note": NOTE}).json()["status"] == "closed"


def test_two_investigators_cannot_take_the_same_alert(client):
    aid, _ = seed_alert(client)
    as_user(client, "rev@example.com", "ReviewerPass99", "reviewer")
    client.post(f"/api/fraud/alerts/{aid}/claim")
    as_user(client, "rev2@example.com", "ReviewerPass88", "reviewer")
    assert client.post(f"/api/fraud/alerts/{aid}/claim").status_code == 409


def test_report_needs_two_people(client):
    aid, _ = seed_alert(client)
    as_user(client, "boss@example.com", "AdminPass12345", "admin")
    client.post(f"/api/fraud/alerts/{aid}/claim")
    r = client.post(f"/api/fraud/alerts/{aid}/act", json={"action": "draft_str"})
    assert r.json()["status"] == "str_drafted"
    d = client.get(f"/api/fraud/alerts/{aid}").json()
    assert "DRAFT, NOT FILED" in d["str_draft"] and "TXN80000001" in d["str_draft"] and "tipping off" in d["str_draft"]
    r = client.post(f"/api/fraud/alerts/{aid}/act", json={"action": "approve_str"})
    assert r.status_code == 403 and "different person" in r.json()["detail"]
    as_user(client, "rev@example.com", "ReviewerPass99", "reviewer")
    assert client.post(f"/api/fraud/alerts/{aid}/act", json={"action": "approve_str"}).status_code == 403  # not admin
    as_user(client, "boss2@example.com", "AdminPass67890", "admin")
    assert client.post(f"/api/fraud/alerts/{aid}/act", json={"action": "approve_str"}).json()["status"] == "str_approved"


def test_nobody_investigates_their_own_account(client):
    aid, uid = seed_alert(client)
    with SessionLocal() as db:
        db.get(User, uid).role = "reviewer"
        db.commit()
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": "ravi@example.com", "password": "Sunshine2026x"})
    assert client.post(f"/api/fraud/alerts/{aid}/claim").status_code == 403


def test_rescanning_never_duplicates_alerts(client):
    seed_alert(client)
    as_user(client, "boss@example.com", "AdminPass12345", "admin")
    assert client.post("/api/fraud/scan").json()["new_alerts"] == 0
    with SessionLocal() as db:
        assert db.query(FraudAlert).count() == 1


def test_every_action_is_audited(client):
    aid, _ = seed_alert(client)
    as_user(client, "boss@example.com", "AdminPass12345", "admin")
    client.post(f"/api/fraud/alerts/{aid}/claim")
    client.post(f"/api/fraud/alerts/{aid}/act", json={"action": "escalate", "note": "Pattern repeats monthly."})
    kinds = client.get("/api/admin/audit-trail").json()["kinds"]
    assert {"fraud_alert_claimed", "fraud_escalate"} <= set(kinds)
    assert [a["action"] for a in client.get(f"/api/fraud/alerts/{aid}").json()["actions"]] == ["claim", "escalate"]


def test_simulator_round_trip(client):
    r = simulate.run(customers=10)
    assert r["customers"] == 10 and r["new_alerts"] >= 5
    as_user(client, "boss@example.com", "AdminPass12345", "admin")
    assert client.get("/api/admin/overview").json()["users"]["total"] == 1  # simulated customers aren't people
    c = simulate.clear()
    assert c["customers"] == 10 and c["alerts"] == r["new_alerts"]
