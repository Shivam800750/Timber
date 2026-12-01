"""Admin console: access control, the self-lockout guards, and the audit trail behind every change."""
from app.db import SessionLocal
from app.models import User

from .conftest import BAD, make_staff, signup


def as_admin(client, email="boss@example.com", pw="AdminPass12345"):
    make_staff(role="admin", email=email, pw=pw)
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": email, "password": pw})
    return client.get("/api/auth/me").json()["id"]


def customer_id(client):
    return SessionLocal().query(User).filter(User.email == "asha@example.com").one().id


def test_admin_endpoints_are_closed_to_customers_and_auditors(client):
    signup(client)
    for path in ("/api/admin/overview", "/api/admin/users", "/api/admin/grievances", "/api/admin/audit-trail"):
        assert client.get(path).status_code == 403
    email, pw = make_staff()  # auditor
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": email, "password": pw})
    assert client.get("/api/admin/users").status_code == 403


def test_overview_counts_real_activity(client):
    signup(client)
    client.post("/api/applications", json=BAD)
    client.post("/api/chat", json={"question": "Will this fund give 15% returns?"})
    client.post("/api/grievances", json={"kind": "complaint", "subject": "Mis-sold a card"})
    as_admin(client)
    o = client.get("/api/admin/overview").json()
    assert o["applications"]["total"] == 1 and o["applications"]["declined"] == 1
    assert o["assistant"]["answers"] == 1 and o["grievances"]["open"] == 1
    assert o["users"]["by_role"]["admin"] == 1 and o["users"]["total"] == 2


def test_user_list_search_and_detail(client):
    signup(client)
    client.post("/api/applications", json=BAD)
    uid = customer_id(client)
    as_admin(client)
    assert [u["email"] for u in client.get("/api/admin/users?q=asha").json()] == ["asha@example.com"]
    assert client.get("/api/admin/users?q=nobody").json() == []
    d = client.get(f"/api/admin/users/{uid}").json()
    assert d["user"]["applications"] == 1 and d["user"]["sign_in"] == "password"
    assert d["applications"][0]["outcome"] == "declined" and d["applications"][0]["reasons"]
    assert client.get("/api/admin/users/9999").status_code == 404


def test_role_change_is_recorded(client):
    signup(client)
    uid = customer_id(client)
    admin_id = as_admin(client)
    assert client.patch(f"/api/admin/users/{uid}/role", json={"role": "auditor"}).json()["role"] == "auditor"
    assert client.patch(f"/api/admin/users/{uid}/role", json={"role": "wizard"}).status_code == 422
    events = client.get("/api/admin/audit-trail?event=admin_role_change").json()["events"]
    assert events[0]["user_id"] == admin_id and events[0]["detail"]["to"] == "auditor"


def test_admin_cannot_lock_themselves_out(client):
    admin_id = as_admin(client)
    assert client.patch(f"/api/admin/users/{admin_id}/role", json={"role": "customer"}).status_code == 400
    assert client.patch(f"/api/admin/users/{admin_id}/active", json={"is_active": False}).status_code == 400
    assert client.get("/api/auth/me").json()["role"] == "admin"


def test_suspension_blocks_sign_in_but_keeps_history(client):
    signup(client)
    client.post("/api/applications", json=BAD)
    uid = customer_id(client)
    as_admin(client)
    assert client.patch(f"/api/admin/users/{uid}/active", json={"is_active": False}).json()["is_active"] is False
    assert client.get(f"/api/admin/users/{uid}").json()["user"]["applications"] == 1  # history survives
    client.post("/api/auth/logout")
    r = client.post("/api/auth/login", json={"email": "asha@example.com", "password": "Sunshine2026x"})
    assert r.status_code == 403 and "suspended" in r.json()["detail"].lower()


def test_reinstated_user_can_sign_in_again(client):
    signup(client)
    uid = customer_id(client)
    as_admin(client)
    client.patch(f"/api/admin/users/{uid}/active", json={"is_active": False})
    client.patch(f"/api/admin/users/{uid}/active", json={"is_active": True})
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json={"email": "asha@example.com", "password": "Sunshine2026x"}).status_code == 200


def test_suspended_session_stops_working_immediately(client):
    """A suspension must take effect on the next request, not when the cookie expires."""
    signup(client)
    uid = customer_id(client)
    with SessionLocal() as db:
        db.get(User, uid).is_active = False
        db.commit()
    assert client.get("/api/applications").status_code == 403


def test_grievance_workflow(client):
    signup(client)
    ref = client.post("/api/grievances", json={"kind": "complaint", "subject": "Wrong fee charged"}).json()["ref"]
    as_admin(client)
    rows = client.get("/api/admin/grievances").json()
    gid = rows[0]["id"]
    assert rows[0]["ref"] == ref and rows[0]["customer"] == "asha@example.com"
    # Resolving without saying what was done is refused: the customer is owed a reason.
    assert client.patch(f"/api/admin/grievances/{gid}", json={"status": "resolved", "resolution": "  "}).status_code == 400
    r = client.patch(f"/api/admin/grievances/{gid}", json={"status": "resolved", "resolution": "Fee refunded."})
    assert r.json()["status"] == "resolved"
    assert client.get("/api/admin/grievances?status=open").json() == []
    assert client.get("/api/admin/overview").json()["grievances"]["resolved"] == 1


def test_audit_trail_filters_and_lists_kinds(client):
    signup(client)
    as_admin(client)
    t = client.get("/api/admin/audit-trail").json()
    assert "register" in t["kinds"] and "login" in t["kinds"]
    assert all(e["event"] == "login" for e in client.get("/api/admin/audit-trail?event=login").json()["events"])
