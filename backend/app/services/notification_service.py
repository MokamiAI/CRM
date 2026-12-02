import logging
import uuid
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.core.tenancy import get_tenant, set_tenant
from app.models.company_settings import CompanySettings
from app.repositories.company_settings_repository import CompanySettingsRepository
from app.repositories.customer_repository import CustomerRepository
from app.repositories.invoice_repository import InvoiceRepository
from app.repositories.payment_repository import PaymentRepository
from app.repositories.quote_repository import QuoteRepository
from app.schemas.documents import resolve_template
from app.services.document_service import DocumentService, document_filename
from app.services.email_service import OutgoingEmail, render_email
from app.services.email_settings import EffectiveEmailConfig, resolve_email_config
from app.services.reminder_service import REMINDABLE, company_today

logger = logging.getLogger(__name__)


def _money_formatter(currency: str):
    def money(amount) -> str:
        return f"{currency} {Decimal(amount):,.2f}"

    return money


def _quantity(value) -> str:
    # 2.00 -> "2", 1.50 -> "1.5": line-item quantities are mostly whole units.
    return f"{Decimal(value).normalize():f}"


class NotificationService:
    """Composes customer-facing emails from database records. Composing is
    async (it reads the DB); sending is not — callers pass the result to
    app.services.email_service.send_email, normally from a Celery task in
    app/tasks/email_tasks.py.

    compose_* methods return None when the contact person has no email address,
    which is a normal state for a customer record rather than an error."""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.company_settings = CompanySettingsRepository(db)
        self.customers = CustomerRepository(db)
        self.invoices = InvoiceRepository(db)
        self.quotes = QuoteRepository(db)
        self.payments = PaymentRepository(db)

    async def email_config(self) -> EffectiveEmailConfig:
        return resolve_email_config(await self.company_settings.get_current())

    def _adopt(self, record) -> None:
        """Background jobs start in SYSTEM mode and only know a record id;
        once the record is loaded, act as its company from then on."""
        if get_tenant(self.db) is None:
            set_tenant(self.db, record.company_id)

    def _base_context(self, company: CompanySettings) -> dict:
        return {
            "company": company,
            "signature": company.email_signature,
            "t": resolve_template(company),
            "accent": resolve_template(company).accent,
            "money": _money_formatter(company.default_currency),
            "quantity": _quantity,
        }

    async def _pay_url(self, invoice) -> str | None:
        from app.services.online_payment_service import OnlinePaymentService

        return await OnlinePaymentService(self.db).pay_url_for(invoice)

    async def _attach(self, email: OutgoingEmail, html_coroutine, name: str) -> OutgoingEmail:
        """The document itself, as a PDF, on the email. If the PDF can't be
        made, the email still goes: the message has the details."""
        from app.services.document_service import pdf_attachment

        try:
            attachment = await pdf_attachment(await html_coroutine, name)
        except Exception:
            logger.warning("Could not attach %s", name, exc_info=True)
            attachment = None
        if attachment:
            email.attachments.append(attachment)
        return email

    async def compose_invoice_sent(self, invoice_id: uuid.UUID) -> OutgoingEmail | None:
        invoice = await self.invoices.get_by_id(invoice_id)
        if invoice is None:
            raise NotFoundError("Invoice not found", "INVOICE_NOT_FOUND")
        self._adopt(invoice)
        customer = await self.customers.get_by_id(invoice.customer_id)
        if customer is None or not customer.recipient_email:
            return None
        company = await self.company_settings.get_current()
        email = render_email(
            "invoice_sent",
            to=customer.recipient_email,
            subject=f"Invoice {invoice.invoice_number} from {company.company_name}",
            customer=customer,
            invoice=invoice,
            amount_due=invoice.amount_due,
            pay_url=await self._pay_url(invoice),
            **self._base_context(company),
        )
        return await self._attach(email, DocumentService(self.db).invoice_html(invoice.id), document_filename(customer.name, invoice.invoice_number))

    async def compose_debit_note_sent(self, debit_note_id: uuid.UUID) -> OutgoingEmail | None:
        from app.models.debit_note import DebitNote

        note = await self.db.get(DebitNote, debit_note_id)
        if note is None:
            raise NotFoundError("Debit note not found", "DEBIT_NOTE_NOT_FOUND")
        self._adopt(note)
        from app.services.debit_note_service import DebitNoteService

        note = await DebitNoteService(self.db).get(debit_note_id)
        invoice = await self.invoices.get_by_id(note.invoice_id)
        customer = await self.customers.get_by_id(note.customer_id)
        if customer is None or not customer.recipient_email or invoice is None:
            return None
        company = await self.company_settings.get_current()
        email = render_email(
            "debit_note_sent",
            to=customer.recipient_email,
            subject=f"Debit note {note.debit_note_number} from {company.company_name}",
            customer=customer,
            note=note,
            invoice=invoice,
            pay_url=await self._pay_url(invoice) if invoice.amount_due > 0 else None,
            **self._base_context(company),
        )
        return await self._attach(email, DocumentService(self.db).debit_note_html(note.id), document_filename(customer.name, note.debit_note_number))

    async def compose_credit_note_sent(self, credit_note_id: uuid.UUID) -> OutgoingEmail | None:
        from app.models.credit_note import CreditNote

        note = await self.db.get(CreditNote, credit_note_id)
        if note is None:
            raise NotFoundError("Credit note not found", "CREDIT_NOTE_NOT_FOUND")
        self._adopt(note)
        from app.services.credit_note_service import CreditNoteService

        note = await CreditNoteService(self.db).get(credit_note_id)
        invoice = await self.invoices.get_by_id(note.invoice_id)
        customer = await self.customers.get_by_id(note.customer_id)
        if customer is None or not customer.recipient_email or invoice is None:
            return None
        company = await self.company_settings.get_current()
        email = render_email(
            "credit_note_sent",
            to=customer.recipient_email,
            subject=f"Credit note {note.credit_note_number} from {company.company_name}",
            customer=customer,
            note=note,
            invoice=invoice,
            **self._base_context(company),
        )
        return await self._attach(email, DocumentService(self.db).credit_note_html(note.id), document_filename(customer.name, note.credit_note_number))

    async def compose_quote_sent(self, quote_id: uuid.UUID) -> OutgoingEmail | None:
        quote = await self.quotes.get_by_id(quote_id)
        if quote is None:
            raise NotFoundError("Quote not found", "QUOTE_NOT_FOUND")
        self._adopt(quote)
        customer = await self.customers.get_by_id(quote.customer_id)
        if customer is None:
            return None
        from app.services.quote_acceptance import quote_recipient, acceptance_url
        recipient = await quote_recipient(self.db, quote, customer)
        if not recipient:
            return None
        company = await self.company_settings.get_current()
        email = render_email(
            "quote_sent",
            to=recipient,
            subject=f"Quote {quote.quote_number} from {company.company_name}",
            customer=customer,
            quote=quote,
            acceptance_url=acceptance_url(quote),
            **self._base_context(company),
        )
        return await self._attach(email, DocumentService(self.db).quote_html(quote.id), document_filename(customer.name, quote.quote_number))

    async def compose_purchase_order_sent(self, po_id: uuid.UUID) -> OutgoingEmail | None:
        from app.models.purchasing import Supplier
        from app.services.purchasing_service import PurchaseOrderService

        po = await PurchaseOrderService(self.db).get(po_id)
        self._adopt(po)
        supplier = await self.db.get(Supplier, po.supplier_id)
        if supplier is None or not supplier.email:
            return None
        company = await self.company_settings.get_current()
        email = render_email(
            "purchase_order_sent",
            to=supplier.email,
            subject=f"Purchase order {po.po_number} from {company.company_name}",
            supplier=supplier,
            po=po,
            **self._base_context(company),
        )
        return await self._attach(email, DocumentService(self.db).purchase_order_html(po.id), document_filename(supplier.name, po.po_number))

    async def compose_subcontract_offer(self, job_id: uuid.UUID) -> OutgoingEmail | None:
        from app.models.purchasing import Supplier
        from app.services.subcontract_service import SubcontractJobService, portal_url

        job = await SubcontractJobService(self.db).get(job_id)
        self._adopt(job)
        supplier = await self.db.get(Supplier, job.supplier_id)
        # Withdrawn, answered or link turned off since it was queued: nothing to send.
        if supplier is None or not supplier.email or not supplier.portal_token or job.status != "offered":
            return None
        company = await self.company_settings.get_current()
        return render_email(
            "subcontract_offer",
            to=supplier.email,
            subject=f"Job offer from {company.company_name}: {job.title}",
            supplier=supplier,
            job=job,
            link=portal_url(supplier.portal_token),
            **self._base_context(company),
        )

    async def compose_subcontract_update(self, job_id: uuid.UUID, event: str, note: str | None, task: str | None) -> OutgoingEmail | None:
        """Tells a subcontractor the company sent work back, reopened a task,
        added a note, or withdrew the job."""
        from app.models.purchasing import Supplier
        from app.services import platform_email
        from app.services.subcontract_service import SubcontractJobService, portal_url

        job = await SubcontractJobService(self.db).get(job_id)
        self._adopt(job)
        supplier = await self.db.get(Supplier, job.supplier_id)
        if supplier is None or not supplier.email or not supplier.is_active or not supplier.portal_enabled:
            return None
        company = await self.company_settings.get_current()
        name = company.company_name
        headline = {
            "reopened": f"{name} sent back {job.title}: it needs more work",
            "task_reopened": f"{name} reopened a task on {job.title}",
            "note": f"{name} added a note to {job.title}",
            "withdrawn": f"{name} withdrew the job {job.title}",
        }.get(event, f"{name} updated {job.title}")
        link = portal_url(supplier.portal_token) if supplier.portal_token else platform_email.app_link("/sub/sign-in")
        return render_email(
            "subcontract_update",
            to=supplier.email,
            subject=headline,
            supplier=supplier,
            job=job,
            event=event,
            headline=headline,
            note=note,
            task=task,
            link=link,
            **self._base_context(company),
        )

    async def compose_payment_receipt(self, payment_id: uuid.UUID) -> OutgoingEmail | None:
        payment = await self.payments.get_by_id(payment_id)
        if payment is None:
            raise NotFoundError("Payment not found", "PAYMENT_NOT_FOUND")
        self._adopt(payment)
        invoice = await self.invoices.get_by_id(payment.invoice_id)
        if invoice is None:
            raise NotFoundError("Invoice not found", "INVOICE_NOT_FOUND")
        customer = await self.customers.get_by_id(invoice.customer_id)
        if customer is None or not customer.recipient_email:
            return None
        company = await self.company_settings.get_current()
        email = render_email(
            "payment_receipt",
            to=customer.recipient_email,
            subject=f"Payment received for invoice {invoice.invoice_number}",
            customer=customer,
            invoice=invoice,
            payment=payment,
            balance=invoice.amount_due,
            pay_url=await self._pay_url(invoice),
            **self._base_context(company),
        )
        # The invoice as it stands now, showing what's been paid.
        return await self._attach(email, DocumentService(self.db).invoice_html(invoice.id), document_filename(customer.name, invoice.invoice_number))

    async def compose_invoice_reminder(self, invoice_id: uuid.UUID) -> OutgoingEmail | None:
        """Payment reminder, worded for where the invoice stands on the day
        it's actually sent. Returns None if it was paid or voided between
        being scheduled and being sent: no "please pay" after they paid."""
        invoice = await self.invoices.get_by_id(invoice_id)
        if invoice is None:
            raise NotFoundError("Invoice not found", "INVOICE_NOT_FOUND")
        self._adopt(invoice)
        if invoice.status not in REMINDABLE:
            return None
        customer = await self.customers.get_by_id(invoice.customer_id)
        if customer is None or not customer.recipient_email:
            return None
        company = await self.company_settings.get_current()
        days_past_due = (company_today(company.default_timezone) - invoice.due_date).days
        if days_past_due > 0:
            subject = f"Overdue: invoice {invoice.invoice_number} from {company.company_name}"
        elif days_past_due == 0:
            subject = f"Due today: invoice {invoice.invoice_number} from {company.company_name}"
        else:
            subject = f"Reminder: invoice {invoice.invoice_number} is due soon"
        email = render_email(
            "invoice_reminder",
            to=customer.recipient_email,
            subject=subject,
            customer=customer,
            invoice=invoice,
            amount_due=invoice.amount_due,
            days_past_due=days_past_due,
            pay_url=await self._pay_url(invoice),
            **self._base_context(company),
        )
        return await self._attach(email, DocumentService(self.db).invoice_html(invoice.id), document_filename(customer.name, invoice.invoice_number))

    async def compose_test_email(self, to: str) -> OutgoingEmail:
        company = await self.company_settings.get_current()
        return render_email(
            "test_email",
            to=to,
            subject=f"Test email from {company.company_name}",
            **self._base_context(company),
        )


    async def compose_statement(self, customer_id: uuid.UUID, start, end) -> OutgoingEmail | None:
        customer = await self.customers.get_by_id(customer_id)
        if customer is None:
            raise NotFoundError("Customer not found", "CUSTOMER_NOT_FOUND")
        self._adopt(customer)
        if not customer.recipient_email:
            return None
        _, company, template, statement = await DocumentService(self.db).statement(customer_id, start, end)
        email = render_email(
            "statement",
            to=customer.recipient_email,
            subject=f"{template.statement_title} from {company.company_name}: {start:%d %b %Y} to {end:%d %b %Y}",
            customer=customer,
            statement=statement,
            **self._base_context(company),
        )
        return await self._attach(email, DocumentService(self.db).statement_html(customer_id, start, end), document_filename(customer.name, f"Statement {start:%Y-%m-%d} to {end:%Y-%m-%d}"))
