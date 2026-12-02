"""subcontractors: a company's subcontractor network, jobs offered to them,
and the progress they report from a private link (Scale plan)

suppliers gets is_subcontractor, trade, areas, rates and portal_token;
new tables subcontractor_documents, subcontract_jobs, subcontract_updates
and subcontract_photos.

Revision ID: d5e1a7c3b924
Revises: b4d6f8a1c357
Create Date: 2026-12-01
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "d5e1a7c3b924"
down_revision = "b4d6f8a1c357"
branch_labels = None
depends_on = None

_UUID = postgresql.UUID(as_uuid=True)


def _company():
    return sa.Column("company_id", _UUID, sa.ForeignKey("company_settings.id", ondelete="CASCADE"), nullable=False, index=True)


def _stamps():
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    op.add_column("suppliers", sa.Column("is_subcontractor", sa.Boolean(), nullable=False, server_default="false"))
    op.add_column("suppliers", sa.Column("trade", sa.String(80), nullable=True))
    op.add_column("suppliers", sa.Column("areas", sa.String(255), nullable=True))
    op.add_column("suppliers", sa.Column("rates", sa.Text(), nullable=True))
    op.add_column("suppliers", sa.Column("portal_token", sa.String(64), nullable=True))
    op.create_index("ix_suppliers_is_subcontractor", "suppliers", ["is_subcontractor"])
    op.create_unique_constraint("uq_suppliers_portal_token", "suppliers", ["portal_token"])

    op.create_table(
        "subcontractor_documents",
        sa.Column("id", _UUID, primary_key=True),
        _company(),
        sa.Column("supplier_id", _UUID, sa.ForeignKey("suppliers.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("label", sa.String(120), nullable=True),
        sa.Column("reference", sa.String(120), nullable=True),
        sa.Column("expires_on", sa.Date(), nullable=True, index=True),
        sa.Column("filename", sa.String(255), nullable=True),
        sa.Column("content_type", sa.String(120), nullable=True),
        sa.Column("size", sa.Integer(), nullable=True),
        sa.Column("data", sa.LargeBinary(), nullable=True),
        sa.Column("uploaded_by", _UUID, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        *_stamps(),
        sa.CheckConstraint(
            "kind IN ('tax_clearance', 'coida', 'cidb', 'public_liability', 'other')", name="ck_subcontractor_documents_kind"
        ),
    )

    op.create_table(
        "subcontract_jobs",
        sa.Column("id", _UUID, primary_key=True),
        _company(),
        sa.Column("supplier_id", _UUID, sa.ForeignKey("suppliers.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("deal_id", _UUID, sa.ForeignKey("deals.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("activity_id", _UUID, sa.ForeignKey("activities.id", ondelete="SET NULL"), nullable=True),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("scope", sa.Text(), nullable=True),
        sa.Column("site_address", sa.Text(), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=False, index=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("amount", sa.Numeric(12, 2), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="offered", index=True),
        sa.Column("progress", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("decline_reason", sa.Text(), nullable=True),
        sa.Column("responded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("offered_by", _UUID, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        *_stamps(),
        sa.CheckConstraint(
            "status IN ('offered', 'accepted', 'declined', 'withdrawn', 'completed', 'confirmed')", name="ck_subcontract_jobs_status"
        ),
        sa.CheckConstraint("progress BETWEEN 0 AND 100", name="ck_subcontract_jobs_progress"),
    )

    op.create_table(
        "subcontract_updates",
        sa.Column("id", _UUID, primary_key=True),
        _company(),
        sa.Column("job_id", _UUID, sa.ForeignKey("subcontract_jobs.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("author_id", _UUID, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("event", sa.String(20), nullable=False, server_default="progress"),
        sa.Column("progress", sa.Integer(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        *_stamps(),
    )

    op.create_table(
        "subcontract_photos",
        sa.Column("id", _UUID, primary_key=True),
        _company(),
        sa.Column("update_id", _UUID, sa.ForeignKey("subcontract_updates.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("job_id", _UUID, sa.ForeignKey("subcontract_jobs.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("content_type", sa.String(40), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        *_stamps(),
    )


def downgrade() -> None:
    op.drop_table("subcontract_photos")
    op.drop_table("subcontract_updates")
    op.drop_table("subcontract_jobs")
    op.drop_table("subcontractor_documents")
    op.drop_constraint("uq_suppliers_portal_token", "suppliers", type_="unique")
    op.drop_index("ix_suppliers_is_subcontractor", table_name="suppliers")
    for column in ("portal_token", "rates", "areas", "trade", "is_subcontractor"):
        op.drop_column("suppliers", column)
