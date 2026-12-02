"""Debit notes: add to an invoice that has gone out, before or after it's
been (partly) paid. See app/models/debit_note.py."""
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import ConflictError, NotFoundError
from app.models.debit_note import ISSUED, VOID, DebitNote, DebitNoteItem
from app.models.enums import InvoiceStatus
from app.models.invoice import Invoice
from app.repositories.company_settings_repository import CompanySettingsRepository
from app.schemas.debit_note import DebitNoteCreate
from app.services.payment_service import _recompute_status
from app.services.pricing import build_line_items
from app.services.reminder_service import company_today

# Sent to the customer: a debit note can add to it. A draft is simply edited
# instead; a void invoice can't be charged on.
DEBITABLE = {InvoiceStatus.SENT, InvoiceStatus.PARTIALLY_PAID, InvoiceStatus.OVERDUE, InvoiceStatus.PAID}


class DebitNoteService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.company_settings = CompanySettingsRepository(db)

    async def _invoice_locked(self, invoice_id: uuid.UUID) -> Invoice:
        # Locked and re-read, like a payment or a credit note: two changes to
        # what's owed at once must not work from stale figures.
        invoice = await self.db.scalar(
            select(Invoice).where(Invoice.id == invoice_id).with_for_update().execution_options(populate_existing=True)
        )
        if invoice is None:
            raise NotFoundError("Invoice not found", "INVOICE_NOT_FOUND")
        return invoice

    async def _settle(self, invoice: Invoice, today: date) -> None:
        """The invoice's status after what's owed changed: a paid invoice
        with a new charge is open again; overdue if past its due date."""
        _recompute_status(invoice)
        if invoice.status in (InvoiceStatus.SENT, InvoiceStatus.PARTIALLY_PAID) and invoice.due_date < today:
            invoice.status = InvoiceStatus.OVERDUE

    async def list_for_invoice(self, invoice_id: uuid.UUID) -> list[DebitNote]:
        return list(
            await self.db.scalars(
                select(DebitNote)
                .where(DebitNote.invoice_id == invoice_id)
                .options(selectinload(DebitNote.items))
                .order_by(DebitNote.created_at)
            )
        )

    async def list_all(self, customer_id: uuid.UUID | None = None, limit: int = 200) -> list[DebitNote]:
        stmt = select(DebitNote).options(selectinload(DebitNote.items)).order_by(DebitNote.created_at.desc()).limit(limit)
        if customer_id is not None:
            stmt = stmt.where(DebitNote.customer_id == customer_id)
        return list(await self.db.scalars(stmt))

    async def get(self, debit_note_id: uuid.UUID) -> DebitNote:
        note = await self.db.scalar(
            select(DebitNote).where(DebitNote.id == debit_note_id).options(selectinload(DebitNote.items))
        )
        if note is None:
            raise NotFoundError("Debit note not found", "DEBIT_NOTE_NOT_FOUND")
        return note

    async def create(self, invoice_id: uuid.UUID, data: DebitNoteCreate, created_by_id: uuid.UUID) -> DebitNote:
        invoice = await self._invoice_locked(invoice_id)
        if invoice.status not in DEBITABLE:
            raise ConflictError(
                "Only an invoice that has been sent can get a debit note. Edit a draft instead.", "INVOICE_NOT_DEBITABLE"
            )
        company = await self.company_settings.get_current()
        today = company_today(company.default_timezone)
        issue_date = data.issue_date or today
        items, subtotal, tax, total = build_line_items(DebitNoteItem, data.items)
        if total <= 0:
            raise ConflictError("A debit note has to add something", "DEBIT_NOTE_EMPTY")

        note = DebitNote(
            debit_note_number=await self.company_settings.reserve_next_debit_note_number(),
            invoice_id=invoice.id,
            customer_id=invoice.customer_id,
            status=ISSUED,
            issue_date=issue_date,
            reason=data.reason,
            subtotal=subtotal,
            tax_total=tax,
            total=total,
            created_by=created_by_id,
            items=items,
        )
        self.db.add(note)
        invoice.amount_debited = Decimal(invoice.amount_debited or 0) + total
        # Already past its due date: the new charge gets time to be paid,
        # instead of being overdue the moment it's added.
        if invoice.due_date < today:
            due = data.due_date or (today + timedelta(days=company.payment_terms_days))
            if due < today:
                raise ConflictError("The new due date can't be in the past", "DUE_DATE_PAST")
            invoice.due_date = due
        await self._settle(invoice, today)
        await self.db.flush()
        note.invoice_number = invoice.invoice_number
        return note

    async def void(self, debit_note_id: uuid.UUID, voided_by_id: uuid.UUID) -> DebitNote:
        """A debit note issued by mistake: it stays on record, marked void,
        and its amount comes off the invoice again."""
        note = await self.get(debit_note_id)
        invoice = await self._invoice_locked(note.invoice_id)
        if note.status != ISSUED:
            raise ConflictError("This debit note is already void", "DEBIT_NOTE_VOID")
        if invoice.status == InvoiceStatus.VOID:
            raise ConflictError("The invoice is void", "INVOICE_VOID")
        note.status = VOID
        note.voided_at = datetime.now(timezone.utc)
        note.voided_by = voided_by_id
        invoice.amount_debited = Decimal(invoice.amount_debited or 0) - Decimal(note.total)
        company = await self.company_settings.get_current()
        await self._settle(invoice, company_today(company.default_timezone))
        await self.db.flush()
        note.invoice_number = invoice.invoice_number
        return note

    async def with_numbers(self, notes: list[DebitNote]) -> list[DebitNote]:
        """Each debit note's invoice number, for lists and the response."""
        ids = {n.invoice_id for n in notes}
        if ids:
            numbers = dict((await self.db.execute(select(Invoice.id, Invoice.invoice_number).where(Invoice.id.in_(ids)))).all())
            for n in notes:
                n.invoice_number = numbers.get(n.invoice_id)
        return notes
