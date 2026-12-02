"""Debit notes: how an invoice that has gone out is increased.

The mirror of a credit note (app/models/credit_note.py). A tax invoice the
customer holds is never changed in place, so extra work, call-outs or
materials added after it went out are charged on a debit note: its own
numbered document (DN-0001) that names the invoice it adds to, with its own
lines and VAT. The invoice keeps its total; what's owed becomes
total + amount_debited - amount_credited - amount_paid.

A debit note issued by mistake is voided (never deleted): its amount comes
off the invoice again."""
import uuid
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.tenancy import TenantMixin
from app.models.base import TimestampMixin, UUIDPKMixin

ISSUED = "issued"
VOID = "void"


class DebitNote(TenantMixin, UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "debit_notes"
    __table_args__ = (UniqueConstraint("company_id", "debit_note_number", name="uq_debit_notes_company_number"),)

    debit_note_number: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # issued | void
    status: Mapped[str] = mapped_column(String(10), nullable=False, default=ISSUED, server_default=ISSUED)
    issue_date: Mapped[date] = mapped_column(Date, nullable=False)
    # Why the invoice goes up, printed on the debit note.
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    subtotal: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    tax_total: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    total: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    voided_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    invoice: Mapped["Invoice"] = relationship(back_populates="debit_notes")
    items: Mapped[list["DebitNoteItem"]] = relationship(
        back_populates="debit_note", cascade="all, delete-orphan", order_by="DebitNoteItem.sort_order"
    )


class DebitNoteItem(TenantMixin, UUIDPKMixin, Base):
    __tablename__ = "debit_note_items"

    debit_note_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("debit_notes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="SET NULL"), nullable=True
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    quantity: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False, default=1)
    unit_price: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    tax_rate: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False, default=0)
    line_total: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    debit_note: Mapped["DebitNote"] = relationship(back_populates="items")
