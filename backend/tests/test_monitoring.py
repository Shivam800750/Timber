"""Drift monitoring: the index behaves like a PSI should, the dashboard notices a real shift, and it refuses to
judge on too little data."""
import numpy as np

from app.db import SessionLocal
from app.models import Application
from app.monitoring import drift, simulate

from .conftest import BAD, make_staff, signup


def as_auditor(client):
    make_staff()
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": "aud@example.com", "password": "AuditorPass99"})


def test_psi_is_zero_for_identical_and_grows_with_shift():
    e = np.array([0.25, 0.25, 0.25, 0.25])
    assert drift.psi(e, e) == 0
    mild = drift.psi(e, np.array([0.3, 0.25, 0.25, 0.2]))
    strong = drift.psi(e, np.array([0.7, 0.2, 0.05, 0.05]))
    assert 0 < mild < drift.STABLE < drift.WATCH < strong


def test_every_feature_has_ranges_that_cover_the_training_data():
    for f, r in drift.reference().items():
        assert len(r["labels"]) == len(r["expected"]) and abs(sum(r["expected"]) - 1) < 1e-9
        assert "–0" not in "".join(r["labels"][:1]), f"{f}: first range label is malformed"


def test_dashboard_is_staff_only(client):
    signup(client)
    assert client.get("/api/monitoring").status_code == 403


def test_too_few_applications_is_reported_not_judged(client):
    signup(client)
    client.post("/api/applications", json=BAD)
    as_auditor(client)
    r = client.get("/api/monitoring?days=30").json()
    assert r["applications"] == 1 and r["drift"]["status"] == "insufficient"
    assert len(r["series"]) == 31 and sum(d["applications"] for d in r["series"]) == 1


def test_applicants_like_the_training_data_look_stable(client):
    simulate.run(count=150, days=20, shift="none")
    as_auditor(client)
    r = client.get("/api/monitoring").json()
    assert r["simulated_applications"] == 150
    assert r["drift"]["status"] in ("stable", "watch")
    assert max(f["psi"] for f in r["drift"]["features"]) < drift.WATCH


def test_a_rise_in_debt_is_detected_on_the_right_features(client):
    simulate.run(count=150, days=20, shift="debt_rise")
    as_auditor(client)
    d = client.get("/api/monitoring").json()["drift"]
    assert d["status"] == "shifted"
    top = {f["feature"] for f in d["features"][:2]}
    assert "existing_emi" in top  # the feature that actually moved is the one flagged
    income = next(f for f in d["features"] if f["feature"] == "monthly_income")
    assert income["status"] == "stable"  # and an untouched feature is not


def test_window_filters_everything(client):
    simulate.run(count=60, days=60, shift="none")
    as_auditor(client)
    week = client.get("/api/monitoring?days=7").json()
    quarter = client.get("/api/monitoring?days=90").json()
    assert week["applications"] < quarter["applications"] == 60
    assert len(week["series"]) == 8


def test_simulated_traffic_stays_out_of_the_review_queue_and_can_be_cleared(client):
    simulate.run(count=60, days=10, shift="debt_rise")
    with SessionLocal() as db:
        assert db.query(Application).filter(Application.review_status == "pending").count() == 0
    assert simulate.clear() == 60
    with SessionLocal() as db:
        assert db.query(Application).count() == 0


def test_demo_traffic_account_is_not_counted_as_a_person(client):
    from app.monitoring import simulate
    from .conftest import make_staff
    simulate.run(count=5, days=3, shift="none")
    make_staff(role="admin", email="boss@example.com", pw="AdminPass12345")
    client.post("/api/auth/login", json={"email": "boss@example.com", "password": "AdminPass12345"})
    u = client.get("/api/admin/overview").json()["users"]
    assert u["total"] == 1 and u["suspended"] == 0
