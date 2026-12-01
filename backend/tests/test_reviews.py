"""Human oversight: the reviewer queue, its guards, and what the customer sees afterwards."""
import pytest

from app.db import SessionLocal
from app.ml import explain as ml
from app.models import Application, DecisionReview, User
from app.services import oversight

from .conftest import BAD, GOOD, make_staff, signup

NOTE = "Income verified from payslips is higher than declared; affordability is fine on the corrected figure."


def login(client, email, pw):
    client.post("/api/auth/logout")
    return client.post("/api/auth/login", json={"email": email, "password": pw})


def customer_with_decline(client):
    signup(client)
    return client.post("/api/applications", json=BAD).json()["id"]


def as_reviewer(client, email="rev@example.com", pw="ReviewerPass99"):
    make_staff(role="reviewer", email=email, pw=pw)
    login(client, email, pw)


# ---------- customer side ----------

def test_customer_can_request_review_of_own_decline(client):
    app_id = customer_with_decline(client)
    r = client.post(f"/api/applications/{app_id}/request-review")
    assert r.status_code == 200 and r.json()["review_status"] == "pending"
    assert r.json()["review_reason"] == "customer_request"
    assert client.post(f"/api/applications/{app_id}/request-review").status_code == 409  # no duplicates


def test_cannot_request_review_of_an_approval_or_someone_elses(client):
    signup(client)
    ok_id = client.post("/api/applications", json=GOOD).json()["id"]
    assert client.post(f"/api/applications/{ok_id}/request-review").status_code == 400
    bad_id = client.post("/api/applications", json=BAD).json()["id"]
    client.post("/api/auth/logout")
    signup(client, email="other@example.com")
    assert client.post(f"/api/applications/{bad_id}/request-review").status_code == 404


@pytest.mark.skipif(not ml.available(), reason="needs the trained model")
def test_borderline_declines_are_routed_automatically():
    d = {"outcome": "declined", "probability": 0.47, "cutoff": 0.45}
    assert oversight.is_borderline(d)
    assert not oversight.is_borderline({**d, "probability": 0.88})
    assert not oversight.is_borderline({"outcome": "approved", "probability": 0.44, "cutoff": 0.45})
    assert not oversight.is_borderline({"outcome": "declined"})  # rules engine: no probability


def test_clear_decline_is_not_auto_routed(client):
    signup(client)
    a = client.post("/api/applications", json=BAD).json()
    assert a["final_outcome"] == "declined"
    if a["decision"].get("probability", 1) - a["decision"].get("cutoff", 0) >= oversight.BORDERLINE_MARGIN:
        assert a["review_status"] == "none"


# ---------- access ----------

def test_queue_is_closed_to_customers_and_auditors(client):
    customer_with_decline(client)
    assert client.get("/api/reviews/queue").status_code == 403
    email, pw = make_staff()  # auditor
    login(client, email, pw)
    assert client.get("/api/reviews/queue").status_code == 403


# ---------- the review itself ----------

def test_full_overturn_flow_and_what_the_customer_sees(client):
    app_id = customer_with_decline(client)
    client.post(f"/api/applications/{app_id}/request-review")
    as_reviewer(client)

    q = client.get("/api/reviews/queue").json()
    assert [c["id"] for c in q] == [app_id] and q[0]["reason"] == "customer_request"
    case = client.get(f"/api/reviews/{app_id}").json()
    assert case["decision"]["reasons"] and case["applicant"]["monthly_income"] == BAD["monthly_income"]

    assert client.post(f"/api/reviews/{app_id}/claim").status_code == 200
    r = client.post(f"/api/reviews/{app_id}/decide", json={"action": "overturn", "note": NOTE})
    assert r.json() == {"id": app_id, "status": "overturned", "final_outcome": "approved"}
    assert client.get("/api/reviews/queue").json() == []

    login(client, "asha@example.com", "Sunshine2026x")
    a = client.get(f"/api/applications/{app_id}").json()
    assert a["outcome"] == "declined"           # the model's decision is kept as it was
    assert a["final_outcome"] == "approved"     # the customer gets the human's decision
    assert a["review"]["note"] == NOTE and "reviewer" not in a["review"]  # note shown, reviewer identity not


def test_uphold_keeps_the_decline(client):
    app_id = customer_with_decline(client)
    client.post(f"/api/applications/{app_id}/request-review")
    as_reviewer(client)
    client.post(f"/api/reviews/{app_id}/claim")
    r = client.post(f"/api/reviews/{app_id}/decide",
                    json={"action": "uphold", "note": "Debt payments already exceed half of income; the decline stands."})
    assert r.json()["final_outcome"] == "declined" and r.json()["status"] == "upheld"


def test_must_claim_before_deciding(client):
    app_id = customer_with_decline(client)
    client.post(f"/api/applications/{app_id}/request-review")
    as_reviewer(client)
    r = client.post(f"/api/reviews/{app_id}/decide", json={"action": "overturn", "note": NOTE})
    assert r.status_code == 409 and "Claim" in r.json()["detail"]


def test_two_reviewers_cannot_take_the_same_case(client):
    app_id = customer_with_decline(client)
    client.post(f"/api/applications/{app_id}/request-review")
    as_reviewer(client)
    client.post(f"/api/reviews/{app_id}/claim")
    as_reviewer(client, email="rev2@example.com", pw="ReviewerPass88")
    assert client.post(f"/api/reviews/{app_id}/claim").status_code == 409
    assert client.post(f"/api/reviews/{app_id}/decide", json={"action": "overturn", "note": NOTE}).status_code == 409


def test_release_returns_a_case_to_the_queue(client):
    app_id = customer_with_decline(client)
    client.post(f"/api/applications/{app_id}/request-review")
    as_reviewer(client)
    client.post(f"/api/reviews/{app_id}/claim")
    assert client.post(f"/api/reviews/{app_id}/release").status_code == 200
    as_reviewer(client, email="rev2@example.com", pw="ReviewerPass88")
    assert client.post(f"/api/reviews/{app_id}/claim").status_code == 200


def test_nobody_reviews_their_own_application(client):
    as_reviewer(client)
    app_id = client.post("/api/applications", json=BAD).json()["id"]
    client.post(f"/api/applications/{app_id}/request-review")
    assert client.post(f"/api/reviews/{app_id}/claim").status_code == 403
    assert client.post(f"/api/reviews/{app_id}/decide", json={"action": "overturn", "note": NOTE}).status_code == 403


def test_a_reason_is_required(client):
    app_id = customer_with_decline(client)
    client.post(f"/api/applications/{app_id}/request-review")
    as_reviewer(client)
    client.post(f"/api/reviews/{app_id}/claim")
    for note in ("ok", " " * 40, "x" * 10):
        assert client.post(f"/api/reviews/{app_id}/decide", json={"action": "overturn", "note": note}).status_code == 422
    assert client.post(f"/api/reviews/{app_id}/decide", json={"action": "approve", "note": NOTE}).status_code == 422


def test_a_case_cannot_be_decided_twice(client):
    app_id = customer_with_decline(client)
    client.post(f"/api/applications/{app_id}/request-review")
    as_reviewer(client)
    client.post(f"/api/reviews/{app_id}/claim")
    client.post(f"/api/reviews/{app_id}/decide", json={"action": "uphold", "note": NOTE})
    assert client.post(f"/api/reviews/{app_id}/claim").status_code == 409
    assert client.post(f"/api/reviews/{app_id}/decide", json={"action": "overturn", "note": NOTE}).status_code == 409
    with SessionLocal() as db:
        assert db.query(DecisionReview).count() == 1


def test_every_step_is_in_the_audit_trail(client):
    app_id = customer_with_decline(client)
    client.post(f"/api/applications/{app_id}/request-review")
    as_reviewer(client)
    client.post(f"/api/reviews/{app_id}/claim")
    client.post(f"/api/reviews/{app_id}/decide", json={"action": "overturn", "note": NOTE})
    make_staff(role="admin", email="boss@example.com", pw="AdminPass12345")
    login(client, "boss@example.com", "AdminPass12345")
    kinds = client.get("/api/admin/audit-trail").json()["kinds"]
    assert {"review_requested", "review_claimed", "review_decided"} <= set(kinds)
    ev = client.get("/api/admin/audit-trail?event=review_decided").json()["events"][0]
    assert ev["detail"]["outcome_before"] == "declined" and ev["detail"]["outcome_after"] == "approved"


def test_assistant_reports_the_review_honestly(client):
    app_id = customer_with_decline(client)
    client.post(f"/api/applications/{app_id}/request-review")
    j = client.post("/api/chat", json={"question": "Why was my loan declined?"}).json()
    assert "A person is reviewing" in j["answer"]
    as_reviewer(client)
    client.post(f"/api/reviews/{app_id}/claim")
    client.post(f"/api/reviews/{app_id}/decide", json={"action": "overturn", "note": NOTE})
    login(client, "asha@example.com", "Sunshine2026x")
    j = client.post("/api/chat", json={"question": "Why was my loan declined?"}).json()
    assert "approved your application" in j["answer"] and NOTE in j["answer"]


# ---------- monitoring ----------

def test_stats_flag_rubber_stamping(client):
    as_reviewer(client)
    with SessionLocal() as db:
        rid = db.query(User).filter(User.email == "rev@example.com").one().id
        for _ in range(6):
            db.add(DecisionReview(application_id=1, reviewer_id=rid, action="uphold", outcome_before="declined",
                                  outcome_after="declined", note=NOTE, seconds_spent=4.0))
        db.commit()
    s = client.get("/api/reviews/stats").json()
    assert s["reviewed"] == 6 and s["overturn_rate"] == 0.0
    assert s["by_reviewer"][0]["fast_reviews"] == 6
    assert any("rubber-stamping" in f for f in s["flags"])


def test_stats_flag_a_failing_model(client):
    as_reviewer(client)
    with SessionLocal() as db:
        rid = db.query(User).filter(User.email == "rev@example.com").one().id
        for i in range(10):
            db.add(DecisionReview(application_id=1, reviewer_id=rid, action="overturn" if i < 5 else "uphold",
                                  outcome_before="declined", outcome_after="approved" if i < 5 else "declined",
                                  note=NOTE, seconds_spent=200.0))
        db.commit()
    s = client.get("/api/reviews/stats").json()
    assert s["overturn_rate"] == 0.5 and any("model may be" in f for f in s["flags"])
    assert not any("rubber-stamping" in f for f in s["flags"])


def test_admin_can_appoint_reviewers(client):
    signup(client)
    make_staff(role="admin", email="boss@example.com", pw="AdminPass12345")
    login(client, "boss@example.com", "AdminPass12345")
    with SessionLocal() as db:
        uid = db.query(User).filter(User.email == "asha@example.com").one().id
    assert client.patch(f"/api/admin/users/{uid}/role", json={"role": "reviewer"}).json()["role"] == "reviewer"
    assert "reviewer" in client.get("/api/admin/overview").json()["users"]["by_role"]
