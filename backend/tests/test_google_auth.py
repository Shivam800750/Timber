"""Google sign-in: the flow, and the attacks it has to survive."""
import pytest

from app.config import settings
from app.db import SessionLocal
from app.models import User
from app.security import hash_password
from app.services import google_oauth

from .conftest import signup

PROFILE = {"sub": "google-123", "email": "asha@example.com", "email_verified": True, "name": "Asha Verma"}


@pytest.fixture()
def google(monkeypatch):
    monkeypatch.setattr(settings, "google_client_id", "test-client-id")
    monkeypatch.setattr(settings, "google_client_secret", "test-secret")
    calls = {}

    def fake_exchange(code):
        calls["code"] = code
        return calls.get("profile", PROFILE)

    monkeypatch.setattr(google_oauth, "exchange", fake_exchange)
    return calls


def start(client):
    r = client.get("/api/auth/google/start", follow_redirects=False)
    return r, client.cookies.get("g_state")


def test_hidden_until_configured(client):
    p = client.get("/api/auth/providers").json()
    assert p["password"] is True and p["google"] is False
    assert client.get("/api/auth/google/start", follow_redirects=False).status_code == 404
    assert client.get("/api/auth/google/callback?code=x&state=y", follow_redirects=False).status_code == 404


def test_advertised_when_configured(client, google):
    assert client.get("/api/auth/providers").json()["google"] is True


def test_start_redirects_to_google_with_state(client, google):
    r, state = start(client)
    assert r.status_code == 307 and state
    loc = r.headers["location"]
    assert loc.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert "client_id=test-client-id" in loc and f"state={state}" in loc
    assert "scope=openid+email+profile" in loc
    assert "httponly" in r.headers["set-cookie"].lower()


def test_first_sign_in_creates_account_and_session(client, google):
    _, state = start(client)
    r = client.get(f"/api/auth/google/callback?code=abc&state={state}", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"].rstrip("/") == settings.frontend_url.rstrip("/")
    assert google["code"] == "abc"
    me = client.get("/api/auth/me").json()
    assert me["email"] == "asha@example.com" and me["full_name"] == "Asha Verma" and me["role"] == "customer"


def test_second_sign_in_reuses_the_same_account(client, google):
    for _ in range(2):
        _, state = start(client)
        client.get(f"/api/auth/google/callback?code=abc&state={state}", follow_redirects=False)
    with SessionLocal() as db:
        assert db.query(User).filter(User.email == "asha@example.com").count() == 1


def test_google_links_to_an_existing_password_account(client, google):
    signup(client)  # same email, with a password
    client.post("/api/auth/logout")
    _, state = start(client)
    client.get(f"/api/auth/google/callback?code=abc&state={state}", follow_redirects=False)
    with SessionLocal() as db:
        u = db.query(User).filter(User.email == "asha@example.com").one()
        assert u.google_sub == "google-123" and u.password_hash  # password still works too


def test_email_change_follows_the_google_account_not_the_address(client, google):
    _, state = start(client)
    client.get(f"/api/auth/google/callback?code=abc&state={state}", follow_redirects=False)
    google["profile"] = {**PROFILE, "email": "asha.new@example.com"}
    _, state = start(client)
    client.get(f"/api/auth/google/callback?code=abc&state={state}", follow_redirects=False)
    with SessionLocal() as db:
        assert db.query(User).count() == 1  # matched on sub, not a second account


def test_unverified_email_cannot_take_over_an_account(client, google):
    signup(client)
    client.post("/api/auth/logout")
    google["profile"] = {**PROFILE, "email_verified": False}
    _, state = start(client)
    r = client.get(f"/api/auth/google/callback?code=abc&state={state}", follow_redirects=False)
    assert "error=unverified" in r.headers["location"]
    assert client.get("/api/auth/me").status_code == 401
    with SessionLocal() as db:
        assert db.query(User).filter(User.email == "asha@example.com").one().google_sub is None


def test_forged_or_missing_state_is_rejected(client, google):
    start(client)
    for bad in ("wrong-state", ""):
        r = client.get(f"/api/auth/google/callback?code=abc&state={bad}", follow_redirects=False)
        assert "error=state" in r.headers["location"]
        assert client.get("/api/auth/me").status_code == 401


def test_cancelling_at_google_returns_cleanly(client, google):
    _, state = start(client)
    r = client.get(f"/api/auth/google/callback?error=access_denied&state={state}", follow_redirects=False)
    assert "error=cancelled" in r.headers["location"]
    assert client.get("/api/auth/me").status_code == 401


def test_google_outage_does_not_sign_anyone_in(client, google, monkeypatch):
    import httpx

    def boom(code):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(google_oauth, "exchange", boom)
    _, state = start(client)
    r = client.get(f"/api/auth/google/callback?code=abc&state={state}", follow_redirects=False)
    assert "error=google_unavailable" in r.headers["location"]
    assert client.get("/api/auth/me").status_code == 401


def test_google_only_account_cannot_be_opened_with_a_password(client, google):
    _, state = start(client)
    client.get(f"/api/auth/google/callback?code=abc&state={state}", follow_redirects=False)
    client.post("/api/auth/logout")
    for pw in ("", "anything12345", "x"):
        assert client.post("/api/auth/login", json={"email": "asha@example.com", "password": pw}).status_code in (401, 422)


def test_google_cannot_grant_staff_roles(client, google):
    with SessionLocal() as db:
        db.add(User(email="boss@example.com", full_name="Boss", role="admin", password_hash=hash_password("AdminPass123")))
        db.commit()
    google["profile"] = {**PROFILE, "email": "boss@example.com", "sub": "google-999"}
    _, state = start(client)
    client.get(f"/api/auth/google/callback?code=abc&state={state}", follow_redirects=False)
    # Linking must not change an existing role, and a new Google account is always a customer.
    assert client.get("/api/auth/me").json()["role"] == "admin"
