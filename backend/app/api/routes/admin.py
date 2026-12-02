"""The admin site's API: YGT's own team only (PLATFORM_ADMIN_EMAILS)."""
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, require_platform_admin
from app.core.database import CommitBeforeResponseRoute
from app.core.exceptions import AppError, NotFoundError
from app.models.platform import ContactRequest, ErrorLog, SessionBooking, SupportTicket, PlatformSetting
from app.models.user import User
from app.schemas.platform import (
    AdminBookingOut,
    AdminTicketDetail,
    AdminTicketOut,
    AdminTicketReply,
    Availability,
    BookingOut,
    ContactOut,
    ContactUpdate,
    DeleteCompanyIn,
    ExtendTrialIn,
    RefundIn,
    SuspendIn,
    TicketMessageOut,
    TicketOut,
    TicketUpdate,
)
from app.services import password_service
from app.services.admin_service import AdminService
from app.services.billing_service import effective
from app.services.booking_service import BookingService
from app.services.helpdesk_service import HelpdeskService
from app.services import ticket_templates, ticket_attachments
from app.schemas.platform import TicketTemplate
from app.models.billing import Subscription

class YgtDetails(BaseModel):
    bank_name: str | None = Field(default=None, max_length=80)
    account_holder: str | None = Field(default=None, max_length=120)
    account_number: str | None = Field(default=None, max_length=40)
    branch_code: str | None = Field(default=None, max_length=20)
    account_type: str | None = Field(default=None, max_length=40)
    legal_name: str = Field(min_length=1, max_length=200)
    address: str | None = Field(default=None, max_length=500)
    registration_number: str | None = Field(default=None, max_length=60)
    vat_number: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=40)
    website: str | None = Field(default=None, max_length=120)


router = APIRouter(
    route_class=CommitBeforeResponseRoute, prefix="/admin", tags=["admin"], dependencies=[Depends(require_platform_admin)]
)


# ---------- Overview and tenants ----------


@router.get("/visitors")
async def visitors(days: int = Query(default=30, ge=1, le=365), db: AsyncSession = Depends(get_db)):
    """The website's visitors over the last `days` days, today included."""
    from datetime import timedelta
    from app.services import site_visits

    today = site_visits.sa_today()
    return await site_visits.report(db, today - timedelta(days=days - 1), today)



@router.get("/overview")
async def overview(db: AsyncSession = Depends(get_db)):
    return await AdminService(db).overview()


@router.get("/tenants")
async def tenants(search: str | None = Query(default=None, max_length=100), db: AsyncSession = Depends(get_db)):
    return await AdminService(db).tenants(search)


@router.get("/tenants/{company_id}")
async def tenant(company_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    return await AdminService(db).tenant(company_id)


@router.post("/tenants/{company_id}/suspend")
async def suspend(company_id: uuid.UUID, data: SuspendIn, db: AsyncSession = Depends(get_db)):
    service = AdminService(db)
    await service.suspend(company_id, data.reason)
    return await service.tenant(company_id)


@router.post("/tenants/{company_id}/delete")
async def delete_company(
    company_id: uuid.UUID, data: DeleteCompanyIn, db: AsyncSession = Depends(get_db), admin: User = Depends(require_platform_admin)
):
    """Erases a company and all its data. Can't be undone."""
    return await AdminService(db).delete_company(company_id, data.confirm_name, admin)


@router.post("/tenants/{company_id}/unsuspend")
async def unsuspend(company_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    service = AdminService(db)
    await service.unsuspend(company_id)
    return await service.tenant(company_id)


@router.post("/tenants/{company_id}/extend-trial")
async def extend_trial(company_id: uuid.UUID, data: ExtendTrialIn, db: AsyncSession = Depends(get_db)):
    service = AdminService(db)
    await service.extend_trial(company_id, data.days)
    return await service.tenant(company_id)


@router.post("/tenants/{company_id}/people/{user_id}/password-reset", status_code=202)
async def send_password_reset(company_id: uuid.UUID, user_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    """For someone locked out: emails them a link to choose a new password."""
    user = await db.get(User, user_id)
    if user is None or user.company_id != company_id:
        raise NotFoundError("Person not found", "USER_NOT_FOUND")
    await password_service.send_for(db, user, "YGT support")
    return {"ok": True}


@router.post("/tenants/{company_id}/people/{user_id}/mfa-reset", status_code=202)
async def reset_mfa(company_id: uuid.UUID, user_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    """YGT support, after checking who's asking: two-step sign-in off and
    signed out everywhere (e.g. an account owner who lost their phone)."""
    from app.services.auth_service import reset_mfa as reset

    user = await db.get(User, user_id)
    if user is None or user.company_id != company_id:
        raise NotFoundError("Person not found", "USER_NOT_FOUND")
    await reset(db, user)
    return {"ok": True}


@router.post("/payments/{payment_id}/refund")
async def refund(payment_id: uuid.UUID, data: RefundIn, db: AsyncSession = Depends(get_db), admin: User = Depends(require_platform_admin)):
    row = await AdminService(db).refund(payment_id, data.amount_cents, data.reason, admin)
    return {"id": row.id, "status": row.status, "amount_cents": row.amount_cents}


# ---------- Errors and activity ----------


def _error_out(e: ErrorLog, names: dict, full: bool = False) -> dict:
    out = {
        "id": e.id, "created_at": e.created_at, "company_id": e.company_id, "company_name": names.get(e.company_id),
        "user_id": e.user_id, "source": e.source, "request_id": e.request_id, "method": e.method, "path": e.path,
        "error_type": e.error_type, "message": e.message[:300], "resolved_at": e.resolved_at,
    }
    if full:
        out |= {"message": e.message, "traceback": e.traceback}
    return out


@router.get("/errors")
async def errors(
    company_id: uuid.UUID | None = None,
    resolved: bool | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
):
    service = AdminService(db)
    rows = await service.errors(company_id, resolved, limit)
    names = await service.company_names(r.company_id for r in rows)
    return [_error_out(r, names) for r in rows]


@router.get("/errors/{error_id}")
async def error(error_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    row = await db.get(ErrorLog, error_id)
    if row is None:
        raise NotFoundError("Error not found")
    return _error_out(row, await AdminService(db).company_names([row.company_id]), full=True)


@router.post("/errors/{error_id}/resolve")
async def resolve_error(error_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    from datetime import timezone

    row = await db.get(ErrorLog, error_id)
    if row is None:
        raise NotFoundError("Error not found")
    row.resolved_at = None if row.resolved_at else datetime.now(timezone.utc)
    await db.flush()
    return {"resolved_at": row.resolved_at}


@router.get("/activity")
async def activity(
    company_id: uuid.UUID | None = None,
    search: str | None = Query(default=None, max_length=100),
    before: datetime | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
):
    service = AdminService(db)
    rows = await service.activity(company_id, search, limit, before)
    names = await service.company_names(r.company_id for r in rows)
    return [
        {
            "id": r.id, "created_at": r.created_at, "company_id": r.company_id, "company_name": names.get(r.company_id),
            "actor_email": r.actor_email, "method": r.method, "route": r.route, "entity_id": r.entity_id,
            "status_code": r.status_code, "ip": r.ip,
        }
        for r in rows
    ]


# ---------- Help desk ----------


async def _ticket_rows(db: AsyncSession, tickets: list[SupportTicket]) -> list[AdminTicketOut]:
    names = await AdminService(db).company_names(t.company_id for t in tickets)
    people = {u.id: u for u in await db.scalars(select(User).where(User.id.in_({t.created_by for t in tickets if t.created_by})))} if tickets else {}
    subs = {s.company_id: s for s in await db.scalars(select(Subscription).where(Subscription.company_id.in_({t.company_id for t in tickets})))} if tickets else {}
    out = []
    for t in tickets:
        person = people.get(t.created_by)
        sub = subs.get(t.company_id)
        out.append(
            AdminTicketOut(
                **TicketOut.model_validate(t).model_dump(),
                **{
                    "company_id": t.company_id, "company_name": names.get(t.company_id, ""), "assigned_to": t.assigned_to,
                    "created_by_name": person.full_name if person else None, "created_by_email": person.email if person else None,
                    "plan": effective(sub).plan.key if sub else None,
                },
            )
        )
    return out


@router.get("/tickets", response_model=list[AdminTicketOut])
async def tickets(status: str | None = None, company_id: uuid.UUID | None = None, db: AsyncSession = Depends(get_db)):
    query = select(SupportTicket)
    if status == "active":
        query = query.where(SupportTicket.status.in_(("open", "in_progress", "waiting")))
    elif status:
        query = query.where(SupportTicket.status == status)
    if company_id:
        query = query.where(SupportTicket.company_id == company_id)
    # Priority support first, then whatever has waited longest for YGT.
    query = query.order_by(SupportTicket.priority_plan.desc(), SupportTicket.last_from_platform, SupportTicket.last_message_at).limit(500)
    return await _ticket_rows(db, list(await db.scalars(query)))


async def _admin_detail(db: AsyncSession, ticket: SupportTicket) -> AdminTicketDetail:
    (row,) = await _ticket_rows(db, [ticket])
    messages = await HelpdeskService(db).messages(ticket, include_internal=True)
    return AdminTicketDetail(**row.model_dump(), messages=[TicketMessageOut.model_validate(m) for m in messages], attachments=await ticket_attachments.list_files(db, ticket.id))


@router.get("/ticket-templates", response_model=list[TicketTemplate])
async def get_ticket_templates(db: AsyncSession = Depends(get_db)):
    return await ticket_templates.templates(db)


@router.put("/ticket-templates", response_model=list[TicketTemplate])
async def save_ticket_templates(data: list[TicketTemplate], db: AsyncSession = Depends(get_db)):
    keys = [t.key for t in data]
    expected = {t["key"] for t in ticket_templates.DEFAULT_TEMPLATES}
    if len(keys) != len(set(keys)) or set(keys) != expected or any(not t.body.strip() or not t.name.strip() for t in data):
        raise AppError("Provide each ticket template exactly once", "INVALID_TEMPLATES", 422)
    row = await db.get(PlatformSetting, "ticket_templates")
    value = {"templates": [t.model_dump() for t in data]}
    if row:
        row.value = value
    else:
        db.add(PlatformSetting(key="ticket_templates", value=value))
    await db.flush()
    return data


@router.get("/tickets/{ticket_id}/attachments/{attachment_id}")
async def ticket_file(ticket_id: uuid.UUID, attachment_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    await HelpdeskService(db).admin_get(ticket_id)
    return await ticket_attachments.download(db, ticket_id, attachment_id)


@router.get("/tickets/{ticket_id}", response_model=AdminTicketDetail)
async def ticket(ticket_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    return await _admin_detail(db, await HelpdeskService(db).admin_get(ticket_id))


@router.post("/tickets/{ticket_id}/messages", response_model=AdminTicketDetail)
async def reply(ticket_id: uuid.UUID, data: AdminTicketReply, db: AsyncSession = Depends(get_db), admin: User = Depends(require_platform_admin)):
    service = HelpdeskService(db)
    ticket = await service.admin_get(ticket_id)
    await service.reply_as_team(ticket, admin, data.body, data.internal)
    return await _admin_detail(db, ticket)


@router.patch("/tickets/{ticket_id}", response_model=AdminTicketDetail)
async def update_ticket(ticket_id: uuid.UUID, data: TicketUpdate, db: AsyncSession = Depends(get_db)):
    service = HelpdeskService(db)
    ticket = await service.update(await service.admin_get(ticket_id), data.status, data.urgency, data.assigned_to)
    return await _admin_detail(db, ticket)


# ---------- Contact us ----------


@router.get("/contact", response_model=list[ContactOut])
async def contact_requests(status: str | None = None, db: AsyncSession = Depends(get_db)):
    query = select(ContactRequest).order_by(ContactRequest.created_at.desc()).limit(500)
    if status:
        query = query.where(ContactRequest.status == status)
    return list(await db.scalars(query))


@router.patch("/contact/{request_id}", response_model=ContactOut)
async def update_contact(request_id: uuid.UUID, data: ContactUpdate, db: AsyncSession = Depends(get_db)):
    row = await db.get(ContactRequest, request_id)
    if row is None:
        raise NotFoundError("Not found")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(row, field, value)
    await db.flush()
    return row


# ---------- Sessions ----------


def _booking(row: SessionBooking, names: dict) -> AdminBookingOut:
    return AdminBookingOut(**BookingOut.model_validate(row).model_dump(), company_id=row.company_id, company_name=names.get(row.company_id, ""))


@router.get("/bookings", response_model=list[AdminBookingOut])
async def bookings(upcoming: bool = True, db: AsyncSession = Depends(get_db)):
    from datetime import timezone

    query = select(SessionBooking)
    if upcoming:
        query = query.where(SessionBooking.starts_at >= datetime.now(timezone.utc)).order_by(SessionBooking.starts_at)
    else:
        query = query.order_by(SessionBooking.starts_at.desc())
    rows = list(await db.scalars(query.limit(500)))
    names = await AdminService(db).company_names(r.company_id for r in rows)
    return [_booking(r, names) for r in rows]


@router.post("/bookings/{booking_id}/cancel", response_model=AdminBookingOut)
async def cancel_booking(booking_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    row = await BookingService(db).cancel(booking_id, by_team=True)
    names = await AdminService(db).company_names([row.company_id])
    return _booking(row, names)


@router.get("/ygt-details")
async def ygt_details(db: AsyncSession = Depends(get_db)) -> dict:
    """YGT's legal details as printed on subscriber invoices."""
    from app.services import subscription_invoices

    return await subscription_invoices.get_details(db)


@router.put("/ygt-details")
async def save_ygt_details(data: YgtDetails, db: AsyncSession = Depends(get_db)) -> dict:
    """Takes effect from the next invoice; issued ones keep their details.
    Adding a VAT number turns new invoices into tax invoices with VAT."""
    from app.services import subscription_invoices

    return await subscription_invoices.save_details(db, data.model_dump())


@router.get("/booking-settings", response_model=Availability)
async def booking_settings(db: AsyncSession = Depends(get_db)):
    return await BookingService(db).availability()


@router.put("/booking-settings", response_model=Availability)
async def save_booking_settings(data: Availability, db: AsyncSession = Depends(get_db)):
    return await BookingService(db).save_availability(data)


@router.post("/subscription-invoices/{invoice_id}/confirm-payment")
async def confirm_manual_payment(invoice_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    from app.services.manual_billing import confirm_payment
    return await confirm_payment(db, invoice_id)
