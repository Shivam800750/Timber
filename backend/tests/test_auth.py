from .conftest import make_staff, signup


def test_register_sets_httponly_cookie_and_me_works(client):
    r = signup(client)
    assert r.status_code == 201 and r.json()["role"] == "customer"
    assert "httponly" in r.headers["set-cookie"].lower()
    assert "password" not in r.text
    assert client.get("/api/auth/me").json()["email"] == "asha@example.com"


def test_duplicate_email_and_weak_password(client):
    signup(client)
    assert signup(client).status_code == 409
    assert signup(client, email="b@example.com", pw="short1").status_code == 422
    assert signup(client, email="c@example.com", pw="onlylettersnodigits").status_code == 422


def test_cannot_self_register_as_admin(client):
    r = client.post("/api/auth/register", json={"email": "x@example.com", "full_name": "Xi Xi", "password": "Sunshine2026x", "role": "admin"})
    assert r.status_code == 422


def test_login_logout_flow(client):
    signup(client)
    client.post("/api/auth/logout")
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/auth/login", json={"email": "asha@example.com", "password": "wrong-password1"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "ASHA@example.com", "password": "Sunshine2026x"}).status_code == 200
    assert client.get("/api/auth/me").status_code == 200


def test_unknown_email_and_wrong_password_look_the_same(client):
    signup(client)
    a = client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "Whatever12345"})
    b = client.post("/api/auth/login", json={"email": "asha@example.com", "password": "Whatever12345"})
    assert a.status_code == b.status_code == 401 and a.json() == b.json()


def test_login_is_rate_limited(client):
    signup(client)
    codes = [client.post("/api/auth/login", json={"email": "asha@example.com", "password": "bad-password-1"}).status_code for _ in range(7)]
    assert codes[:5] == [401] * 5 and 429 in codes[5:]


def test_protected_routes_need_login_and_role(client):
    assert client.get("/api/applications").status_code == 401
    signup(client)
    assert client.get("/api/audit/stats").status_code == 403
    email, pw = make_staff()
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": email, "password": pw})
    assert client.get("/api/audit/stats").status_code == 200


def test_tampered_token_rejected(client):
    signup(client)
    client.cookies.set("access_token", "not.a.token")
    assert client.get("/api/auth/me").status_code == 401


def test_reserved_demo_domains_are_accepted(client):
    """Seeded staff accounts use .test, which strict validators reject as a reserved name."""
    assert signup(client, email="auditor@clearbank.test", pw="AuditorPass99").status_code == 201
    client.post("/api/auth/logout")
    r = client.post("/api/auth/login", json={"email": "AUDITOR@CLEARBANK.TEST", "password": "AuditorPass99"})
    assert r.status_code == 200 and r.json()["email"] == "auditor@clearbank.test"


def test_malformed_emails_still_rejected(client):
    for bad in ("not-an-email", "a@", "@b.com", "a b@c.com"):
        assert client.post("/api/auth/login", json={"email": bad, "password": "Whatever12345"}).status_code == 422
