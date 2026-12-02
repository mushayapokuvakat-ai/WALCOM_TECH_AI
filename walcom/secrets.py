"""Secret storage.

On Windows the API key is encrypted with DPAPI, which ties it to the current
Windows user account: copying settings.json to another machine or account
yields nothing usable. Elsewhere we fall back to plain base64 (Phase 1 is
Windows-only; this keeps the module importable for tests).
"""
from __future__ import annotations

import base64
import sys

_ENTROPY = b"walcom-api-key-v1"


def protect(plaintext: str) -> str:
    if not plaintext:
        return ""
    data = plaintext.encode("utf-8")
    if sys.platform == "win32":
        import win32crypt  # type: ignore

        data = win32crypt.CryptProtectData(data, "WALCOM", _ENTROPY, None, None, 0)
        return "dpapi:" + base64.b64encode(data).decode("ascii")
    return "b64:" + base64.b64encode(data).decode("ascii")


def unprotect(token: str) -> str:
    if not token:
        return ""
    try:
        kind, _, payload = token.partition(":")
        raw = base64.b64decode(payload)
        if kind == "dpapi":
            import win32crypt  # type: ignore

            _desc, raw = win32crypt.CryptUnprotectData(raw, _ENTROPY, None, None, 0)
        return raw.decode("utf-8")
    except Exception:
        return ""
