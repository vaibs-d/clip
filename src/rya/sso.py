"""Azure AD (Microsoft Entra ID) SSO for the control plane — stdlib only.

Optional and purely additive: every entry point is OFF unless the three
``AZURE_AD_*`` env vars are set, so this changes nothing for deployments that do
not configure it. Implements the server-side OAuth 2.0 Authorization Code flow
(the pattern in the team's AUTH_SSO guide):

    GET /v1/auth/sso-status  -> {"enabled": bool}
    GET /v1/auth/sso         -> 302 to Microsoft authorize
    GET /v1/auth/callback    -> exchange code, read the Graph profile,
                                find/provision the RWAP user, issue a session
                                token, and bounce back to the web app with
                                ?ssoToken=... (or ?ssoError=...)

No new dependency: the token exchange and Graph call use ``urllib``; the CSRF
``state`` is an HMAC-signed, short-lived blob signed with the same secret as
session tokens.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
import urllib.parse
import urllib.request
from typing import Optional

from .accounts import _b64, _session_secret, _unb64

_AUTHORITY = "https://login.microsoftonline.com"
_GRAPH_ME = "https://graph.microsoft.com/v1.0/me"
# Delegated scopes: sign-in + read the caller's own profile from Graph.
_SCOPE = "openid profile email User.Read"


def sso_config(env: Optional[dict] = None) -> Optional[dict]:
    """Return the SSO config if fully set, else None (SSO disabled)."""
    env = env if env is not None else os.environ
    cid = env.get("AZURE_AD_CLIENT_ID")
    secret = env.get("AZURE_AD_CLIENT_SECRET")
    tenant = env.get("AZURE_AD_TENANT_ID")
    if not (cid and secret and tenant):
        return None
    return {
        "client_id": cid,
        "client_secret": secret,
        "tenant_id": tenant,
        # Optional explicit redirect URI (must match the Azure App Registration
        # and the value sent on both authorize + token exchange). When blank the
        # caller derives it from the request base URL.
        "redirect_uri": (env.get("AZURE_AD_REDIRECT_URI") or "").strip(),
        # Where to bounce the browser after a successful callback. Blank => the
        # same-origin web app served at /app.
        "frontend_url": (env.get("FRONTEND_URL") or "").rstrip("/"),
    }


def sso_enabled(env: Optional[dict] = None) -> bool:
    return sso_config(env) is not None


# ---- CSRF state (signed, short-lived) ---------------------------------------

def _sign(body: str) -> str:
    return hmac.new(_session_secret().encode(), body.encode(), hashlib.sha256).hexdigest()


def issue_state(ttl_seconds: int = 600, now: Optional[int] = None) -> str:
    """An opaque, HMAC-signed state parameter (defends the callback against CSRF)."""
    now = int(now if now is not None else time.time())
    payload = {"n": secrets.token_urlsafe(12), "iat": now, "exp": now + ttl_seconds}
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    return f"{body}.{_sign(body)}"


def verify_state(state: Optional[str], now: Optional[int] = None) -> bool:
    if not state or "." not in state:
        return False
    body, sig = state.rsplit(".", 1)
    if not hmac.compare_digest(sig, _sign(body)):
        return False
    try:
        payload = json.loads(_unb64(body))
    except Exception:
        return False
    return payload.get("exp", 0) >= int(now if now is not None else time.time())


# ---- OAuth flow -------------------------------------------------------------

def authorize_url(config: dict, state: str, redirect_uri: str) -> str:
    q = urllib.parse.urlencode({
        "client_id": config["client_id"],
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "response_mode": "query",
        "scope": _SCOPE,
        "state": state,
    })
    return f"{_AUTHORITY}/{config['tenant_id']}/oauth2/v2.0/authorize?{q}"


def _post_form(url: str, form: dict, timeout: float = 15.0) -> dict:
    data = urllib.parse.urlencode(form).encode()
    req = urllib.request.Request(
        url, data=data, method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded",
                 "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (fixed hosts)
        return json.loads(r.read().decode())


def exchange_code(config: dict, code: str, redirect_uri: str) -> dict:
    """Swap the authorization code for Microsoft tokens."""
    url = f"{_AUTHORITY}/{config['tenant_id']}/oauth2/v2.0/token"
    return _post_form(url, {
        "client_id": config["client_id"],
        "client_secret": config["client_secret"],
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "scope": _SCOPE,
    })


def fetch_profile(ms_access_token: str, timeout: float = 15.0) -> dict:
    """Read the signed-in user's Graph profile → {email, name, oid}."""
    req = urllib.request.Request(
        _GRAPH_ME,
        headers={"Authorization": "Bearer " + ms_access_token,
                 "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (fixed host)
        p = json.loads(r.read().decode())
    email = (p.get("mail") or p.get("userPrincipalName") or "").strip().lower()
    return {"email": email, "name": p.get("displayName") or "", "oid": p.get("id") or ""}
