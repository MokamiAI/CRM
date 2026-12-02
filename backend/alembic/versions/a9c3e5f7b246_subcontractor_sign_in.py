"""subcontractor_sign_in: subcontractors sign in with a code emailed to them

subcontractor_sign_in_codes and subcontractor_sessions (by email, across
companies: one sign-in shows their jobs from every company), and
suppliers.portal_enabled (a company stops a subcontractor seeing its jobs).

Revision ID: a9c3e5f7b246
Revises: e7b2c4d8f135
Create Date: 2026-12-02
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "a9c3e5f7b246"
down_revision = "e7b2c4d8f135"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("suppliers", sa.Column("portal_enabled", sa.Boolean(), nullable=False, server_default="true"))
    op.create_table(
        "subcontractor_sign_in_codes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_subcontractor_sign_in_codes_email", "subcontractor_sign_in_codes", ["email", "created_at"])
    op.create_table(
        "subcontractor_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False, index=True),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("device", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("subcontractor_sessions")
    op.drop_index("ix_subcontractor_sign_in_codes_email", table_name="subcontractor_sign_in_codes")
    op.drop_table("subcontractor_sign_in_codes")
    op.drop_column("suppliers", "portal_enabled")
