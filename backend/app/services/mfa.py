"""Two-step sign-in: a password, then a 6-digit code.

The code comes from an authenticator app (TOTP, RFC 6238: 30-second steps,
6 digits, SHA-1, as Google and Microsoft Authenticator expect), or by email
as a backup, or is one of 10 single-use recovery codes. The app secret is
encrypted at rest; recovery and email codes are stored hashed.

Who must use it: YGT's own team, every company's account owner and admins,
and everyone in a company that switched on "require for everyone". They're
asked to set it up at their next sign-in (enforced in app/api/deps.py)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from app.core.config import settings
from app.core.crypto import decrypt, encrypt
from app.core.exceptions import AppError
from app.models.enums import UserRole

STEP = 30
DIGITS = 6
WINDOW = 1  # a code from the step before or after also works (clock drift)
RECOVERY_CODES = 10
EMAIL_CODE_MINUTES = 10
LOCK_AFTER = 8  # wrong codes in a row
LOCK_MINUTES = 15
REMEMBER_DAYS = 30
# "Set up later": from the first time they're asked, this long before it's required.
GRACE_DAYS = 14


def _now() -> datetime:
    return datetime.now(timezone.utc)


def enforced() -> bool:
    """On every server; locally only when asked (MFA_ENFORCE=true), so the
    demo account and test scripts can sign in straight away."""
    if settings.MFA_ENFORCE is not None:
        return settings.MFA_ENFORCE
    return settings.ENVIRONMENT != "development"


def grace_until(user) -> datetime | None:
    """When "Set up later" stops being offered (None: not asked yet)."""
    return user.mfa_setup_due_at + timedelta(days=GRACE_DAYS) if user.mfa_setup_due_at else None


def setup_overdue(user) -> bool:
    """Asked more than GRACE_DAYS ago and still not set up: required now."""
    until = grace_until(user)
    return until is not None and not user.mfa_enabled and until <= _now()


def required_for(user, company) -> bool:
    """Must this person use two-step sign-in?"""
    if not enforced():
        return False
    return bool(
        user.is_platform_admin
        or user.is_account_owner
        or user.role == UserRole.ADMIN
        or (company is not None and company.require_mfa_all)
    )


# ---------------------------------------------------------------- authenticator


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def setup_uri(secret: str, email: str) -> str:
    """What the QR code holds: authenticator apps read it to add YGT."""
    label = quote(f"YGT:{email}", safe=":@")
    return f"otpauth://totp/{label}?secret={secret}&issuer=YGT&algorithm=SHA1&digits={DIGITS}&period={STEP}"


def _code_at(secret: str, step: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % (10**DIGITS)
    return f"{number:0{DIGITS}d}"


def current_code(secret: str, at: float | None = None) -> str:
    """The code an authenticator app shows now (tests use it)."""
    return _code_at(secret, int((at or time.time()) // STEP))


def match_step(secret: str, code: str, after_step: int | None, at: float | None = None) -> int | None:
    """The step this code belongs to, if it's right and not used before."""
    code = (code or "").strip().replace(" ", "")
    if len(code) != DIGITS or not code.isdigit():
        return None
    now = int((at or time.time()) // STEP)
    for step in range(now - WINDOW, now + WINDOW + 1):
        if after_step is not None and step <= after_step:
            continue
        if hmac.compare_digest(_code_at(secret, step), code):
            return step
    return None


def secret_of(user) -> str | None:
    return decrypt(user.mfa_secret) if user.mfa_secret else None


def pending_secret_of(user) -> str | None:
    return decrypt(user.mfa_pending_secret) if user.mfa_pending_secret else None


def store(value: str) -> str:
    return encrypt(value)


# ---------------------------------------------------------------- recovery and email codes


def _hash(kind: str, value: str) -> str:
    return hmac.new(settings.JWT_SECRET.encode(), f"mfa-{kind}:{value}".encode(), hashlib.sha256).hexdigest()


def new_recovery_codes() -> tuple[list[str], list[str]]:
    """(codes to show once, hashes to keep). Codes look like 7kq2-9xmd."""
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    codes = ["".join(secrets.choice(alphabet) for _ in range(4)) + "-" + "".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(RECOVERY_CODES)]
    return codes, [_hash("recovery", c) for c in codes]


def use_recovery_code(user, code: str) -> bool:
    wanted = _hash("recovery", (code or "").strip().lower().replace(" ", ""))
    left = list(user.mfa_recovery_codes or [])
    for stored in left:
        if hmac.compare_digest(stored, wanted):
            left.remove(stored)
            user.mfa_recovery_codes = left
            return True
    return False


def new_email_code(user) -> str:
    code = f"{secrets.randbelow(10**DIGITS):0{DIGITS}d}"
    user.mfa_email_code_hash = _hash(f"email:{user.id}", code)
    user.mfa_email_code_expires_at = _now() + timedelta(minutes=EMAIL_CODE_MINUTES)
    return code


def use_email_code(user, code: str) -> bool:
    if not user.mfa_email_code_hash or not user.mfa_email_code_expires_at or user.mfa_email_code_expires_at < _now():
        return False
    if hmac.compare_digest(user.mfa_email_code_hash, _hash(f"email:{user.id}", (code or "").strip())):
        user.mfa_email_code_hash = None
        user.mfa_email_code_expires_at = None
        return True
    return False


# ---------------------------------------------------------------- checking a code


def check(user, method: str, code: str) -> None:
    """Accepts the code for this person or raises. Wrong codes count; after
    LOCK_AFTER in a row they wait LOCK_MINUTES."""
    if user.mfa_locked_until and user.mfa_locked_until > _now():
        raise AppError("Too many wrong codes. Wait 15 minutes, then try again.", "MFA_LOCKED", 429)
    ok = False
    if method == "totp":
        secret = secret_of(user)
        step = match_step(secret, code, user.mfa_last_step) if secret else None
        if step is not None:
            user.mfa_last_step = step
            ok = True
    elif method == "email":
        ok = use_email_code(user, code)
    elif method == "recovery":
        ok = use_recovery_code(user, code)
    if ok:
        user.mfa_failures = 0
        user.mfa_locked_until = None
        return
    user.mfa_failures = (user.mfa_failures or 0) + 1
    if user.mfa_failures >= LOCK_AFTER:
        user.mfa_failures = 0
        user.mfa_locked_until = _now() + timedelta(minutes=LOCK_MINUTES)
    raise AppError("That code isn't right. Check it and try again.", "MFA_CODE_INVALID", 401)


def device_hash(device_id: str | None) -> str | None:
    if not device_id or len(device_id) > 100:
        return None
    return hashlib.sha256(f"device:{device_id}".encode()).hexdigest()


def device_label(user_agent: str | None) -> str:
    """"Chrome on Windows", "Safari on iPhone": enough to recognise it."""
    ua = user_agent or ""
    browser = next((name for key, name in (("Edg/", "Edge"), ("OPR/", "Opera"), ("SamsungBrowser", "Samsung Internet"), ("Firefox/", "Firefox"), ("Chrome/", "Chrome"), ("Safari/", "Safari")) if key in ua), "A browser")
    system = next((name for key, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows"), ("Mac OS X", "Mac"), ("Linux", "Linux")) if key in ua), "")
    return f"{browser} on {system}" if system else browser
