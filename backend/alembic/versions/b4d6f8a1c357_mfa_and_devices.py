"""mfa_and_devices: two-step sign-in, and the devices people are signed in on

users: the authenticator secret (encrypted), recovery codes (hashed), an
emailed backup code, failed-attempt lock, and when setting up two-step
sign-in became due. user_devices: each browser someone signs in on (for
"remember this computer", the new-sign-in email and the devices list).
refresh_tokens.device_id ties a session to its device. company_settings
.require_mfa_all: a company makes two-step sign-in compulsory for everyone.

Revision ID: b4d6f8a1c357
Revises: f3a8c1d6e492
Create Date: 2026-12-02
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "b4d6f8a1c357"
down_revision = "f3a8c1d6e492"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for column in (
        sa.Column("mfa_secret", sa.Text(), nullable=True),
        sa.Column("mfa_pending_secret", sa.Text(), nullable=True),
        sa.Column("mfa_enabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("mfa_last_step", sa.BigInteger(), nullable=True),
        sa.Column("mfa_recovery_codes", postgresql.JSONB(), nullable=True),
        sa.Column("mfa_email_code_hash", sa.String(64), nullable=True),
        sa.Column("mfa_email_code_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("mfa_failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("mfa_locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("mfa_setup_due_at", sa.DateTime(timezone=True), nullable=True),
    ):
        op.add_column("users", column)
    op.add_column("company_settings", sa.Column("require_mfa_all", sa.Boolean(), nullable=False, server_default="false"))
    op.create_table(
        "user_devices",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("device_hash", sa.String(64), nullable=False),
        sa.Column("label", sa.String(255), nullable=True),
        sa.Column("ip", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("trusted_until", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("user_id", "device_hash", name="uq_user_devices_user_device"),
    )
    op.add_column(
        "refresh_tokens",
        sa.Column("device_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("user_devices.id", ondelete="SET NULL"), nullable=True, index=True),
    )


def downgrade() -> None:
    op.drop_column("refresh_tokens", "device_id")
    op.drop_table("user_devices")
    op.drop_column("company_settings", "require_mfa_all")
    for name in (
        "mfa_setup_due_at", "mfa_locked_until", "mfa_failures", "mfa_email_code_expires_at", "mfa_email_code_hash",
        "mfa_recovery_codes", "mfa_last_step", "mfa_enabled_at", "mfa_pending_secret", "mfa_secret",
    ):
        op.drop_column("users", name)
