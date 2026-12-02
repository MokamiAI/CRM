import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Enum, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.tenancy import TenantMixin
from app.models.base import TimestampMixin, UUIDPKMixin
from app.models.enums import UserRole


class User(TenantMixin, UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, name="user_role", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
        default=UserRole.STAFF,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # UI language (ISO 639 code, see enums.SUPPORTED_LANGUAGES). Stored per
    # user so it follows them across devices.
    language: Mapped[str] = mapped_column(String(8), nullable=False, default="en")
    # When this person finished (or skipped) the first-run guided tour.
    tour_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Plain text, line by line, added to the emails this person sends from
    # Messages. Empty: the company signature, else name and company.
    email_signature: Mapped[str | None] = mapped_column(Text, nullable=True)
    # When this person clicked the link we emailed them, proving the inbox is
    # theirs. Until then the app asks them to; YGT admin access needs it.
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Added by an admin without a password: invited (the email went out)
    # until they open the link and choose their own (accepted).
    invited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    invite_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # YGT's own marketing (POPIA s69): yes or no, when, and where they said
    # it (signup | prompt | settings). None: not asked yet, so the app asks.
    marketing_opt_in: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    marketing_opt_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    marketing_opt_in_source: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # When they agreed to the terms and privacy policy, and which version
    # (core/legal.TERMS_VERSION). None: before YGT recorded it.
    terms_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    terms_version: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Their colour in team chat (a name from the app's palette). None: one
    # picked from their id, so it's the same on every screen.
    chat_color: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Their position in the company ("Sales Manager"): shown to the team
    # and in their email signature. Not the role, which sets what they can do.
    job_title: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # The week whose sales quote they've seen ("2026-10-26"), so it shows
    # once on whichever device they use, not once per browser.
    quote_seen: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # The account owner: the one person per company (an admin) who sees the
    # business's costs and bills and decides who else may. Handed over, not shared.
    is_account_owner: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    # Costs and bills for everyone else: none | view | manage, set by the owner.
    # The Monday summary email. None: the default, on for the account
    # owner and off for everyone else; True/False once they've chosen.
    weekly_summary: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    cost_access: Mapped[str] = mapped_column(String(10), nullable=False, default="none", server_default="none")
    # Staff an admin trusts to correct sent invoices (void and reissue) and
    # void debit notes, like managers. Admins and managers always can.
    can_correct_invoices: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")

    @property
    def may_correct_invoices(self) -> bool:
        return self.role in (UserRole.ADMIN, UserRole.MANAGER) or (self.role == UserRole.STAFF and self.can_correct_invoices)

    @property
    def can_view_costs(self) -> bool:
        return self.is_account_owner or self.cost_access in ("view", "manage")

    @property
    def gets_weekly_summary(self) -> bool:
        return self.is_active and (self.weekly_summary if self.weekly_summary is not None else self.is_account_owner)

    @property
    def can_manage_costs(self) -> bool:
        return self.is_account_owner or (self.cost_access == "manage" and self.role != UserRole.VIEWER)

    @property
    def can_receive_tasks(self) -> bool:
        return self.is_active and self.role != UserRole.VIEWER

    @property
    def invite_pending(self) -> bool:
        return self.invited_at is not None and self.invite_accepted_at is None

    @property
    def is_platform_admin(self) -> bool:
        """YGT's own team: emails listed in PLATFORM_ADMIN_EMAILS can use the admin site."""
        from app.core.config import settings

        # A confirmed email too: otherwise whoever signs up with the address
        # first (before its owner) would get the keys to every company.
        return self.email_verified_at is not None and self.email.lower() in settings.platform_admins

    # Two-step sign-in (app/services/mfa.py). The authenticator secret is
    # encrypted (app/core/crypto.py); recovery codes and the emailed backup
    # code are stored hashed.
    mfa_secret: Mapped[str | None] = mapped_column(Text, nullable=True)
    mfa_pending_secret: Mapped[str | None] = mapped_column(Text, nullable=True)
    mfa_enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The last 30-second step a code was accepted for: a code works once.
    mfa_last_step: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    mfa_recovery_codes: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    mfa_email_code_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mfa_email_code_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    mfa_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    mfa_locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The first time someone who must use two-step sign-in signed in
    # without it. They may choose "Set up later" for GRACE_DAYS from then
    # (app/services/mfa.py); after that, nothing else works until it's set up.
    mfa_setup_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @property
    def mfa_enabled(self) -> bool:
        return self.mfa_enabled_at is not None

    refresh_tokens: Mapped[list["RefreshToken"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class RefreshToken(UUIDPKMixin, Base):
    __tablename__ = "refresh_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default="now()", nullable=False
    )
    # The browser this session belongs to (kept as the token rotates).
    device_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("user_devices.id", ondelete="SET NULL"), nullable=True, index=True
    )

    user: Mapped["User"] = relationship(back_populates="refresh_tokens")


class UserDevice(UUIDPKMixin, Base):
    """A browser someone signed in on: known by a random id it keeps, stored
    hashed. Lists where they're signed in, sends "new sign-in" emails, and
    remembers a trusted computer for 30 days (no code asked)."""

    __tablename__ = "user_devices"
    __table_args__ = (UniqueConstraint("user_id", "device_hash", name="uq_user_devices_user_device"),)

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    device_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default="now()", nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default="now()", nullable=False)
    trusted_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
