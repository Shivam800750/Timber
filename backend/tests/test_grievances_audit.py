from .conftest import BAD, make_staff, signup


def test_grievance_flow_and_ownership(client):
    signup(client)
    chat = client.post("/api/chat", json={"question": "Is there a charge to prepay my home loan?"}).json()
    r = client.post("/api/grievances", json={"kind": "wrong_answer", "subject": "Answer looks wrong", "chat_log_id": chat["id"]})
    assert r.status_code == 201 and r.json()["ref"].startswith("FLG-")
    assert len(client.get("/api/grievances").json()) == 1
    client.post("/api/auth/logout")
    signup(client, email="other@example.com")
    assert client.post("/api/grievances", json={"kind": "complaint", "subject": "Steal a chat", "chat_log_id": chat["id"]}).status_code == 404
    assert client.post("/api/grievances", json={"kind": "bogus", "subject": "Bad kind"}).status_code == 422


def test_auditor_console(client):
    signup(client)
    client.post("/api/applications", json=BAD)
    client.post("/api/chat", json={"question": "Which mutual fund should I buy?"})
    client.post("/api/chat", json={"question": "What is the weather in Delhi?"})
    client.post("/api/grievances", json={"kind": "wrong_answer", "subject": "Wrong answer here"})
    client.post("/api/auth/logout")
    email, pw = make_staff()
    client.post("/api/auth/login", json={"email": email, "password": pw})
    s = client.get("/api/audit/stats").json()
    assert s["applications"] == 1 and s["reason_faithfulness"]["mismatches"] == []
    assert s["routes"]["declined_oos"] == 1 and s["abstention_rate"] == 0.5 and s["wrong_answer_flags"] == 1
    events = {e["event"] for e in client.get("/api/audit/events").json()}
    assert {"register", "decision", "chat", "grievance", "login"} <= events
    assert client.get("/api/audit/chats").json()[0]["corpus"]


def test_selftests_all_pass(client):
    email, pw = make_staff()
    client.post("/api/auth/login", json={"email": email, "password": pw})
    results = client.post("/api/audit/run-tests").json()
    assert len(results) >= 10
    assert [r for r in results if r["status"] != "pass"] == []


def test_security_headers(client):
    r = client.get("/api/health")
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
