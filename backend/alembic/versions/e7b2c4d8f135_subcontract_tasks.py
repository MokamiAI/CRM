"""subcontract_tasks: a task list on each subcontract job, ticked off by the
subcontractor from their link; updates can point at the task they're about

Revision ID: e7b2c4d8f135
Revises: d5e1a7c3b924
Create Date: 2026-12-01
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "e7b2c4d8f135"
down_revision = "d5e1a7c3b924"
branch_labels = None
depends_on = None

_UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "subcontract_tasks",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("company_id", _UUID, sa.ForeignKey("company_settings.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("job_id", _UUID, sa.ForeignKey("subcontract_jobs.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=True, index=True),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_by", _UUID, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("done_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.add_column(
        "subcontract_updates",
        sa.Column("task_id", _UUID, sa.ForeignKey("subcontract_tasks.id", ondelete="SET NULL"), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("subcontract_updates", "task_id")
    op.drop_table("subcontract_tasks")
