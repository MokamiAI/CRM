"""Subcontractors (Scale plan): the company's list, documents and job
offers, and the private link each subcontractor uses (no sign-in)."""
import uuid
from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db, plan_feature, require_role
from app.api.email_dispatch import commit_and_enqueue_each
from app.core.database import CommitBeforeResponseRoute
from app.core.exceptions import AppError
from app.core.plans import SUBCONTRACTORS
from app.models.enums import UserRole
from app.models.subcontract import SubcontractJob
from app.models.user import User
from app.repositories.company_settings_repository import CompanySettingsRepository
from app.schemas.subcontract import (
    DocumentKind,
    DocumentOut,
    JobCreate,
    JobDetail,
    JobOut,
    JobUpdate,
    PortalLinkOut,
    PortalOut,
    ProgressIn,
    ReasonIn,
    SubcontractorCreate,
    SubcontractorDetail,
    SubcontractorOut,
    SubcontractorUpdate,
    TaskIn,
    TaskOut,
    TaskUpdate,
    UpdateOut,
)
from app.services.reminder_service import company_today
from app.services.subcontract_service import (
    DOCUMENT_MAX_BYTES,
    PHOTO_MAX_BYTES,
    PHOTOS_PER_UPDATE,
    SubcontractJobService,
    SubcontractorService,
)
from app.services import subcontract_portal as portal
from app.core.tenancy import set_tenant
from app.tasks.email_tasks import send_subcontract_offer_task, send_subcontract_update_task

router = APIRouter(
    route_class=CommitBeforeResponseRoute, tags=["subcontractors"], dependencies=[Depends(plan_feature(SUBCONTRACTORS))]
)
_can_write = require_role(UserRole.ADMIN, UserRole.MANAGER, UserRole.STAFF)

_FILE_HEADERS = {"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox", "Cache-Control": "private, no-store"}


async def _tell_sub(db: AsyncSession, job_id: uuid.UUID, event: str, note: str | None, task: str | None = None) -> None:
    """Emails the subcontractor that work came back to them (sent after the
    change is committed)."""
    from app.api.email_dispatch import commit_and_enqueue

    await commit_and_enqueue(db, send_subcontract_update_task, str(job_id), event, (note or "").strip() or None, task)


async def _today(db: AsyncSession) -> date:
    company = await CompanySettingsRepository(db).get_current()
    return company_today(company.default_timezone)


# ---------- Subcontractors ----------


@router.get("/subcontractors", response_model=list[SubcontractorOut])
async def list_subcontractors(
    search: str | None = Query(default=None, max_length=100),
    trade: str | None = Query(default=None, max_length=80),
    include_inactive: bool = False,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return await SubcontractorService(db).list(await _today(db), search, trade, include_inactive)


@router.get("/subcontractors/trades", response_model=list[str])
async def list_trades(db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    return await SubcontractorService(db).trades()


@router.post("/subcontractors", response_model=SubcontractorDetail, status_code=status.HTTP_201_CREATED)
async def create_subcontractor(data: SubcontractorCreate, db: AsyncSession = Depends(get_db), _: User = Depends(_can_write)):
    service = SubcontractorService(db)
    supplier = await service.create(data)
    return await service.detail(supplier.id, await _today(db))


@router.post("/subcontractors/from-supplier/{supplier_id}", response_model=SubcontractorDetail)
async def mark_supplier(supplier_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: User = Depends(_can_write)):
    service = SubcontractorService(db)
    await service.mark(supplier_id)
    return await service.detail(supplier_id, await _today(db))


@router.get("/subcontractors/{supplier_id}", response_model=SubcontractorDetail)
async def get_subcontractor(supplier_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    return await SubcontractorService(db).detail(supplier_id, await _today(db))


@router.patch("/subcontractors/{supplier_id}", response_model=SubcontractorDetail)
async def update_subcontractor(
    supplier_id: uuid.UUID, data: SubcontractorUpdate, db: AsyncSession = Depends(get_db), _: User = Depends(_can_write)
):
    service = SubcontractorService(db)
    await service.update(supplier_id, data)
    return await service.detail(supplier_id, await _today(db))


@router.post("/subcontractors/{supplier_id}/link", response_model=SubcontractorDetail)
async def new_link(supplier_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: User = Depends(_can_write)):
    """A new private link; the previous one stops working."""
    service = SubcontractorService(db)
    await service.new_link(supplier_id)
    return await service.detail(supplier_id, await _today(db))


@router.delete("/subcontractors/{supplier_id}/link", response_model=SubcontractorDetail)
async def turn_off_link(supplier_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: User = Depends(_can_write)):
    service = SubcontractorService(db)
    await service.turn_off_link(supplier_id)
    return await service.detail(supplier_id, await _today(db))


# ---------- Documents ----------


@router.post("/subcontractors/{supplier_id}/documents", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
async def add_document(
    supplier_id: uuid.UUID,
    kind: DocumentKind = Form(...),
    label: str | None = Form(default=None, max_length=120),
    reference: str | None = Form(default=None, max_length=120),
    expires_on: date | None = Form(default=None),
    file: UploadFile | None = File(default=None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(_can_write),
):
    content = await file.read(DOCUMENT_MAX_BYTES + 1) if file is not None else None
    return await SubcontractorService(db).add_document(
        supplier_id, kind=kind, label=label, reference=reference, expires_on=expires_on,
        filename=file.filename if file is not None else None, content=content, user=user,
    )


@router.get("/subcontractor-documents/{document_id}/file", include_in_schema=False)
async def download_document(document_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    doc = await SubcontractorService(db).get_document(document_id, with_data=True)
    if not doc.data:
        raise AppError("No file was added to this document", "DOCUMENT_NO_FILE", 404)
    return Response(
        doc.data, media_type=doc.content_type,
        headers={**_FILE_HEADERS, "Content-Disposition": f"attachment; filename*=UTF-8''{quote(doc.filename or 'document')}"},
    )


@router.delete("/subcontractor-documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_document(document_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: User = Depends(_can_write)):
    await SubcontractorService(db).remove_document(document_id)


# ---------- Jobs ----------


@router.get("/subcontract-jobs", response_model=list[JobOut])
async def list_jobs(
    status_filter: str | None = Query(default=None, alias="status", max_length=20),
    supplier_id: uuid.UUID | None = None,
    deal_id: uuid.UUID | None = None,
    open_only: bool = Query(False, alias="open"),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return await SubcontractJobService(db).list(status=status_filter, supplier_id=supplier_id, deal_id=deal_id, open_only=open_only)


@router.post("/subcontract-jobs", response_model=list[JobOut], status_code=status.HTTP_201_CREATED)
async def offer_job(data: JobCreate, db: AsyncSession = Depends(get_db), user: User = Depends(_can_write)):
    """Offers the job to each subcontractor chosen: one job each."""
    service = SubcontractJobService(db)
    jobs = await service.offer(data, user)
    out = await service._out(jobs)
    from app.models.purchasing import Supplier

    emailed = []
    for job, row in zip(jobs, out):
        supplier = await db.get(Supplier, job.supplier_id)
        if data.send_email and supplier.email:
            emailed.append((str(job.id),))
            row["emailed"] = True
    await commit_and_enqueue_each(db, send_subcontract_offer_task, emailed)
    return out


@router.get("/subcontract-jobs/{job_id}", response_model=JobDetail)
async def get_job(job_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    return await SubcontractJobService(db).detail(job_id)


@router.patch("/subcontract-jobs/{job_id}", response_model=JobDetail)
async def edit_job(job_id: uuid.UUID, data: JobUpdate, db: AsyncSession = Depends(get_db), _: User = Depends(_can_write)):
    service = SubcontractJobService(db)
    await service.edit(job_id, data)
    return await service.detail(job_id)


@router.post("/subcontract-jobs/{job_id}/resend", response_model=JobDetail)
async def resend_offer(job_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: User = Depends(_can_write)):
    from app.models.purchasing import Supplier

    service = SubcontractJobService(db)
    job = await service.get(job_id)
    if job.status != "offered":
        raise AppError("This job has already been answered", "SUBCONTRACT_JOB_ANSWERED", 409)
    supplier = await db.get(Supplier, job.supplier_id)
    if not supplier.email:
        raise AppError("Add an email address for this subcontractor first, or send the link on WhatsApp", "SUBCONTRACTOR_NO_EMAIL", 422)
    await SubcontractorService(db).ensure_link(supplier)
    await commit_and_enqueue_each(db, send_subcontract_offer_task, [(str(job.id),)])
    return await service.detail(job_id)


@router.post("/subcontract-jobs/{job_id}/withdraw", response_model=JobDetail)
async def withdraw_job(job_id: uuid.UUID, data: ReasonIn, db: AsyncSession = Depends(get_db), user: User = Depends(_can_write)):
    service = SubcontractJobService(db)
    await service.withdraw(job_id, user, data.reason)
    detail = await service.detail(job_id)
    await _tell_sub(db, job_id, "withdrawn", data.reason)
    return detail


@router.post("/subcontract-jobs/{job_id}/confirm", response_model=JobDetail)
async def confirm_job(job_id: uuid.UUID, data: ReasonIn, db: AsyncSession = Depends(get_db), user: User = Depends(_can_write)):
    service = SubcontractJobService(db)
    await service.confirm(job_id, user, data.reason)
    return await service.detail(job_id)


@router.post("/subcontract-jobs/{job_id}/reopen", response_model=JobDetail)
async def reopen_job(job_id: uuid.UUID, data: ReasonIn, db: AsyncSession = Depends(get_db), user: User = Depends(_can_write)):
    service = SubcontractJobService(db)
    await service.reopen(job_id, user, data.reason)
    detail = await service.detail(job_id)
    await _tell_sub(db, job_id, "reopened", data.reason)
    return detail


@router.post("/subcontract-jobs/{job_id}/updates", response_model=UpdateOut, status_code=status.HTTP_201_CREATED)
async def add_team_update(job_id: uuid.UUID, data: ProgressIn, db: AsyncSession = Depends(get_db), user: User = Depends(_can_write)):
    """The company's own note on a job (e.g. after a site visit)."""
    service = SubcontractJobService(db)
    job = await service.get(job_id, lock=True)
    update = await service.add_progress(job, progress=data.progress, note=data.note, photos=[], author=user)
    if (data.note or "").strip():
        await _tell_sub(db, job.id, "note", data.note.strip())
    return {**{c: getattr(update, c) for c in ("id", "event", "progress", "note", "author_id", "created_at")}, "photo_ids": []}


@router.post("/subcontract-jobs/{job_id}/tasks", response_model=JobDetail, status_code=status.HTTP_201_CREATED)
async def add_task(job_id: uuid.UUID, data: TaskIn, db: AsyncSession = Depends(get_db), user: User = Depends(_can_write)):
    service = SubcontractJobService(db)
    await service.add_task(job_id, data, user)
    return await service.detail(job_id)


@router.patch("/subcontract-tasks/{task_id}", response_model=JobDetail)
async def edit_task(task_id: uuid.UUID, data: TaskUpdate, db: AsyncSession = Depends(get_db), _: User = Depends(_can_write)):
    service = SubcontractJobService(db)
    task = await service.edit_task(task_id, data)
    return await service.detail(task.job_id)


@router.delete("/subcontract-tasks/{task_id}", response_model=JobDetail)
async def delete_task(task_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: User = Depends(_can_write)):
    service = SubcontractJobService(db)
    job = await service.delete_task(task_id)
    return await service.detail(job.id)


@router.post("/subcontract-tasks/{task_id}/reopen", response_model=JobDetail)
async def reopen_task(task_id: uuid.UUID, data: ReasonIn, db: AsyncSession = Depends(get_db), user: User = Depends(_can_write)):
    service = SubcontractJobService(db)
    task = await service.reopen_task(task_id, user, data.reason)
    detail = await service.detail(task.job_id)
    await _tell_sub(db, task.job_id, "task_reopened", data.reason, task.title)
    return detail


@router.get("/subcontract-photos/{photo_id}", include_in_schema=False)
async def get_photo(photo_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    photo = await SubcontractJobService(db).photo(photo_id)
    return Response(photo.data, media_type=photo.content_type, headers=_FILE_HEADERS)


# ---------- The subcontractor's private link (no sign-in) ----------

public_router = APIRouter(route_class=CommitBeforeResponseRoute, prefix="/public/sub", tags=["subcontractor site"])

_NO_STORE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex"}


class SignInStart(BaseModel):
    # Typed in, or taken from a company's link (which knows their email).
    email: str | None = Field(default=None, max_length=255)
    link: str | None = Field(default=None, max_length=64)


class SignInVerify(SignInStart):
    code: str = Field(min_length=6, max_length=6)


async def _email_from(db: AsyncSession, data: SignInStart) -> str:
    if data.link:
        record = await portal.link_record(db, data.link)
        return portal.clean_email(record.email) if record else ""
    return portal.clean_email(data.email)


async def _signed_in(request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    header = request.headers.get("authorization", "")
    token = header[7:].strip() if header.lower().startswith("bearer ") else None
    response.headers.update(_NO_STORE)
    return await portal.session_for(db, token)


async def _job(db: AsyncSession, session, job_id: uuid.UUID):
    """Their job, and the company it's from (its plan must include subcontractors)."""
    _, job = await portal.job_for(db, session, job_id)
    return await SubcontractJobService(db).get(job.id, lock=True)


@public_router.get("/link/{token}", response_model=PortalLinkOut)
async def link_details(token: str, response: Response, db: AsyncSession = Depends(get_db)):
    """A company's link: who it's for, so the sign-in page can greet them
    and send the code without them typing their email."""
    response.headers.update(_NO_STORE)
    record = await portal.link_record(db, token)
    if record is None:
        raise AppError("This link isn't active. Sign in with your email, or ask the company for a new link.", "SUBCONTRACTOR_LINK_INVALID", 404)
    set_tenant(db, record.company_id)
    company = await CompanySettingsRepository(db).get_current()
    email = portal.clean_email(record.email)
    return {"name": record.contact_name or record.name, "company_name": company.company_name, "email_hint": portal.mask(email) if email else None}


@public_router.post("/sign-in/start", status_code=status.HTTP_202_ACCEPTED)
async def sign_in_start(data: SignInStart, response: Response, db: AsyncSession = Depends(get_db)):
    """Emails a 6-digit code. The answer is the same whether or not the
    email is known, so it can't be used to find out who works with whom."""
    response.headers.update(_NO_STORE)
    email = await _email_from(db, data)
    if "@" not in email:
        raise AppError("Enter your email address", "EMAIL_REQUIRED", 422)
    await portal.send_code(db, email)
    return {"sent_to": portal.mask(email)}


@public_router.post("/sign-in/verify")
async def sign_in_verify(data: SignInVerify, request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    response.headers.update(_NO_STORE)
    email = await _email_from(db, data)
    token, expires = await portal.verify_code(db, email, data.code, request.headers.get("user-agent"))
    return {"token": token, "expires_at": expires}


@public_router.post("/sign-out", status_code=status.HTTP_204_NO_CONTENT)
async def sign_out(everywhere: bool = Query(False), session=Depends(_signed_in), db: AsyncSession = Depends(get_db)):
    await portal.sign_out(db, session, everywhere=everywhere)


@public_router.get("/me", response_model=PortalOut)
async def me(session=Depends(_signed_in), db: AsyncSession = Depends(get_db)):
    return await portal.overview(db, session)


@public_router.post("/jobs/{job_id}/accept", response_model=PortalOut)
async def portal_accept(job_id: uuid.UUID, session=Depends(_signed_in), db: AsyncSession = Depends(get_db)):
    service = SubcontractJobService(db)
    job = await _job(db, session, job_id)
    was = job.status
    await service.accept(job)
    if was != job.status:
        await service.tell_company(job, "accepted")
    return await portal.overview(db, session)


@public_router.post("/jobs/{job_id}/decline", response_model=PortalOut)
async def portal_decline(job_id: uuid.UUID, data: ReasonIn, session=Depends(_signed_in), db: AsyncSession = Depends(get_db)):
    service = SubcontractJobService(db)
    job = await _job(db, session, job_id)
    was = job.status
    await service.decline(job, data.reason)
    if was != job.status:
        await service.tell_company(job, "declined", job.decline_reason)
    return await portal.overview(db, session)


@public_router.post("/jobs/{job_id}/updates", response_model=PortalOut)
async def portal_progress(
    job_id: uuid.UUID,
    progress: int | None = Form(default=None, ge=0, le=100),
    note: str | None = Form(default=None, max_length=2000),
    photos: list[UploadFile] = File(default=[]),
    session=Depends(_signed_in),
    db: AsyncSession = Depends(get_db),
):
    if len(photos) > PHOTOS_PER_UPDATE:
        raise AppError(f"Add up to {PHOTOS_PER_UPDATE} photos at a time", "PHOTO_LIMIT", 422)
    contents = [await photo.read(PHOTO_MAX_BYTES + 1) for photo in photos]
    service = SubcontractJobService(db)
    job = await _job(db, session, job_id)
    await service.add_progress(job, progress=progress, note=note, photos=contents, author=None)
    await service.tell_company(job, "progress", (note or "").strip() or None)
    return await portal.overview(db, session)


@public_router.post("/tasks/{task_id}/done", response_model=PortalOut)
async def portal_tick_task(
    task_id: uuid.UUID,
    note: str | None = Form(default=None, max_length=2000),
    photos: list[UploadFile] = File(default=[]),
    session=Depends(_signed_in),
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy import select

    from app.core.exceptions import NotFoundError
    from app.core.tenancy import set_system
    from app.models.subcontract import SubcontractTask

    if len(photos) > PHOTOS_PER_UPDATE:
        raise AppError(f"Add up to {PHOTOS_PER_UPDATE} photos at a time", "PHOTO_LIMIT", 422)
    contents = [await photo.read(PHOTO_MAX_BYTES + 1) for photo in photos]
    set_system(db)
    job_id = await db.scalar(select(SubcontractTask.job_id).where(SubcontractTask.id == task_id))
    if job_id is None:
        raise NotFoundError("Task not found", "SUBCONTRACT_TASK_NOT_FOUND")
    try:
        await _job(db, session, job_id)
    except NotFoundError:
        raise NotFoundError("Task not found", "SUBCONTRACT_TASK_NOT_FOUND")
    service = SubcontractJobService(db)
    task, job = await service.get_task(task_id)
    if await service.tick_task(job, task, note=note, photos=contents) is not None:
        await service.tell_task(task, job, "task_done")
    return await portal.overview(db, session)


@public_router.post("/jobs/{job_id}/done", response_model=PortalOut)
async def portal_done(job_id: uuid.UUID, data: ReasonIn, session=Depends(_signed_in), db: AsyncSession = Depends(get_db)):
    service = SubcontractJobService(db)
    job = await _job(db, session, job_id)
    was = job.status
    await service.complete(job, data.reason)
    if was != job.status:
        await service.tell_company(job, "completed", (data.reason or "").strip() or None)
    return await portal.overview(db, session)


@public_router.get("/jobs/{job_id}/photos/{photo_id}", include_in_schema=False)
async def portal_photo(job_id: uuid.UUID, photo_id: uuid.UUID, session=Depends(_signed_in), db: AsyncSession = Depends(get_db)):
    job = await _job(db, session, job_id)
    photo = await SubcontractJobService(db).photo(photo_id, [job.id])
    return Response(photo.data, media_type=photo.content_type, headers={**_FILE_HEADERS, **_NO_STORE})
