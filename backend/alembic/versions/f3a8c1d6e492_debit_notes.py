"""debit_notes: add to an invoice that has gone out, even after a payment;
and who besides managers may correct a sent invoice

debit_notes and debit_note_items, invoices.amount_debited, the company's
DN- numbering, and users.can_correct_invoices.

Revision ID: f3a8c1d6e492
Revises: c4d9e2a7f816
Create Date: 2026-12-02
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "f3a8c1d6e492"
down_revision = "c4d9e2a7f816"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("invoices", sa.Column("amount_debited", sa.Numeric(12, 2), nullable=False, server_default="0"))
    op.add_column("company_settings", sa.Column("debit_note_prefix", sa.String(20), nullable=False, server_default="DN-"))
    op.add_column("company_settings", sa.Column("next_debit_note_number", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("users", sa.Column("can_correct_invoices", sa.Boolean(), nullable=False, server_default="false"))
    op.create_table(
        "debit_notes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("company_settings.id", ondelete="CASCADE"), nullable=False),
        sa.Column("debit_note_number", sa.String(50), nullable=False),
        sa.Column("invoice_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="issued"),
        sa.Column("issue_date", sa.Date(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("subtotal", sa.Numeric(12, 2), nullable=False),
        sa.Column("tax_total", sa.Numeric(12, 2), nullable=False),
        sa.Column("total", sa.Numeric(12, 2), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("voided_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("company_id", "debit_note_number", name="uq_debit_notes_company_number"),
    )
    op.create_index("ix_debit_notes_company_id", "debit_notes", ["company_id"])
    op.create_index("ix_debit_notes_debit_note_number", "debit_notes", ["debit_note_number"])
    op.create_index("ix_debit_notes_invoice_id", "debit_notes", ["invoice_id"])
    op.create_index("ix_debit_notes_customer_id", "debit_notes", ["customer_id"])
    op.create_table(
        "debit_note_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("company_settings.id", ondelete="CASCADE"), nullable=False),
        sa.Column("debit_note_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("debit_notes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("product_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("products.id", ondelete="SET NULL"), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("details", sa.Text(), nullable=True),
        sa.Column("quantity", sa.Numeric(12, 2), nullable=False),
        sa.Column("unit_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("tax_rate", sa.Numeric(5, 2), nullable=False),
        sa.Column("line_total", sa.Numeric(12, 2), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_debit_note_items_company_id", "debit_note_items", ["company_id"])
    op.create_index("ix_debit_note_items_debit_note_id", "debit_note_items", ["debit_note_id"])


def downgrade() -> None:
    op.drop_table("debit_note_items")
    op.drop_table("debit_notes")
    op.drop_column("users", "can_correct_invoices")
    op.drop_column("company_settings", "next_debit_note_number")
    op.drop_column("company_settings", "debit_note_prefix")
    op.drop_column("invoices", "amount_debited")
