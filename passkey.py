"""Passkeys (WebAuthn) for the dashboard's password login: Face ID, Touch ID, Windows Hello, a security key.

After a normal password login, Settings → Passkeys → "Add passkey" stores a
passkey for this browser or phone. From then on the login screen offers
"Sign in with a passkey". The password keeps working. Passkeys need HTTPS (or
http://localhost) and are bound to the host name you use to open the dashboard;
behind a proxy that rewrites the host, set DASHBOARD_ORIGIN=https://wake.example.com.
"""

from __future__ import annotations

import json
import os
from typing import Any
from urllib.parse import urlsplit

RP_NAME = "wake-on-demand"
USER_ID = b"wake-on-demand-admin"


class PasskeyError(ValueError):
    pass


def _lib():
    try:
        import webauthn  # noqa: PLC0415 - optional at import time, so tests without it still run
        from webauthn.helpers import base64url_to_bytes, bytes_to_base64url, options_to_json
        from webauthn.helpers import structs
    except ImportError as err:  # pragma: no cover - the image always has it
        raise PasskeyError("Passkeys need the Python package 'webauthn' (pip install webauthn)") from err
    return webauthn, structs, options_to_json, base64url_to_bytes, bytes_to_base64url


def origin_of(req: Any) -> tuple[str, str]:
    """(origin, rp_id) as the browser sees the dashboard."""
    fixed = (os.environ.get("DASHBOARD_ORIGIN") or "").strip().rstrip("/")
    if fixed:
        parts = urlsplit(fixed)
        return f"{parts.scheme}://{parts.netloc}", parts.hostname or ""
    proto = (req.headers.get("X-Forwarded-Proto") or req.scheme or "http").split(",")[0].strip()
    host = (req.headers.get("X-Forwarded-Host") or req.host or "").split(",")[0].strip()
    hostname = urlsplit(f"//{host}").hostname or ""
    return f"{proto}://{host}", hostname


def registration_options(req: Any, existing: list[dict]) -> tuple[str, bytes]:
    webauthn, structs, to_json, b64dec, _ = _lib()
    _, rp_id = origin_of(req)
    opts = webauthn.generate_registration_options(
        rp_id=rp_id, rp_name=RP_NAME, user_id=USER_ID, user_name="admin", user_display_name="wake-on-demand admin",
        exclude_credentials=[structs.PublicKeyCredentialDescriptor(id=b64dec(p["id"])) for p in existing],
        authenticator_selection=structs.AuthenticatorSelectionCriteria(
            resident_key=structs.ResidentKeyRequirement.PREFERRED,
            user_verification=structs.UserVerificationRequirement.PREFERRED))
    return to_json(opts), opts.challenge


def verify_registration(req: Any, credential: dict, challenge: bytes) -> tuple[str, bytes, int]:
    webauthn, _, _, _, b64enc = _lib()
    origin, rp_id = origin_of(req)
    try:
        res = webauthn.verify_registration_response(credential=json.dumps(credential), expected_challenge=challenge,
                                                    expected_origin=origin, expected_rp_id=rp_id)
    except Exception as err:  # noqa: BLE001 - the library raises several types
        raise PasskeyError(f"Passkey not accepted: {err}") from None
    return b64enc(res.credential_id), res.credential_public_key, res.sign_count


def authentication_options(req: Any, existing: list[dict]) -> tuple[str, bytes]:
    webauthn, structs, to_json, b64dec, _ = _lib()
    _, rp_id = origin_of(req)
    opts = webauthn.generate_authentication_options(
        rp_id=rp_id, allow_credentials=[structs.PublicKeyCredentialDescriptor(id=b64dec(p["id"])) for p in existing],
        user_verification=structs.UserVerificationRequirement.PREFERRED)
    return to_json(opts), opts.challenge


def verify_authentication(req: Any, credential: dict, challenge: bytes, stored: dict) -> int:
    webauthn, _, _, _, _ = _lib()
    origin, rp_id = origin_of(req)
    try:
        res = webauthn.verify_authentication_response(
            credential=json.dumps(credential), expected_challenge=challenge, expected_rp_id=rp_id,
            expected_origin=origin, credential_public_key=stored["public_key"],
            credential_current_sign_count=stored["sign_count"])
    except Exception as err:  # noqa: BLE001
        raise PasskeyError(f"Passkey not accepted: {err}") from None
    return res.new_sign_count
