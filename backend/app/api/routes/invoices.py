import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db, plan_room, require_invoice_correction, require_role
from app.api.email_dispatch import commit_and_enqueue, commit_and_enqueue_each
from app.core.database import CommitBeforeResponseRoute
from app.core.exceptions import ConflictError
from app.models.enums import InvoiceStatus, UserRole
from app.models.reminder import ReminderLog
from app.models.user import User
from app.schemas.invoice import (
    InvoiceCreate,
    InvoiceFromQuote,
    InvoicePartFromQuote,
    QuoteBilling,
    InvoiceOut,
    InvoiceUpdate,
    OverdueRefreshResult,
    ReminderOut,
    RemindersQueued,
)
from app.services.document_service import DocumentService
from app.services.invoice_service import InvoiceService
from app.services.reminder_service import ReminderService
from app.tasks.email_tasks import send_invoice_email_task, send_invoice_reminder_task

router = APIRouter(route_class=CommitBeforeResponseRoute, prefix="/invoices", tags=["invoices"])

_can_write = require_role(UserRole.ADMIN, UserRole.MANAGER, UserRole.STAFF)
_invoice_room = Depends(plan_room("invoices_this_month"))


@router.post("", response_model=InvoiceOut, status_code=201, dependencies=[_invoice_room])
async def create_invoice(
    data: InvoiceCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_can_write),
):
    return await InvoiceService(db).create_invoice(data, created_by_id=current_user.id)


@router.post("/from-quote/{quote_id}", response_model=InvoiceOut, status_code=201, dependencies=[_invoice_room])
async def create_invoice_from_quote(
    quote_id: uuid.UUID,
    data: InvoiceFromQuote,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_can_write),
):
    return await InvoiceService(db).create_from_quote(quote_id, data, created_by_id=current_user.id)


@router.get("/from-quote/{quote_id}/billing", response_model=QuoteBilling)
async def quote_billing(quote_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    """How much of the quote is invoiced so far, and by which invoices."""
    return await InvoiceService(db).quote_billing(quote_id)


@router.post("/from-quote/{quote_id}/part", response_model=InvoiceOut, status_code=201, dependencies=[_invoice_room])
async def create_part_invoice(
    quote_id: uuid.UUID,
    data: InvoicePartFromQuote,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_can_write),
):
    """A deposit, a stage or the balance of an accepted quote, as a draft
    invoice to review and send."""
    return await InvoiceService(db).create_part_from_quote(quote_id, data, created_by_id=current_user.id)


@router.get("", response_model=list[InvoiceOut])
async def list_invoices(
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    customer_id: uuid.UUID | None = Query(default=None),
    status_filter: InvoiceStatus | None = Query(default=None, alias="status"),
    # "due": soonest due date first (the dashboard's "Who owes you?").
    sort: Literal["created", "due"] = Query("created"),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return await InvoiceService(db).list_invoices(
        offset=offset, limit=limit, customer_id=customer_id, status=status_filter, sort=sort
    )


@router.post("/refresh-overdue", response_model=OverdueRefreshResult)
async def refresh_overdue_invoices(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_role(UserRole.ADMIN, UserRole.MANAGER)),
):
    updated = await InvoiceService(db).refresh_overdue_invoices()
    return OverdueRefreshResult(updated=updated)


@router.post("/send-reminders", response_model=RemindersQueued)
async def send_due_reminders(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_role(UserRole.ADMIN, UserRole.MANAGER)),
):
    """Runs the daily reminder pass now (the same logic Celery beat runs at
    07:00). Safe to repeat: each schedule step is sent at most once."""
    from app.tasks.messaging_tasks import send_whatsapp_reminder_task

    claimed = await ReminderService(db).claim_due_reminders()
    await commit_and_enqueue_each(
        db, send_invoice_reminder_task, [(str(r.invoice_id),) for r in claimed]
    )
    await commit_and_enqueue_each(db, send_whatsapp_reminder_task, [(str(r.invoice_id),) for r in claimed])
    return RemindersQueued(queued=len(claimed))


@router.get("/{invoice_id}", response_model=InvoiceOut)
async def get_invoice(
    invoice_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return await InvoiceService(db).get_invoice(invoice_id)


@router.get("/{invoice_id}/pay-link")
async def invoice_pay_link(invoice_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    """The customer's "Pay now" link, to share by WhatsApp or SMS. `url` is
    None until online payments are switched on (Settings > Online
    payments), or once nothing is left to pay; `available` says which."""
    from app.services.online_payment_service import OnlinePaymentService

    service = OnlinePaymentService(db)
    invoice = await InvoiceService(db).get_invoice(invoice_id)
    return {"available": await service.connection() is not None, "url": await service.pay_url_for(invoice)}


@router.patch("/{invoice_id}", response_model=InvoiceOut)
async def update_invoice(
    invoice_id: uuid.UUID,
    data: InvoiceUpdate,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(_can_write),
):
    return await InvoiceService(db).update_invoice(invoice_id, data)


@router.delete("/{invoice_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_invoice(
    invoice_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(_can_write),
):
    await InvoiceService(db).delete_invoice(invoice_id)


@router.post("/{invoice_id}/send", response_model=InvoiceOut)
async def send_invoice(
    invoice_id: uuid.UUID,
    notify: bool = Query(True, description="Email the invoice to the customer"),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(_can_write),
):
    invoice = await InvoiceService(db).transition_status(invoice_id, InvoiceStatus.SENT)
    if notify:
        await commit_and_enqueue(db, send_invoice_email_task, str(invoice.id))
    return invoice


_RESENDABLE = {InvoiceStatus.SENT, InvoiceStatus.PARTIALLY_PAID, InvoiceStatus.OVERDUE, InvoiceStatus.PAID}


@router.post("/{invoice_id}/resend", response_model=InvoiceOut)
async def resend_invoice(
    invoice_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(_can_write),
):
    """Emails an invoice that has already gone out again ("please resend"),
    without changing its status."""
    invoice = await InvoiceService(db).get_invoice(invoice_id)
    if invoice.status not in _RESENDABLE:
        raise ConflictError("Only an invoice that has been sent can be sent again", "INVOICE_NOT_RESENDABLE")
    await commit_and_enqueue(db, send_invoice_email_task, str(invoice.id))
    return invoice


@router.post("/{invoice_id}/void", response_model=InvoiceOut)
async def void_invoice(
    invoice_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_role(UserRole.ADMIN, UserRole.MANAGER)),
):
    return await InvoiceService(db).transition_status(invoice_id, InvoiceStatus.VOID)


@router.post("/{invoice_id}/correct", response_model=InvoiceOut, status_code=201, dependencies=[_invoice_room])
async def correct_invoice(
    invoice_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_invoice_correction()),
):
    """Edit for a sent, unpaid invoice: voids it and returns a draft copy
    to fix and send. Managers and admins, and staff an admin trusts with it
    (the admins are told each time one of them does)."""
    service = InvoiceService(db)
    old_number = (await service.get_invoice(invoice_id)).invoice_number
    copy = await service.correct(invoice_id, created_by_id=user.id)
    if user.role == UserRole.STAFF:
        await _tell_admins_of_correction(db, user, old_number, copy)
    return copy


async def _tell_admins_of_correction(db: AsyncSession, by: User, old_number: str, copy) -> None:
    from sqlalchemy import select

    from app.services.notify import notify

    admins = await db.scalars(select(User).where(User.role == UserRole.ADMIN, User.is_active.is_(True), User.id != by.id))
    for admin in list(admins):
        await notify(
            db, admin, kind="invoice_corrected",
            title=f"{by.full_name} corrected invoice {old_number}: it's void, and {copy.invoice_number} replaces it",
            link=f"/invoices/{copy.id}",
            params={"by": by.full_name, "old": old_number, "new": copy.invoice_number},
            key=f"invoice-corrected:{old_number}:{copy.invoice_number}",
        )


@router.post("/{invoice_id}/copy", response_model=InvoiceOut, status_code=201, dependencies=[_invoice_room])
async def copy_void_invoice(
    invoice_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(_can_write),
):
    """A voided invoice as a new draft, to fix and send instead of retyping it."""
    return await InvoiceService(db).copy_void(invoice_id, created_by_id=user.id)


@router.post("/{invoice_id}/remind", response_model=ReminderOut, status_code=202)
async def send_reminder_now(
    invoice_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(_can_write),
):
    from app.tasks.messaging_tasks import send_whatsapp_reminder_task

    claimed = await ReminderService(db).claim_manual_reminder(invoice_id)
    log = await db.get(ReminderLog, claimed.log_id)
    await commit_and_enqueue(db, send_invoice_reminder_task, str(invoice_id))
    await commit_and_enqueue(db, send_whatsapp_reminder_task, str(invoice_id))
    return log


@router.get("/{invoice_id}/reminders", response_model=list[ReminderOut])
async def list_reminders(
    invoice_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return await ReminderService(db).history(invoice_id)


@router.get("/{invoice_id}/document", response_class=HTMLResponse)
async def invoice_document(invoice_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    """The invoice as a printable A4 page, styled by Settings > Documents."""
    return HTMLResponse(await DocumentService(db).invoice_html(invoice_id))
