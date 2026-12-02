"""Two-step sign-in: owners and admins must set it up at their next sign-in
(and everyone, if their company says so); a code from an authenticator app,
an emailed code or a recovery code finishes signing in; a computer can be
remembered for 30 days; wrong codes lock the account for a while; admins
reset it for someone who lost their phone. Also: the devices someone is
signed in on, and the email about a sign-in from a new one."""
import time
import uuid

import pytest

from app.core.config import settings
from app.services import mfa

from .conftest import mark_verified, new_company

PASSWORD = "Correct-Horse-9"


@pytest.fixture(autouse=True)
def _enforced(monkeypatch):
    monkeypatch.setattr(settings, "MFA_ENFORCE", True)


async def login(api, email, device="laptop-1", password=PASSWORD):
    res = await api.post("/auth/login", json={"email": email, "password": password, "device_id": device}, headers={"user-agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/130.0"})
    assert res.status_code == 200, res.text
    return res.json()


def bearer(tokens):
    return {"Authorization": f"Bearer {tokens['access_token']}"}


async def member(api, h, role):
    email = f"{uuid.uuid4().hex[:10]}@example.com"
    person = (await api.post("/users", json={"email": email, "password": PASSWORD, "full_name": f"Sam {role.title()}", "role": role}, headers=h)).json()
    await mark_verified(email)
    return person, email


async def owner_with_mfa(api, name):
    """A company whose owner has set up two-step sign-in: (email, secret, headers)."""
    owner = await new_company(api, name)
    me = (await api.get("/auth/me", headers=owner["headers"])).json()
    tokens = await login(api, me["email"])
    setup = (await api.post("/auth/mfa/setup", headers=bearer(tokens))).json()
    on = (await api.post("/auth/mfa/enable", json={"code": mfa.current_code(setup["secret"])}, headers=bearer(tokens))).json()
    return me["email"], setup["secret"], bearer(on), on


async def _asked_days_ago(email, days):
    """Moves when they were first asked back, as if that many days passed."""
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import update

    from app.core.database import AsyncSessionLocal
    from app.core.tenancy import set_system
    from app.models.user import User

    async with AsyncSessionLocal() as db:
        set_system(db)
        await db.execute(update(User).where(User.email == email).values(mfa_setup_due_at=datetime.now(timezone.utc) - timedelta(days=days)))
        await db.commit()


def next_code(secret, steps=1):
    """A code for the next step (the current one was just used)."""
    return mfa.current_code(secret, time.time() + steps * mfa.STEP)


@pytest.mark.asyncio
async def test_owner_sets_it_up_at_next_sign_in(api):
    owner = await new_company(api, "MFA Setup Co")
    me = (await api.get("/auth/me", headers=owner["headers"])).json()
    # Just signed up: required, but not yet due (no wall in the middle of sign-up).
    assert me["mfa_required"] and not me["mfa_setup_required"] and not me["mfa_enabled"]
    assert (await api.get("/customers", headers=owner["headers"])).status_code == 200

    # Next sign-in: asked to set it up, with 14 days of "Set up later".
    tokens = await login(api, me["email"])
    assert tokens["mfa_setup_required"] and tokens["access_token"]
    me = (await api.get("/auth/me", headers=bearer(tokens))).json()
    assert me["mfa_setup_required"] is True and me["mfa_setup_overdue"] is False and me["mfa_setup_deadline"]
    assert (await api.get("/customers", headers=bearer(tokens))).status_code == 200
    # Signing in again doesn't restart the 14 days.
    again = (await api.get("/auth/me", headers=bearer(await login(api, me["email"])))).json()
    assert again["mfa_setup_deadline"] == me["mfa_setup_deadline"]

    # The 14 days are over: only setting it up works.
    await _asked_days_ago(me["email"], 15)
    blocked = await api.get("/customers", headers=bearer(tokens))
    assert blocked.status_code == 403 and blocked.json()["error_code"] == "MFA_SETUP_REQUIRED"
    assert (await api.get("/auth/me", headers=bearer(tokens))).json()["mfa_setup_overdue"] is True

    setup = (await api.post("/auth/mfa/setup", headers=bearer(tokens))).json()
    assert setup["uri"].startswith("otpauth://totp/YGT:") and setup["secret"] in setup["uri"] and setup["qr"].startswith("data:image/svg")
    wrong = await api.post("/auth/mfa/enable", json={"code": "000000" if mfa.current_code(setup["secret"]) != "000000" else "111111"}, headers=bearer(tokens))
    assert wrong.status_code == 422
    on = await api.post("/auth/mfa/enable", json={"code": mfa.current_code(setup["secret"])}, headers=bearer(tokens))
    assert on.status_code == 200, on.text
    body = on.json()
    assert len(body["recovery_codes"]) == 10 and len(set(body["recovery_codes"])) == 10
    # Every other session is signed out; the new tokens work.
    assert (await api.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})).status_code == 401
    assert (await api.get("/customers", headers=bearer(body))).status_code == 200
    me = (await api.get("/auth/me", headers=bearer(body))).json()
    assert me["mfa_enabled"] and not me["mfa_setup_required"] and me["recovery_codes_left"] == 10

    # It's required for the owner, so it can't be turned off.
    off = await api.post("/auth/mfa/disable", json={"code": next_code(setup["secret"])}, headers=bearer(body))
    assert off.status_code == 409 and off.json()["error_code"] == "MFA_REQUIRED"


@pytest.mark.asyncio
async def test_signing_in_with_a_code(api):
    email, secret, h, _ = await owner_with_mfa(api, "MFA Login Co")

    # Password right: no tokens yet, a code is needed.
    step1 = await login(api, email, device="phone-7")
    assert step1["mfa_required"] and step1["access_token"] is None and set(step1["mfa_methods"]) == {"totp", "email", "recovery"}
    bad = await api.post("/auth/mfa/verify", json={"mfa_token": step1["mfa_token"], "code": "123456" if next_code(secret) != "123456" else "654321"})
    assert bad.status_code == 401 and bad.json()["error_code"] == "MFA_CODE_INVALID"
    ok = await api.post("/auth/mfa/verify", json={"mfa_token": step1["mfa_token"], "code": next_code(secret), "remember": True})
    assert ok.status_code == 200 and ok.json()["access_token"], ok.text
    # The same code can't be used twice.
    again = await login(api, email, device="tablet-2")
    assert (await api.post("/auth/mfa/verify", json={"mfa_token": again["mfa_token"], "code": next_code(secret)})).status_code == 401

    # Remembered: no code on that phone for 30 days.
    remembered = await login(api, email, device="phone-7")
    assert not remembered["mfa_required"] and remembered["access_token"]

    # A made-up or expired step token is refused.
    assert (await api.post("/auth/mfa/verify", json={"mfa_token": "nonsense", "code": "123456"})).status_code == 401
    # An access token isn't a step token.
    assert (await api.post("/auth/mfa/verify", json={"mfa_token": remembered["access_token"], "code": "123456"})).status_code == 401


@pytest.mark.asyncio
async def test_email_and_recovery_codes_and_the_lock(api):
    email, secret, h, on = await owner_with_mfa(api, "MFA Backup Co")

    # The emailed backup code.
    step = await login(api, email, device="pc-9")
    api.queued.clear()
    sent = await api.post("/auth/mfa/email", json={"mfa_token": step["mfa_token"]})
    assert sent.status_code == 202 and sent.json()["sent_to"].endswith("@example.com") and "•••" in sent.json()["sent_to"]
    mail = next(a[0] for n, a in api.queued if n.endswith("send_platform_email_task"))
    code = mail["subject"][:6]
    assert mail["to"] == email
    assert (await api.post("/auth/mfa/verify", json={"mfa_token": step["mfa_token"], "method": "email", "code": code})).status_code == 200
    # Used once only.
    step = await login(api, email, device="pc-9")
    assert (await api.post("/auth/mfa/verify", json={"mfa_token": step["mfa_token"], "method": "email", "code": code})).status_code == 401

    # A recovery code works once.
    recovery = on["recovery_codes"][0]
    step = await login(api, email, device="pc-10")
    assert (await api.post("/auth/mfa/verify", json={"mfa_token": step["mfa_token"], "method": "recovery", "code": recovery.upper()})).status_code == 200
    step = await login(api, email, device="pc-11")
    assert (await api.post("/auth/mfa/verify", json={"mfa_token": step["mfa_token"], "method": "recovery", "code": recovery})).status_code == 401
    me = (await api.get("/auth/me", headers=h)).json()
    assert me["recovery_codes_left"] == 9

    # Eight wrong codes in a row: locked for a while, even with the right one.
    step = await login(api, email, device="pc-12")
    wrong = "000000" if next_code(secret, 2) != "000000" else "111111"
    for _ in range(mfa.LOCK_AFTER):
        await api.post("/auth/mfa/verify", json={"mfa_token": step["mfa_token"], "code": wrong})
    locked = await api.post("/auth/mfa/verify", json={"mfa_token": step["mfa_token"], "code": next_code(secret, 2)})
    assert locked.status_code == 429 and locked.json()["error_code"] == "MFA_LOCKED"


@pytest.mark.asyncio
async def test_staff_optional_unless_the_company_requires_it_and_admin_resets(api):
    email, secret, h, _ = await owner_with_mfa(api, "MFA Team Co")
    staff, staff_email = await member(api, h, "staff")
    admin, admin_email = await member(api, h, "admin")

    # Staff: not required, signs straight in.
    tokens = await login(api, staff_email)
    assert not tokens["mfa_setup_required"] and (await api.get("/customers", headers=bearer(tokens))).status_code == 200
    me = (await api.get("/auth/me", headers=bearer(tokens))).json()
    assert not me["mfa_required"]
    # Staff can turn it on, and off again.
    setup = (await api.post("/auth/mfa/setup", headers=bearer(tokens))).json()
    on = (await api.post("/auth/mfa/enable", json={"code": mfa.current_code(setup["secret"])}, headers=bearer(tokens))).json()
    assert (await api.post("/auth/mfa/disable", json={"code": next_code(setup["secret"])}, headers=bearer(on))).status_code == 204

    # The company requires it for everyone: staff set it up at their next sign-in.
    assert (await api.patch("/settings", json={"require_mfa_all": True}, headers=h)).json()["require_mfa_all"] is True
    tokens = await login(api, staff_email, device="staff-2")
    assert tokens["mfa_setup_required"]
    assert (await api.get("/customers", headers=bearer(tokens))).status_code == 200  # the 14 days
    await _asked_days_ago(staff_email, 15)
    assert (await api.get("/customers", headers=bearer(tokens))).status_code == 403

    # An admin resets a staff member who lost their phone.
    setup = (await api.post("/auth/mfa/setup", headers=bearer(tokens))).json()
    on = (await api.post("/auth/mfa/enable", json={"code": mfa.current_code(setup["secret"])}, headers=bearer(tokens))).json()
    team = {u["id"]: u for u in (await api.get("/users", headers=h)).json()}
    assert team[staff["id"]]["mfa_enabled"] is True
    reset = await api.post(f"/users/{staff['id']}/mfa-reset", headers=h)
    assert reset.status_code == 200 and reset.json()["mfa_enabled"] is False
    assert (await api.post("/auth/refresh", json={"refresh_token": on["refresh_token"]})).status_code == 401  # signed out
    # Not yourself; not the owner (YGT support does that).
    me = (await api.get("/auth/me", headers=h)).json()
    assert (await api.post(f"/users/{me['id']}/mfa-reset", headers=h)).status_code in (403, 409)
    admin_tokens = await login(api, admin_email)
    admin_setup = (await api.post("/auth/mfa/setup", headers=bearer(admin_tokens))).json()
    admin_on = (await api.post("/auth/mfa/enable", json={"code": mfa.current_code(admin_setup["secret"])}, headers=bearer(admin_tokens))).json()
    refused = await api.post(f"/users/{me['id']}/mfa-reset", headers=bearer(admin_on))
    assert refused.status_code == 403 and refused.json()["error_code"] == "MFA_RESET_OWNER"
    # Staff can't reset anyone.
    staff_tokens = await login(api, staff_email, device="staff-3")
    assert staff_tokens["mfa_setup_required"]


@pytest.mark.asyncio
async def test_devices_and_the_new_sign_in_email(api):
    owner = await new_company(api, "MFA Devices Co")
    h = owner["headers"]
    staff, staff_email = await member(api, h, "staff")

    api.queued.clear()
    first = await login(api, staff_email, device="desk-1")
    # The very first device: no "new sign-in" email.
    assert not [a for n, a in api.queued if n.endswith("send_platform_email_task") and "New sign-in" in a[0]["subject"]]
    second = await login(api, staff_email, device="phone-1")
    alerts = [a[0] for n, a in api.queued if n.endswith("send_platform_email_task") and "New sign-in" in a[0]["subject"]]
    assert len(alerts) == 1 and alerts[0]["to"] == staff_email
    # The same device again: no email.
    await login(api, staff_email, device="phone-1")
    assert len([a for n, a in api.queued if n.endswith("send_platform_email_task") and "New sign-in" in a[0]["subject"]]) == 1

    devices = (await api.get("/auth/devices", headers=bearer(second))).json()
    assert len(devices) == 2 and sum(d["current"] for d in devices) == 1
    assert next(d for d in devices if d["current"])["label"] == "Chrome on Windows"
    # A refreshed token stays on its device.
    refreshed = (await api.post("/auth/refresh", json={"refresh_token": second["refresh_token"]})).json()
    assert sum(d["current"] for d in (await api.get("/auth/devices", headers=bearer(refreshed))).json()) == 1

    # Sign out every other device: the desk's session ends, this one stays.
    assert (await api.post("/auth/devices/sign-out-others", headers=bearer(refreshed))).status_code == 204
    assert (await api.post("/auth/refresh", json={"refresh_token": first["refresh_token"]})).status_code == 401
    left = (await api.get("/auth/devices", headers=bearer(refreshed))).json()
    assert len(left) == 1 and left[0]["current"]
    # Signing out one device by its id; someone else's device isn't found.
    other = await new_company(api, "MFA Devices Other")
    assert (await api.delete(f"/auth/devices/{left[0]['id']}", headers=other["headers"])).status_code == 404
    assert (await api.delete(f"/auth/devices/{left[0]['id']}", headers=bearer(refreshed))).status_code == 204
    assert (await api.post("/auth/refresh", json={"refresh_token": refreshed["refresh_token"]})).status_code == 401
