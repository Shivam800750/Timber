"""Google sign-in, authorization code flow.

The browser never sees a token. Google redirects back to this API, the API exchanges the code server-side using
the client secret, reads the profile, and sets the same httpOnly session cookie that password sign-in sets.
"""
from __future__ import annotations

import secrets
from urllib.parse import urlencode

import httpx

from ..config import settings

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://www.googleapis.com/oauth2/v3/userinfo"
STATE_COOKIE = "g_state"


def new_state() -> str:
    return secrets.token_urlsafe(24)


def auth_url(state: str) -> str:
    return AUTH_URL + "?" + urlencode({
        "client_id": settings.google_client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "prompt": "select_account",
    })


def exchange(code: str) -> dict:
    """Swap the one-time code for tokens, then read the profile. Both calls go directly to Google over TLS."""
    r = httpx.post(TOKEN_URL, data={
        "code": code, "client_id": settings.google_client_id, "client_secret": settings.google_client_secret,
        "redirect_uri": settings.google_redirect_uri, "grant_type": "authorization_code"}, timeout=15)
    r.raise_for_status()
    access = r.json()["access_token"]
    u = httpx.get(USERINFO_URL, headers={"Authorization": f"Bearer {access}"}, timeout=15)
    u.raise_for_status()
    return u.json()
