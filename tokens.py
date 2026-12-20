"""API tokens with scopes, for scripts, Prometheus, Home Assistant and a second instance.

The single ``api_token`` (or ``WAKE_API_TOKEN``) keeps working and may do
everything. ``api_tokens`` adds named tokens that can be revoked one by one::

    api_tokens:
      homeassistant:
        token: "…"
        scopes: [status, control]
      prometheus:
        token: "…"
        scopes: [metrics]
      dmz-instance:
        token: "…"
        scopes: [peer]

Scopes:
  status   GET /status, GET /v1/state
  wake     GET /check/<service>
  metrics  GET /metrics
  control  /v1/… actions (wake, sleep, keep awake, switches) – e.g. the HACS integration
  hook     POST /hook/wake/<server> (Sonarr, Radarr, scripts)
  relay    POST /relay/wake
  peer     /peer/… (a second wake-on-demand that follows this one)
"""

from __future__ import annotations

import base64
import hmac
import re
import secrets
from dataclasses import dataclass
from typing import Any, Mapping

SCOPES = ("status", "wake", "metrics", "control", "hook", "relay", "peer")
# Without any token these stay open, as before 1.5 (only reachable from the proxy / LAN).
OPEN_WITHOUT_TOKEN = ("status", "wake", "metrics")
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_. -]{0,40}$")


class TokenError(ValueError):
    pass


@dataclass(frozen=True)
class ApiToken:
    name: str
    token: str
    scopes: frozenset[str]


def parse_tokens(raw: Any) -> tuple[ApiToken, ...]:
    if not raw:
        return ()
    if not isinstance(raw, dict):
        raise TokenError("api_tokens must map a name to {token, scopes}")
    out = []
    seen: set[str] = set()
    for name, value in raw.items():
        name = str(name).strip()
        if not _NAME_RE.match(name):
            raise TokenError(f"api_tokens: invalid name {name!r} (letters, digits, - _ . and spaces)")
        if isinstance(value, str):
            value = {"token": value, "scopes": list(SCOPES)}
        if not isinstance(value, dict):
            raise TokenError(f"api_tokens.{name} must be a mapping with token and scopes")
        token = str(value.get("token") or "").strip()
        if len(token) < 16:
            raise TokenError(f"api_tokens.{name}.token must be at least 16 characters")
        if token in seen:
            raise TokenError(f"api_tokens.{name}: the same token is used twice")
        seen.add(token)
        scopes = value.get("scopes") or []
        if isinstance(scopes, str):
            scopes = [s for s in re.split(r"[,\s]+", scopes) if s]
        scopes = {str(s).strip().lower() for s in scopes}
        unknown = scopes - set(SCOPES)
        if unknown or not scopes:
            raise TokenError(f"api_tokens.{name}.scopes must be some of {', '.join(SCOPES)}")
        out.append(ApiToken(name, token, frozenset(scopes)))
    return tuple(out)


def new_token() -> str:
    return secrets.token_urlsafe(32)


def supplied_token(headers: Mapping[str, str], args: Mapping[str, str]) -> str:
    """Token from X-Wake-Token, Authorization: Bearer / Basic (password) or ?token=."""
    value = headers.get("X-Wake-Token") or ""
    auth = headers.get("Authorization") or ""
    if not value and auth.startswith("Bearer "):
        value = auth[7:].strip()
    if not value and auth.startswith("Basic "):
        try:
            value = base64.b64decode(auth[6:]).decode("utf-8", "replace").partition(":")[2]
        except ValueError:
            value = ""
    return value or args.get("token") or ""


def check(supplied: str, scope: str, legacy: str | None, tokens: tuple[ApiToken, ...]) -> tuple[bool, str]:
    """(allowed, token name). Without any token configured only OPEN_WITHOUT_TOKEN is allowed."""
    if not legacy and not tokens:
        return scope in OPEN_WITHOUT_TOKEN, ""
    if not supplied:
        return False, ""
    if legacy and hmac.compare_digest(supplied.encode(), legacy.encode()):
        return True, "api_token"
    for t in tokens:
        if hmac.compare_digest(supplied.encode(), t.token.encode()):
            return scope in t.scopes, t.name
    return False, ""
