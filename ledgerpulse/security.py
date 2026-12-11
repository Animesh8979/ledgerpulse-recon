"""Cryptographic webhook verification, formula-injection sanitization, API auth, and bounds validation."""
from __future__ import annotations

import hashlib
import hmac
import math
import re
import unicodedata
from typing import Any

MAX_SAFE_PAISE = 10**13  # 100 billion INR cap per single record (prevents integer overflow abuse)
MAX_UPLOAD_ROWS = 5000

_FORMULA_PREFIXES = ("=", "+", "-", "@")
_SIGNED_NUMBER_RE = re.compile(r"^-?\d+(?:\.\d+)?$")


def sanitize_csv_cell(value: Any) -> str:
    """Neutralize Excel/DDE CSV formula injection while keeping legitimate numeric strings intact."""
    if value is None:
        return ""
    s = str(value)
    if not s:
        return ""
    if _SIGNED_NUMBER_RE.fullmatch(s):
        return s
    probe = unicodedata.normalize("NFKC", s).lstrip()
    if s.startswith(("\t", "\r", "\n")) or probe.startswith(_FORMULA_PREFIXES):
        return "'" + s
    return s


def verify_webhook_hmac(payload_bytes: bytes, signature_hex: str, secret: str) -> bool:
    """Verify gateway webhook HMAC-SHA256 signature in constant time."""
    if not secret or not signature_hex:
        return False
    sig = signature_hex.strip().lower()
    if sig.startswith("sha256="):
        sig = sig[7:]
    expected = hmac.new(secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig)


def validate_safe_amount_paise(paise: int, *, allow_zero: bool = True) -> int:
    """Reject negative, non-finite, or absurdly large monetary values into quarantine."""
    if isinstance(paise, float) and (math.isnan(paise) or math.isinf(paise)):
        raise ValueError("Non-finite monetary value")
    val = int(paise)
    if val < 0 or (not allow_zero and val == 0):
        raise ValueError(f"Invalid monetary amount paise={val}")
    if val > MAX_SAFE_PAISE:
        raise ValueError(f"Monetary amount exceeds safe cap: {val}")
    return val


def verify_api_key(provided: str | None, expected: str | None) -> bool:
    """Constant-time API key check when server authentication is enabled."""
    if not expected:
        return True
    if not provided:
        return False
    return hmac.compare_digest(provided.strip(), expected.strip())
