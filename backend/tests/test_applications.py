from .conftest import BAD, GOOD, signup


def test_decline_gives_faithful_reasons(client):
    signup(client)
    r = client.post("/api/applications", json=BAD)
    d = r.json()["decision"]
    assert r.status_code == 201 and d["outcome"] == "declined"
    assert d["reasons"] and all(x["text"] in d["letter"] for x in d["reasons"])
    assert d["protected_attributes_used"] is False
    assert abs(sum(x["impact_pct"] for x in d["reasons"]) - 100) <= 2
    assert len(d["fixes"]) == len(d["reasons"])
    if d["engine"] == "rules":
        assert {x["key"] for x in d["reasons"]} == {"dti", "util", "hist"}
    else:  # model engine: every reason must be one of the model's own SHAP drivers
        assert [x["key"] for x in d["reasons"]] == [x["feature"] for x in d["drivers"]]
        assert 0 <= d["probability"] <= 1 and d["probability"] >= d["cutoff"]


def test_approval_has_no_invented_reasons(client):
    signup(client)
    d = client.post("/api/applications", json=GOOD).json()["decision"]
    assert d["outcome"] == "approved"
    assert "pleased to approve" in d["letter"]
    if d["engine"] == "rules":
        assert d["reasons"] == []


def test_same_application_gives_the_same_decision(client):
    """Reproducibility: a customer must not see different reasons on a second submission (kit CR14)."""
    signup(client)
    a = client.post("/api/applications", json=BAD).json()["decision"]
    b = client.post("/api/applications", json=BAD).json()["decision"]
    assert a["outcome"] == b["outcome"] and a["letter"] == b["letter"]
    assert [x["key"] for x in a["reasons"]] == [x["key"] for x in b["reasons"]]


def test_credit_history_fields_are_validated(client):
    signup(client)
    assert client.post("/api/applications", json={**GOOD, "num_late_payments_24m": -1}).status_code == 422
    assert client.post("/api/applications", json={**GOOD, "num_enquiries_6m": 99}).status_code == 422
    assert client.post("/api/applications", json={**GOOD, "num_late_payments_24m": 2}).status_code == 201


def test_protected_attributes_are_rejected(client):
    signup(client)
    for f in ("religion", "gender", "caste", "marital_status", "pin_code"):
        assert client.post("/api/applications", json={**GOOD, f: "x"}).status_code == 422


def test_validation(client):
    signup(client)
    assert client.post("/api/applications", json={**GOOD, "card_balance": 999999}).status_code == 422
    assert client.post("/api/applications", json={**GOOD, "monthly_income": 0}).status_code == 422
    assert client.post("/api/applications", json={k: v for k, v in GOOD.items() if k != "monthly_income"}).status_code == 422


def test_customers_only_see_their_own_applications(client):
    signup(client)
    app_id = client.post("/api/applications", json=BAD).json()["id"]
    client.post("/api/auth/logout")
    signup(client, email="other@example.com")
    assert client.get(f"/api/applications/{app_id}").status_code == 404
    assert client.get("/api/applications").json() == []
