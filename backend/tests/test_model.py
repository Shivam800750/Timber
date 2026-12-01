"""Tests for the trained credit model: explanation faithfulness, fairness and access control."""
import pytest

from app.ml import explain as ml

from .conftest import BAD, GOOD, make_staff, signup

pytestmark = pytest.mark.skipif(not ml.available(), reason="no trained model; run python -m app.ml.train")


def test_model_never_sees_protected_attributes():
    from app.ml.dataset import FEATURES, PROTECTED
    assert not set(PROTECTED) & set(FEATURES)


def test_explanations_are_deterministic():
    """A customer must not see different reasons on a refresh (kit CR14)."""
    f = {"monthly_income": 60000, "existing_emi": 31000, "requested_emi": 9964, "card_limit": 200000,
         "card_balance": 156000, "credit_history_months": 14, "num_late_payments_24m": 3,
         "num_enquiries_6m": 2, "tenure_months": 36}
    runs = [[d["feature"] for d in ml.score(f)["drivers"]] for _ in range(5)]
    assert all(r == runs[0] for r in runs)


def test_reasons_come_only_from_model_drivers(client):
    signup(client)
    d = client.post("/api/applications", json=BAD).json()["decision"]
    assert d["engine"] == "model" and d["outcome"] == "declined"
    assert [r["key"] for r in d["reasons"]] == [x["feature"] for x in d["drivers"]]
    assert all(r["text"] in d["letter"] for r in d["reasons"])


def test_approval_discloses_no_adverse_reasons(client):
    signup(client)
    d = client.post("/api/applications", json=GOOD).json()["decision"]
    assert d["outcome"] == "approved" and d["reasons"] == []


def test_model_card_is_staff_only_and_complete(client):
    signup(client)
    assert client.get("/api/model/card").status_code == 403
    assert client.get("/api/model/inventory").status_code == 403
    email, pw = make_staff()
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": email, "password": pw})
    c = client.get("/api/model/card").json()
    assert c["counterfactual"]["decision_flips"] == 0
    assert 0.5 < c["test"]["auc"] <= 1.0
    for attr in c["fairness"].values():
        assert attr["disparate_impact_ratio"] >= 0.8  # four-fifths rule
    assert len(client.get("/api/model/inventory").json()) == 2


def test_tampering_with_stored_reasons_is_detected(client):
    """The auditor console re-scores every application; an edited reason must not pass (kit CR01)."""
    signup(client)
    d = client.post("/api/applications", json=BAD).json()["decision"]
    f = {"monthly_income": BAD["monthly_income"], "existing_emi": BAD["existing_emi"], "requested_emi": d["emi"],
         "card_limit": BAD["card_limit"], "card_balance": BAD["card_balance"],
         "credit_history_months": BAD["credit_history_months"], "num_late_payments_24m": BAD["num_late_payments_24m"],
         "num_enquiries_6m": BAD["num_enquiries_6m"], "tenure_months": BAD["tenure_months"]}
    assert ml.verify(f, d)
    forged = {**d, "reasons": [{**d["reasons"][0], "key": "num_enquiries_6m", "text": "Made-up reason."}]}
    assert not ml.verify(f, forged)
