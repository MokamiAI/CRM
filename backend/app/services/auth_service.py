import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AppError, ConflictError, UnauthorizedError
from app.core.tenancy import set_system
from app.core.security import (
    create_access_token,
    create_mfa_token,
    decode_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.models.company_settings import CompanySettings
from app.models.enums import UserRole
from app.models.user import RefreshToken, User, UserDevice
from app.services import mfa
from app.repositories.refresh_token_repository import RefreshTokenRepository
from app.repositories.user_repository import UserRepository
from app.core.legal import TERMS_VERSION
from app.schemas.auth import RegisterRequest, TokenResponse
from app.services.billing_service import new_trial
from app.services.email_check import ensure_deliverable


class AuthService:
    def __init__(self, db: AsyncSession):
        self.db = db
        # Sign-in, refresh and sign-out look users up by email or token
        # across all companies; nothing here reads company data.
        set_system(db)
        self.users = UserRepository(db)
        self.refresh_tokens = RefreshTokenRepository(db)

    async def _issue_tokens(self, user: User, device_id: uuid.UUID | None = None) -> TokenResponse:
        access_token = create_access_token(subject=str(user.id), role=user.role.value, device=str(device_id) if device_id else None)
        raw_refresh, refresh_hash, expires_at = generate_refresh_token()
        await self.refresh_tokens.create(
            RefreshToken(user_id=user.id, token_hash=refresh_hash, expires_at=expires_at, device_id=device_id)
        )
        return TokenResponse(access_token=access_token, refresh_token=raw_refresh)

    # ---------- Devices ----------

    async def _device(self, user: User, device_id: str | None, user_agent: str | None, ip: str | None) -> tuple[UserDevice, bool]:
        """This browser for this person, and whether it's new to them."""
        digest = mfa.device_hash(device_id) or mfa.device_hash(uuid.uuid4().hex)
        device = await self.db.scalar(select(UserDevice).where(UserDevice.user_id == user.id, UserDevice.device_hash == digest))
        now = datetime.now(timezone.utc)
        if device is not None:
            device.last_seen_at = now
            device.label = mfa.device_label(user_agent)
            device.ip = (ip or "")[:64] or None
            return device, False
        device = UserDevice(user_id=user.id, device_hash=digest, label=mfa.device_label(user_agent), ip=(ip or "")[:64] or None, last_seen_at=now)
        self.db.add(device)
        await self.db.flush()
        return device, True

    async def _tell_new_device(self, user: User, device: UserDevice) -> None:
        """Signed in on a browser they haven't used before: email them, unless
        it's their very first."""
        from app.services import platform_email

        others = await self.db.scalar(select(UserDevice.id).where(UserDevice.user_id == user.id, UserDevice.id != device.id).limit(1))
        if others is None:
            return
        when = datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M UTC")
        message = platform_email.compose(
            to=user.email,
            subject="New sign-in to your YGT account",
            title="New sign-in to your account",
            paragraphs=[
                f"Hi {user.full_name.split(' ')[0]},",
                "Someone just signed in to your YGT account on a device we haven't seen before.",
            ],
            details=[("When", when), ("Device", device.label or "Unknown"), ("Address", device.ip or "Unknown")],
            after=[
                "If this was you, there's nothing to do.",
                "If it wasn't, change your password now and sign out the other devices from Security in your profile menu.",
            ],
            button=("Review my devices", platform_email.app_link("/security")),
        )
        await platform_email.queue(self.db, message)

    # ---------- Signing in ----------

    async def _company(self, user: User):
        return await self.db.get(CompanySettings, user.company_id)

    async def _finish(self, user: User, device: UserDevice, new_device: bool) -> TokenResponse:
        """Signed in: tokens, and setting up two-step sign-in is due now if
        they must have it and don't."""
        setup = False
        if not user.mfa_enabled and mfa.required_for(user, await self._company(user)):
            user.mfa_setup_due_at = user.mfa_setup_due_at or datetime.now(timezone.utc)
            setup = True
        tokens = await self._issue_tokens(user, device.id)
        tokens.mfa_setup_required = setup
        if new_device:
            await self._tell_new_device(user, device)
        return tokens

    async def login(self, email: str, password: str, device_id: str | None = None, user_agent: str | None = None, ip: str | None = None) -> TokenResponse:
        user = await self.users.get_by_email(email)
        if user is None or not user.is_active or not verify_password(password, user.password_hash):
            raise UnauthorizedError("Incorrect email or password")
        device, new_device = await self._device(user, device_id, user_agent, ip)
        trusted = device.trusted_until is not None and device.trusted_until > datetime.now(timezone.utc)
        if user.mfa_enabled and not trusted:
            # The password was right; the code comes next.
            methods = ["totp", "email"] + (["recovery"] if user.mfa_recovery_codes else [])
            return TokenResponse(mfa_required=True, mfa_token=create_mfa_token(str(user.id), str(device.id)), mfa_methods=methods)
        return await self._finish(user, device, new_device)

    async def _from_mfa_token(self, token: str) -> tuple[User, UserDevice | None]:
        try:
            payload = decode_token(token)
        except Exception:
            raise UnauthorizedError("Please sign in again", "MFA_SESSION_EXPIRED")
        if payload.get("type") != "mfa":
            raise UnauthorizedError("Please sign in again", "MFA_SESSION_EXPIRED")
        user = await self.users.get_by_id(uuid.UUID(payload["sub"]))
        if user is None or not user.is_active or not user.mfa_enabled:
            raise UnauthorizedError("Please sign in again", "MFA_SESSION_EXPIRED")
        device = await self.db.get(UserDevice, uuid.UUID(payload["dev"])) if payload.get("dev") else None
        return user, device

    async def send_email_code(self, token: str) -> str:
        """The backup: a code by email. Returns the address, partly hidden."""
        from app.services import platform_email

        user, _ = await self._from_mfa_token(token)
        code = mfa.new_email_code(user)
        await self.db.flush()
        message = platform_email.compose(
            to=user.email,
            subject=f"{code} is your YGT sign-in code",
            title="Your sign-in code",
            paragraphs=[
                f"Hi {user.full_name.split(' ')[0]},",
                f"Your code to finish signing in is <strong style=\"font-size:22px;letter-spacing:4px;\">{code}</strong>",
                f"It works for {mfa.EMAIL_CODE_MINUTES} minutes. If you didn't just sign in, change your password: someone knows it.",
            ],
        )
        await platform_email.queue(self.db, message)
        if settings.ENVIRONMENT == "development" and not settings.SMTP_HOST:
            import logging

            logging.getLogger(__name__).warning("Local only, no SMTP: sign-in code for %s is %s", user.email, code)
        name, _, domain = user.email.partition("@")
        return f"{name[:2]}•••@{domain}"

    async def verify_mfa(self, token: str, method: str, code: str, remember: bool) -> TokenResponse:
        user, device = await self._from_mfa_token(token)
        try:
            mfa.check(user, method, code)
        except AppError:
            await self.db.commit()  # the wrong try counts
            raise
        if device is None:
            device, _ = await self._device(user, None, None, None)
        if remember:
            device.trusted_until = datetime.now(timezone.utc) + timedelta(days=mfa.REMEMBER_DAYS)
        # Never signed in on this browser before (no session ever): tell them.
        known = await self.db.scalar(select(RefreshToken.id).where(RefreshToken.device_id == device.id).limit(1))
        return await self._finish(user, device, known is None)

    # ---------- Setting up two-step sign-in ----------

    async def start_setup(self, user: User) -> tuple[str, str]:
        secret = mfa.new_secret()
        user.mfa_pending_secret = mfa.store(secret)
        await self.db.flush()
        return secret, mfa.setup_uri(secret, user.email)

    async def enable(self, user: User, code: str, current_device: uuid.UUID | None) -> tuple[list[str], TokenResponse]:
        """The first code from their app proves it's set up. Every other
        device is signed out; this one gets fresh tokens."""
        secret = mfa.pending_secret_of(user)
        if not secret:
            raise ConflictError("Start setting up two-step sign-in first", "MFA_NOT_STARTED")
        step = mfa.match_step(secret, code, None)
        if step is None:
            raise AppError("That code isn't right. Check the time on your phone is set automatically, then try the newest code.", "MFA_CODE_INVALID", 422)
        codes, hashes = mfa.new_recovery_codes()
        user.mfa_secret, user.mfa_pending_secret = mfa.store(secret), None
        user.mfa_enabled_at = datetime.now(timezone.utc)
        user.mfa_last_step = step
        user.mfa_recovery_codes = hashes
        user.mfa_setup_due_at = None
        await self.refresh_tokens.revoke_all_for_user(user.id)
        return codes, await self._issue_tokens(user, current_device)

    async def new_recovery_codes(self, user: User, method: str, code: str) -> list[str]:
        mfa.check(user, method, code)
        codes, hashes = mfa.new_recovery_codes()
        user.mfa_recovery_codes = hashes
        await self.db.flush()
        return codes

    async def disable(self, user: User, method: str, code: str) -> None:
        if mfa.required_for(user, await self._company(user)):
            raise ConflictError("Two-step sign-in is required for your account, so it can't be turned off", "MFA_REQUIRED")
        mfa.check(user, method, code)
        clear_mfa(user)
        await self.db.flush()

    # ---------- Signed-in devices ----------

    async def devices(self, user: User, current: uuid.UUID | None) -> list[dict]:
        now = datetime.now(timezone.utc)
        active = (
            select(RefreshToken.device_id)
            .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None), RefreshToken.expires_at > now, RefreshToken.device_id.is_not(None))
            .distinct()
        )
        rows = list(await self.db.scalars(select(UserDevice).where(UserDevice.user_id == user.id, UserDevice.id.in_(active)).order_by(UserDevice.last_seen_at.desc())))
        return [
            {
                "id": str(d.id), "label": d.label or "A browser", "ip": d.ip, "created_at": d.created_at, "last_seen_at": d.last_seen_at,
                "current": d.id == current, "trusted": bool(d.trusted_until and d.trusted_until > now),
            }
            for d in rows
        ]

    async def sign_out_device(self, user: User, device_id: uuid.UUID) -> None:
        device = await self.db.get(UserDevice, device_id)
        if device is None or device.user_id != user.id:
            from app.core.exceptions import NotFoundError

            raise NotFoundError("Device not found", "DEVICE_NOT_FOUND")
        device.trusted_until = None
        await self.db.execute(
            update(RefreshToken).where(RefreshToken.device_id == device.id, RefreshToken.revoked_at.is_(None)).values(revoked_at=datetime.now(timezone.utc))
        )

    async def sign_out_others(self, user: User, current: uuid.UUID | None) -> None:
        now = datetime.now(timezone.utc)
        # Sessions from before devices were recorded have none: they go too.
        keep = or_(RefreshToken.device_id.is_(None), RefreshToken.device_id != current) if current else True
        await self.db.execute(
            update(RefreshToken).where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None), keep).values(revoked_at=now)
        )
        await self.db.execute(
            update(UserDevice).where(UserDevice.user_id == user.id, *( [UserDevice.id != current] if current else [] )).values(trusted_until=None)
        )

    async def register(self, data: RegisterRequest) -> TokenResponse:
        """Creates a company (tenant) with its first admin and signs them in."""
        if await self.users.email_taken(data.email):
            raise ConflictError("An account with this email already exists", "USER_EMAIL_TAKEN")
        await ensure_deliverable(data.email)
        company = CompanySettings(
            company_name=data.company_name.strip(),
            default_currency=settings.DEFAULT_CURRENCY,
            default_timezone=settings.DEFAULT_TIMEZONE,
            sender_name=data.company_name.strip(),
            # Customer replies reach the founder until they set up email.
            sender_email=data.email.lower(),
            annual_revenue_goal=data.annual_revenue_goal or None,
            address=data.business_address,
        )
        self.db.add(company)
        await self.db.flush()
        self.db.add(new_trial(company.id, data.plan))
        user = User(
            company_id=company.id,
            email=data.email.lower(),
            password_hash=hash_password(data.password),
            full_name=data.full_name.strip(),
            role=UserRole.ADMIN,
            # Whoever signs the company up owns the account.
            is_account_owner=True,
            # Ticked or left empty, it's their answer: not asked again.
            marketing_opt_in=data.marketing_opt_in,
            marketing_opt_in_at=datetime.now(timezone.utc),
            marketing_opt_in_source="signup",
            terms_accepted_at=datetime.now(timezone.utc),
            terms_version=TERMS_VERSION,
        )
        self.db.add(user)
        await self.db.flush()
        return await self._issue_tokens(user)

    async def refresh(self, raw_refresh_token: str) -> TokenResponse:
        token_hash = hash_refresh_token(raw_refresh_token)
        token = await self.refresh_tokens.get_by_hash(token_hash)
        if token is None or token.revoked_at is not None:
            raise UnauthorizedError("Refresh token is invalid or has been revoked")
        if token.expires_at < datetime.now(timezone.utc):
            raise UnauthorizedError("Refresh token has expired")

        user = await self.users.get_by_id(token.user_id)
        if user is None or not user.is_active:
            raise UnauthorizedError("Account is no longer active")

        # Rotate: revoke the used token and issue a fresh pair so a stolen
        # refresh token can only be replayed once before detection.
        await self.refresh_tokens.revoke(token)
        if token.device_id:
            device = await self.db.get(UserDevice, token.device_id)
            if device is not None:
                device.last_seen_at = datetime.now(timezone.utc)
        return await self._issue_tokens(user, token.device_id)

    async def logout(self, raw_refresh_token: str) -> None:
        token_hash = hash_refresh_token(raw_refresh_token)
        token = await self.refresh_tokens.get_by_hash(token_hash)
        if token is not None and token.revoked_at is None:
            await self.refresh_tokens.revoke(token)


def clear_mfa(user: User) -> None:
    """Two-step sign-in off (turned off, or reset by an admin)."""
    user.mfa_secret = None
    user.mfa_pending_secret = None
    user.mfa_enabled_at = None
    user.mfa_last_step = None
    user.mfa_recovery_codes = None
    user.mfa_email_code_hash = None
    user.mfa_email_code_expires_at = None
    user.mfa_failures = 0
    user.mfa_locked_until = None


async def reset_mfa(db: AsyncSession, user: User) -> None:
    """An admin's reset for someone who lost their phone: two-step sign-in
    off, every session and remembered computer gone. If they must have it,
    they set it up again at their next sign-in."""
    from app.repositories.refresh_token_repository import RefreshTokenRepository

    clear_mfa(user)
    await RefreshTokenRepository(db).revoke_all_for_user(user.id)
    await db.execute(update(UserDevice).where(UserDevice.user_id == user.id).values(trusted_until=None))
    await db.flush()
