"""Subcontractors (Scale plan): the list, their documents, the jobs offered
to them, and what they report from their private link.

Rules:
  * A job is offered to one subcontractor at a time; offering to several
    makes one job each, so each answers for themselves.
  * The subcontractor's link (Supplier.portal_token) shows only their own
    jobs and the amount agreed with them, never the client or other
    subcontractors. A new link makes the old one stop working; turning the
    link off stops it altogether.
  * An accepted job goes on the calendar as an activity for the person who
    offered it. Confirming the finished job ticks that activity off.
  * Each answer or update tells the person who offered the job (and the
    project's owner): in the app, by push, and by email for answers and
    finished jobs. Progress updates don't email, so a busy site doesn't
    fill an inbox."""
from __future__ import annotations

import os
import secrets
import uuid
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.core.config import settings
from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.models.crm import Activity, Deal
from app.models.notification import Notification
from app.models.enums import ActivityType, UserRole
from app.models.purchasing import Supplier
from app.models.subcontract import SubcontractJob, SubcontractorDocument, SubcontractPhoto, SubcontractTask, SubcontractUpdate
from app.models.user import User
from app.repositories.company_settings_repository import CompanySettingsRepository
from app.schemas.subcontract import JobCreate, JobUpdate, SubcontractorCreate, SubcontractorUpdate, TaskIn, TaskUpdate
from app.services.attachment_service import TYPES, _clean_name

EXPIRY_WARNING_DAYS = 30
OPEN_STATUSES = ("offered", "accepted", "completed")

DOCUMENT_MAX_BYTES = 10 * 1024 * 1024
DOCUMENT_TYPES = {ext: TYPES[ext] for ext in (".pdf", ".png", ".jpg", ".jpeg", ".webp", ".heic", ".docx", ".doc")}

# Phones shrink photos to about 300 KB before sending; this leaves room for
# one that couldn't be shrunk, without letting a site fill the database.
PHOTO_MAX_BYTES = 2 * 1024 * 1024
PHOTOS_PER_UPDATE = 6
_PHOTO_MAGIC = {"image/jpeg": (b"\xff\xd8\xff",), "image/png": (b"\x89PNG\r\n\x1a\n",), "image/webp": (b"RIFF",)}


def _clean(value):
    return value.strip() or None if isinstance(value, str) else value


def _now() -> datetime:
    return datetime.now(timezone.utc)


def portal_url(token: str) -> str:
    return f"{settings.FRONTEND_URL.rstrip('/')}/sub/{token}"


def job_link(job_id: uuid.UUID) -> str:
    return f"/subcontractors?tab=jobs&job={job_id}"


def photo_type(content: bytes) -> str:
    for content_type, magics in _PHOTO_MAGIC.items():
        if content.startswith(magics):
            if content_type == "image/webp" and content[8:12] != b"WEBP":
                continue
            return content_type
    raise AppError("Add photos as JPEG, PNG or WebP images", "PHOTO_BAD_TYPE", 422)


_DOC_NAMES = {
    "tax_clearance": "tax clearance",
    "coida": "COIDA letter",
    "cidb": "CIDB grading",
    "public_liability": "public liability insurance",
}


class SubcontractorService:
    def __init__(self, db: AsyncSession):
        self.db = db

    # ---------- The list ----------

    async def _summaries(self, ids: list[uuid.UUID], today: date) -> tuple[dict, dict]:
        if not ids:
            return {}, {}
        soon = today + timedelta(days=EXPIRY_WARNING_DAYS)
        docs = await self.db.execute(
            select(
                SubcontractorDocument.supplier_id,
                func.count().filter(SubcontractorDocument.expires_on < today),
                func.count().filter(SubcontractorDocument.expires_on >= today, SubcontractorDocument.expires_on <= soon),
                func.min(SubcontractorDocument.expires_on).filter(SubcontractorDocument.expires_on >= today),
            )
            .where(SubcontractorDocument.supplier_id.in_(ids))
            .group_by(SubcontractorDocument.supplier_id)
        )
        jobs = await self.db.execute(
            select(SubcontractJob.supplier_id, func.count())
            .where(SubcontractJob.supplier_id.in_(ids), SubcontractJob.status.in_(OPEN_STATUSES))
            .group_by(SubcontractJob.supplier_id)
        )
        return {row[0]: row[1:] for row in docs}, dict(jobs.all())

    def _decorate(self, supplier: Supplier, docs: tuple | None, open_jobs: int) -> dict:
        data = {c: getattr(supplier, c) for c in (
            "id", "name", "contact_name", "email", "phone", "tax_number", "address", "notes",
            "trade", "areas", "rates", "is_active", "portal_enabled", "created_at",
        )}
        expired, expiring, next_expiry = docs or (0, 0, None)
        data.update(
            link_url=portal_url(supplier.portal_token) if supplier.portal_token else None,
            expired=expired, expiring=expiring, next_expiry=next_expiry, open_jobs=open_jobs,
        )
        return data

    async def list(self, today: date, search: str | None = None, trade: str | None = None, include_inactive: bool = False) -> list[dict]:
        query = select(Supplier).where(Supplier.is_subcontractor.is_(True)).order_by(func.lower(Supplier.name))
        if not include_inactive:
            query = query.where(Supplier.is_active.is_(True))
        if trade:
            query = query.where(func.lower(Supplier.trade) == trade.strip().lower())
        if search:
            like = f"%{search.strip()}%"
            query = query.where(
                Supplier.name.ilike(like) | Supplier.contact_name.ilike(like) | Supplier.trade.ilike(like) | Supplier.areas.ilike(like)
            )
        suppliers = list(await self.db.scalars(query))
        docs, jobs = await self._summaries([s.id for s in suppliers], today)
        return [self._decorate(s, docs.get(s.id), jobs.get(s.id, 0)) for s in suppliers]

    async def trades(self) -> list[str]:
        rows = await self.db.scalars(
            select(func.min(Supplier.trade))
            .where(Supplier.is_subcontractor.is_(True), Supplier.trade.is_not(None))
            .group_by(func.lower(Supplier.trade))
            .order_by(func.lower(Supplier.trade))
        )
        return [r for r in rows if r]

    async def get(self, supplier_id: uuid.UUID) -> Supplier:
        supplier = await self.db.get(Supplier, supplier_id)
        if supplier is None or not supplier.is_subcontractor:
            raise NotFoundError("Subcontractor not found", "SUBCONTRACTOR_NOT_FOUND")
        return supplier

    async def detail(self, supplier_id: uuid.UUID, today: date) -> dict:
        supplier = await self.get(supplier_id)
        docs, jobs = await self._summaries([supplier.id], today)
        data = self._decorate(supplier, docs.get(supplier.id), jobs.get(supplier.id, 0))
        data["documents"] = list(await self.db.scalars(
            select(SubcontractorDocument)
            .where(SubcontractorDocument.supplier_id == supplier.id)
            .order_by(SubcontractorDocument.expires_on.asc().nulls_last(), SubcontractorDocument.created_at)
        ))
        return data

    async def create(self, data: SubcontractorCreate) -> Supplier:
        supplier = Supplier(**{k: _clean(v) for k, v in data.model_dump().items()}, is_subcontractor=True)
        supplier.name = data.name.strip()
        self.db.add(supplier)
        await self.db.flush()
        return supplier

    async def mark(self, supplier_id: uuid.UUID) -> Supplier:
        """An existing supplier who also does work on site."""
        supplier = await self.db.get(Supplier, supplier_id)
        if supplier is None:
            raise NotFoundError("Supplier not found", "SUPPLIER_NOT_FOUND")
        supplier.is_subcontractor = True
        await self.db.flush()
        return supplier

    async def update(self, supplier_id: uuid.UUID, data: SubcontractorUpdate) -> Supplier:
        supplier = await self.get(supplier_id)
        for field, value in data.model_dump(exclude_unset=True).items():
            if field == "name" and not (value or "").strip():
                continue
            setattr(supplier, field, _clean(value))
        if supplier.is_active is False:
            # Someone who no longer works with the company keeps no way in.
            supplier.portal_token = None
        await self.db.flush()
        return supplier

    # ---------- The private link ----------

    async def new_link(self, supplier_id: uuid.UUID) -> Supplier:
        supplier = await self.get(supplier_id)
        if not supplier.is_active:
            raise ConflictError("Reactivate this subcontractor before sending them a link", "SUBCONTRACTOR_INACTIVE")
        supplier.portal_token = secrets.token_urlsafe(32)
        supplier.portal_enabled = True
        await self.db.flush()
        return supplier

    async def ensure_link(self, supplier: Supplier) -> str:
        """Offering someone a job means they should see it: access back on."""
        if not supplier.portal_token:
            supplier.portal_token = secrets.token_urlsafe(32)
        supplier.portal_enabled = True
        await self.db.flush()
        return portal_url(supplier.portal_token)

    async def turn_off_link(self, supplier_id: uuid.UUID) -> Supplier:
        """Stop them seeing this company's jobs. Their sign-in still works for
        other companies they work for."""
        supplier = await self.get(supplier_id)
        supplier.portal_token = None
        supplier.portal_enabled = False
        await self.db.flush()
        return supplier

    # ---------- Documents about to expire ----------

    async def warn_documents(self, today: date) -> int:
        """Tells admins and managers once, 30 days before a subcontractor's
        document expires, and again on the day (or the first run after)."""
        from app.services.notify import notify

        docs = (
            await self.db.execute(
                select(SubcontractorDocument, Supplier)
                .join(Supplier, Supplier.id == SubcontractorDocument.supplier_id)
                .where(
                    Supplier.is_active.is_(True),
                    Supplier.is_subcontractor.is_(True),
                    SubcontractorDocument.expires_on.is_not(None),
                    SubcontractorDocument.expires_on >= today - timedelta(days=3),
                    SubcontractorDocument.expires_on <= today + timedelta(days=EXPIRY_WARNING_DAYS),
                )
            )
        ).all()
        if not docs:
            return 0
        people = list(
            await self.db.scalars(select(User).where(User.is_active.is_(True), User.role.in_((UserRole.ADMIN, UserRole.MANAGER))))
        )
        sent = 0
        for doc, supplier in docs:
            expired = doc.expires_on <= today
            what = doc.label if doc.kind == "other" and doc.label else _DOC_NAMES.get(doc.kind, "A document")
            when = doc.expires_on.strftime("%d %b %Y")
            title = (
                f"{supplier.name}'s {what} expired on {when}" if doc.expires_on < today
                else f"{supplier.name}'s {what} expires today" if expired
                else f"{supplier.name}'s {what} expires on {when}"
            )
            params = {"sub": supplier.name, "doc": doc.kind, "label": what, "date": doc.expires_on.isoformat(), "expired": expired}
            key = f"subdoc-{'expired' if expired else 'expiring'}:{doc.id}:{doc.expires_on.isoformat()}"
            for person in people:
                if await notify(
                    self.db, person, kind="subcontract_document", title=title,
                    body="Ask them for the new one and add it on their page in YGT.",
                    link=f"/subcontractors/{supplier.id}", params=params, key=key,
                ):
                    sent += 1
        return sent

    # ---------- Documents ----------

    async def add_document(self, supplier_id: uuid.UUID, *, kind: str, label: str | None, reference: str | None,
                           expires_on: date | None, filename: str | None, content: bytes | None, user: User) -> SubcontractorDocument:
        await self.get(supplier_id)
        if kind == "other" and not (label or "").strip():
            raise AppError("Say what the document is", "DOCUMENT_LABEL_REQUIRED", 422)
        doc = SubcontractorDocument(
            supplier_id=supplier_id, kind=kind, label=_clean(label), reference=_clean(reference), expires_on=expires_on, uploaded_by=user.id
        )
        if content:
            name = _clean_name(filename)
            known = DOCUMENT_TYPES.get(os.path.splitext(name)[1].lower())
            if known is None or (known[1] and not content.startswith(known[1])):
                raise AppError("Attach a PDF, a photo or a Word document", "DOCUMENT_BAD_TYPE", 422)
            if len(content) > DOCUMENT_MAX_BYTES:
                raise AppError("The file must be 10 MB or smaller", "DOCUMENT_TOO_LARGE", 413)
            doc.filename, doc.content_type, doc.size, doc.data = name, known[0], len(content), content
        self.db.add(doc)
        await self.db.flush()
        return doc

    async def get_document(self, document_id: uuid.UUID, with_data: bool = False) -> SubcontractorDocument:
        stmt = select(SubcontractorDocument).where(SubcontractorDocument.id == document_id)
        if with_data:
            stmt = stmt.options(undefer(SubcontractorDocument.data))
        doc = await self.db.scalar(stmt)
        if doc is None:
            raise NotFoundError("Document not found", "DOCUMENT_NOT_FOUND")
        return doc

    async def remove_document(self, document_id: uuid.UUID) -> None:
        await self.db.delete(await self.get_document(document_id))
        await self.db.flush()


class SubcontractJobService:
    def __init__(self, db: AsyncSession):
        self.db = db

    # ---------- Reading ----------

    async def today(self) -> date:
        from app.services.reminder_service import company_today

        company = await CompanySettingsRepository(self.db).get_current()
        return company_today(company.default_timezone)

    async def tasks(self, job_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[SubcontractTask]]:
        if not job_ids:
            return {}
        out: dict[uuid.UUID, list[SubcontractTask]] = {}
        for task in await self.db.scalars(
            select(SubcontractTask).where(SubcontractTask.job_id.in_(job_ids)).order_by(SubcontractTask.position, SubcontractTask.created_at)
        ):
            out.setdefault(task.job_id, []).append(task)
        return out

    @staticmethod
    def task_dict(task: SubcontractTask, today: date) -> dict:
        return {
            **{c: getattr(task, c) for c in ("id", "title", "due_date", "position", "created_by", "created_at", "done_at", "done_note")},
            "overdue": bool(task.due_date and task.due_date < today and task.done_at is None),
        }

    async def _out(self, jobs: list[SubcontractJob]) -> list[dict]:
        tasks = await self.tasks([j.id for j in jobs])
        today = await self.today() if tasks else None
        supplier_ids = {j.supplier_id for j in jobs}
        deal_ids = {j.deal_id for j in jobs if j.deal_id}
        suppliers = {s.id: s for s in await self.db.scalars(select(Supplier).where(Supplier.id.in_(supplier_ids)))} if supplier_ids else {}
        deals = dict((await self.db.execute(select(Deal.id, Deal.title).where(Deal.id.in_(deal_ids)))).all()) if deal_ids else {}
        out = []
        for job in jobs:
            supplier = suppliers.get(job.supplier_id)
            row = {c.key: getattr(job, c.key) for c in SubcontractJob.__table__.columns if c.key != "company_id"}
            row.update(
                supplier_name=supplier.name if supplier else "",
                supplier_phone=supplier.phone if supplier else None,
                deal_title=deals.get(job.deal_id),
                link_url=portal_url(supplier.portal_token) if supplier and supplier.portal_token else None,
            )
            own = tasks.get(job.id, [])
            row.update(
                tasks_total=len(own),
                tasks_done=sum(1 for t in own if t.done_at),
                tasks_overdue=sum(1 for t in own if t.due_date and t.done_at is None and t.due_date < today),
            )
            out.append(row)
        return out

    async def list(self, *, status: str | None = None, supplier_id: uuid.UUID | None = None, deal_id: uuid.UUID | None = None,
                   open_only: bool = False, limit: int = 200) -> list[dict]:
        query = select(SubcontractJob)
        if status:
            query = query.where(SubcontractJob.status == status)
        if open_only:
            query = query.where(SubcontractJob.status.in_(OPEN_STATUSES))
        if supplier_id:
            query = query.where(SubcontractJob.supplier_id == supplier_id)
        if deal_id:
            query = query.where(SubcontractJob.deal_id == deal_id)
        # What needs the company first: finished work to confirm, then
        # offers waiting for an answer, then work under way; soonest first.
        order = case(
            (SubcontractJob.status == "completed", 0), (SubcontractJob.status == "offered", 1),
            (SubcontractJob.status == "accepted", 2), else_=3,
        )
        query = query.order_by(order, SubcontractJob.start_date, SubcontractJob.created_at).limit(limit)
        return await self._out(list(await self.db.scalars(query)))

    async def get(self, job_id: uuid.UUID, lock: bool = False) -> SubcontractJob:
        stmt = select(SubcontractJob).where(SubcontractJob.id == job_id)
        if lock:
            stmt = stmt.with_for_update()
        job = await self.db.scalar(stmt)
        if job is None:
            raise NotFoundError("Job not found", "SUBCONTRACT_JOB_NOT_FOUND")
        return job

    async def updates(self, job_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[dict]]:
        if not job_ids:
            return {}
        updates = list(await self.db.scalars(
            select(SubcontractUpdate).where(SubcontractUpdate.job_id.in_(job_ids)).order_by(SubcontractUpdate.created_at.desc())
        ))
        photos: dict[uuid.UUID, list[uuid.UUID]] = {}
        for update_id, photo_id in (await self.db.execute(
            select(SubcontractPhoto.update_id, SubcontractPhoto.id).where(SubcontractPhoto.job_id.in_(job_ids)).order_by(SubcontractPhoto.created_at)
        )).all():
            photos.setdefault(update_id, []).append(photo_id)
        task_ids = {u.task_id for u in updates if u.task_id}
        titles = dict((await self.db.execute(select(SubcontractTask.id, SubcontractTask.title).where(SubcontractTask.id.in_(task_ids)))).all()) if task_ids else {}
        out: dict[uuid.UUID, list[dict]] = {}
        for u in updates:
            out.setdefault(u.job_id, []).append({
                "id": u.id, "event": u.event, "progress": u.progress, "note": u.note,
                "author_id": u.author_id, "created_at": u.created_at, "photo_ids": photos.get(u.id, []),
                "task_id": u.task_id, "task_title": titles.get(u.task_id),
            })
        return out

    async def detail(self, job_id: uuid.UUID) -> dict:
        job = await self.get(job_id)
        row = (await self._out([job]))[0]
        row["updates"] = (await self.updates([job.id])).get(job.id, [])
        today = await self.today()
        row["tasks"] = [self.task_dict(t, today) for t in (await self.tasks([job.id])).get(job.id, [])]
        return row

    async def photo(self, photo_id: uuid.UUID, job_ids: list[uuid.UUID] | None = None) -> SubcontractPhoto:
        stmt = select(SubcontractPhoto).where(SubcontractPhoto.id == photo_id).options(undefer(SubcontractPhoto.data))
        if job_ids is not None:
            stmt = stmt.where(SubcontractPhoto.job_id.in_(job_ids))
        photo = await self.db.scalar(stmt)
        if photo is None:
            raise NotFoundError("Photo not found", "PHOTO_NOT_FOUND")
        return photo

    # ---------- The company's side ----------

    async def _check_deal(self, deal_id: uuid.UUID | None) -> None:
        if deal_id and await self.db.get(Deal, deal_id) is None:
            raise NotFoundError("Project not found", "DEAL_NOT_FOUND")

    async def offer(self, data: JobCreate, user: User) -> list[SubcontractJob]:
        await self._check_deal(data.deal_id)
        ids = list(dict.fromkeys(data.supplier_ids))
        suppliers = {s.id: s for s in await self.db.scalars(select(Supplier).where(Supplier.id.in_(ids)))}
        jobs = []
        for supplier_id in ids:
            supplier = suppliers.get(supplier_id)
            if supplier is None or not supplier.is_subcontractor:
                raise NotFoundError("Subcontractor not found", "SUBCONTRACTOR_NOT_FOUND")
            if not supplier.is_active:
                raise ConflictError(f"{supplier.name} is inactive", "SUBCONTRACTOR_INACTIVE")
            await SubcontractorService(self.db).ensure_link(supplier)
            job = SubcontractJob(
                supplier_id=supplier_id, deal_id=data.deal_id, title=data.title.strip(), scope=_clean(data.scope),
                site_address=_clean(data.site_address), start_date=data.start_date, end_date=data.end_date,
                amount=data.amount, status="offered", offered_by=user.id,
            )
            self.db.add(job)
            jobs.append(job)
        await self.db.flush()
        for job in jobs:
            for position, task in enumerate(data.tasks):
                self.db.add(SubcontractTask(job_id=job.id, title=task.title.strip(), due_date=task.due_date, position=position, created_by=user.id))
        if data.tasks:
            await self.db.flush()
        return jobs

    # ---------- Tasks ----------

    async def _recalc(self, job: SubcontractJob) -> None:
        """A job with tasks shows the share of tasks done as its progress."""
        await self.db.flush()
        total, done = (await self.db.execute(
            select(func.count(), func.count(SubcontractTask.done_at)).where(SubcontractTask.job_id == job.id)
        )).one()
        if total:
            job.progress = round(100 * done / total)
        await self.db.flush()

    async def get_task(self, task_id: uuid.UUID) -> tuple[SubcontractTask, SubcontractJob]:
        task = await self.db.scalar(select(SubcontractTask).where(SubcontractTask.id == task_id).with_for_update())
        if task is None:
            raise NotFoundError("Task not found", "SUBCONTRACT_TASK_NOT_FOUND")
        return task, await self.get(task.job_id, lock=True)

    @staticmethod
    def _editable(job: SubcontractJob) -> None:
        if job.status not in ("offered", "accepted"):
            raise ConflictError(
                "Tasks can be changed while a job is on offer or under way. Send a finished job back first",
                "SUBCONTRACT_JOB_NOT_UNDER_WAY",
            )

    async def add_task(self, job_id: uuid.UUID, data: TaskIn, user: User) -> SubcontractTask:
        job = await self.get(job_id, lock=True)
        self._editable(job)
        last = await self.db.scalar(select(func.max(SubcontractTask.position)).where(SubcontractTask.job_id == job.id))
        task = SubcontractTask(job_id=job.id, title=data.title.strip(), due_date=data.due_date, position=(last or 0) + 1, created_by=user.id)
        self.db.add(task)
        await self._recalc(job)
        return task

    async def edit_task(self, task_id: uuid.UUID, data: TaskUpdate) -> SubcontractTask:
        task, job = await self.get_task(task_id)
        self._editable(job)
        if task.done_at:
            raise ConflictError("This task is done. Reopen it first", "SUBCONTRACT_TASK_DONE")
        changes = data.model_dump(exclude_unset=True)
        if (changes.get("title") or "").strip():
            task.title = changes["title"].strip()
        if "due_date" in changes:
            task.due_date = changes["due_date"]
        await self.db.flush()
        return task

    async def delete_task(self, task_id: uuid.UUID) -> SubcontractJob:
        task, job = await self.get_task(task_id)
        self._editable(job)
        await self.db.delete(task)
        await self._recalc(job)
        return job

    async def reopen_task(self, task_id: uuid.UUID, user: User, reason: str | None) -> SubcontractTask:
        """Ticked off, but not right: back on their list, with the reason.
        A job they'd marked as done goes back to under way too."""
        task, job = await self.get_task(task_id)
        if job.status not in ("accepted", "completed"):
            raise ConflictError("Only a task on a job under way can be reopened", "SUBCONTRACT_JOB_NOT_UNDER_WAY")
        if not task.done_at:
            raise ConflictError("This task isn't done yet", "SUBCONTRACT_TASK_NOT_DONE")
        if not (reason or "").strip():
            raise AppError("Say what still needs doing", "SUBCONTRACT_REOPEN_NOTE", 422)
        task.done_at, task.done_note = None, None
        if job.status == "completed":
            job.status, job.completed_at = "accepted", None
        self.db.add(SubcontractUpdate(job_id=job.id, author_id=user.id, event="task_reopened", task_id=task.id, note=reason.strip()))
        await self._recalc(job)
        return task

    async def tick_task(self, job: SubcontractJob, task: SubcontractTask, *, note: str | None, photos: list[bytes]) -> SubcontractUpdate | None:
        """The subcontractor says this task is done. Returns None if it already was."""
        if job.status != "accepted":
            raise ConflictError(
                "Accept the job before ticking off tasks" if job.status == "offered" else _closed_message(job.status),
                "SUBCONTRACT_JOB_NOT_UNDER_WAY",
            )
        if task.done_at:
            return None
        checked = self._photos(photos)
        task.done_at, task.done_note = _now(), _clean(note)
        update = SubcontractUpdate(job_id=job.id, event="task_done", task_id=task.id, note=_clean(note))
        self.db.add(update)
        await self.db.flush()
        for content_type, content in checked:
            self.db.add(SubcontractPhoto(update_id=update.id, job_id=job.id, content_type=content_type, size=len(content), data=content))
        await self._recalc(job)
        return update

    async def tell_task(self, task: SubcontractTask, job: SubcontractJob, event: str) -> None:
        """The person who added the task (or offered the job). Commits."""
        from app.services.notify import notify

        person = task.created_by or job.offered_by
        user = await self.db.get(User, person) if person else None
        if user is None:
            return
        supplier = await self.db.get(Supplier, job.supplier_id)
        if event == "task_done":
            title = f"{supplier.name} finished \u201c{task.title}\u201d on {job.title}"
            key = f"subtask:{task.id}:done:{task.done_at:%Y%m%d%H%M%S%f}"
        else:
            title = f"\u201c{task.title}\u201d on {job.title} is overdue ({supplier.name})"
            key = f"subtask-overdue:{task.id}:{task.due_date}"
        await notify(
            self.db, user, kind="subcontract", title=title, body=task.done_note if event == "task_done" else None,
            link=job_link(job.id), key=key, email=event == "task_overdue",
            params={
                "event": event, "sub": supplier.name, "job": job.title, "task": task.title, "progress": job.progress,
                "note": task.done_note if event == "task_done" else None,
                "due": task.due_date.isoformat() if task.due_date else None,
            },
        )

    async def remind_overdue(self, today: date) -> int:
        """Once per task: it's past its date, the job is under way, and it
        isn't ticked off. Tells whoever added it."""
        rows = (await self.db.execute(
            select(SubcontractTask, SubcontractJob)
            .join(SubcontractJob, SubcontractJob.id == SubcontractTask.job_id)
            .where(SubcontractTask.done_at.is_(None), SubcontractTask.due_date < today, SubcontractJob.status == "accepted")
        )).all()
        sent = 0
        for task, job in rows:
            key = f"subtask-overdue:{task.id}:{task.due_date}"
            if await self.db.scalar(select(func.count()).select_from(Notification).where(Notification.key == key)):
                continue
            await self.tell_task(task, job, "task_overdue")
            sent += 1
        return sent

    async def edit(self, job_id: uuid.UUID, data: JobUpdate) -> SubcontractJob:
        job = await self.get(job_id, lock=True)
        if job.status != "offered":
            raise ConflictError("Only a job still waiting for an answer can be changed. Withdraw it and offer it again instead", "SUBCONTRACT_JOB_ANSWERED")
        changes = data.model_dump(exclude_unset=True)
        if "deal_id" in changes:
            await self._check_deal(changes["deal_id"])
        for field, value in changes.items():
            if field == "title" and not (value or "").strip():
                continue
            if field in ("start_date",) and value is None:
                continue
            setattr(job, field, _clean(value))
        if job.end_date and job.end_date < job.start_date:
            raise AppError("The end date can't be before the start date", "SUBCONTRACT_JOB_DATES", 422)
        await self.db.flush()
        return job

    async def withdraw(self, job_id: uuid.UUID, user: User, reason: str | None) -> SubcontractJob:
        job = await self.get(job_id, lock=True)
        if job.status not in ("offered", "accepted"):
            raise ConflictError("Only a job on offer or under way can be withdrawn", "SUBCONTRACT_JOB_NOT_WITHDRAWABLE")
        job.status = "withdrawn"
        if job.activity_id:
            activity = await self.db.get(Activity, job.activity_id)
            if activity is not None and not activity.done:
                await self.db.delete(activity)
            job.activity_id = None
        self.db.add(SubcontractUpdate(job_id=job.id, author_id=user.id, event="withdrawn", note=_clean(reason)))
        await self.db.flush()
        return job

    async def confirm(self, job_id: uuid.UUID, user: User, note: str | None) -> SubcontractJob:
        job = await self.get(job_id, lock=True)
        if job.status != "completed":
            raise ConflictError("The subcontractor hasn't marked this job as done yet", "SUBCONTRACT_JOB_NOT_COMPLETED")
        job.status, job.confirmed_at, job.progress = "confirmed", _now(), 100
        if job.activity_id:
            activity = await self.db.get(Activity, job.activity_id)
            if activity is not None and not activity.done:
                activity.done, activity.status, activity.done_at = True, "done", _now()
        self.db.add(SubcontractUpdate(job_id=job.id, author_id=user.id, event="confirmed", note=_clean(note)))
        await self.db.flush()
        return job

    async def reopen(self, job_id: uuid.UUID, user: User, note: str | None) -> SubcontractJob:
        """Marked done, but it isn't: back to under way, with the reason."""
        job = await self.get(job_id, lock=True)
        if job.status != "completed":
            raise ConflictError("Only a job marked as done can be sent back", "SUBCONTRACT_JOB_NOT_COMPLETED")
        if not (note or "").strip():
            raise AppError("Say what still needs doing", "SUBCONTRACT_REOPEN_NOTE", 422)
        job.status, job.completed_at = "accepted", None
        self.db.add(SubcontractUpdate(job_id=job.id, author_id=user.id, event="reopened", note=note.strip()))
        await self.db.flush()
        return job

    @staticmethod
    def _photos(photos: list[bytes]) -> list[tuple[str, bytes]]:
        if len(photos) > PHOTOS_PER_UPDATE:
            raise AppError(f"Add up to {PHOTOS_PER_UPDATE} photos at a time", "PHOTO_LIMIT", 422)
        checked = []
        for content in photos:
            if not content:
                continue
            if len(content) > PHOTO_MAX_BYTES:
                raise AppError("Each photo must be 2 MB or smaller", "PHOTO_TOO_LARGE", 413)
            checked.append((photo_type(content), content))
        return checked

    async def add_progress(self, job: SubcontractJob, *, progress: int | None, note: str | None,
                           photos: list[bytes], author: User | None) -> SubcontractUpdate:
        if job.status != "accepted":
            raise ConflictError(
                "Accept the job before adding progress" if job.status == "offered" else _closed_message(job.status),
                "SUBCONTRACT_JOB_NOT_UNDER_WAY",
            )
        note = _clean(note)
        if progress is None and not note and not photos:
            raise AppError("Add a percentage, a note or a photo", "SUBCONTRACT_UPDATE_EMPTY", 422)
        if progress is not None and await self.db.scalar(
            select(func.count()).select_from(SubcontractTask).where(SubcontractTask.job_id == job.id)
        ):
            raise AppError("This job's progress comes from its task list: tick off tasks instead", "SUBCONTRACT_PROGRESS_FROM_TASKS", 422)
        checked = self._photos(photos)
        update = SubcontractUpdate(job_id=job.id, author_id=author.id if author else None, event="progress", progress=progress, note=note)
        self.db.add(update)
        await self.db.flush()
        for content_type, content in checked:
            self.db.add(SubcontractPhoto(update_id=update.id, job_id=job.id, content_type=content_type, size=len(content), data=content))
        if progress is not None:
            job.progress = progress
        await self.db.flush()
        return update

    # ---------- The subcontractor's answers (from their link) ----------

    async def accept(self, job: SubcontractJob) -> SubcontractJob:
        if job.status == "accepted":
            return job
        if job.status != "offered":
            raise ConflictError(_closed_message(job.status), "SUBCONTRACT_JOB_CLOSED")
        supplier = await self.db.get(Supplier, job.supplier_id)
        job.status, job.responded_at = "accepted", _now()
        customer_id = None
        if job.deal_id:
            deal = await self.db.get(Deal, job.deal_id)
            customer_id = deal.customer_id if deal else None
        lines = [f"Subcontractor: {supplier.name}"]
        if supplier.phone:
            lines.append(f"Phone: {supplier.phone}")
        if job.site_address:
            lines.append(f"Site: {job.site_address}")
        if job.end_date:
            lines.append(f"Until: {job.end_date:%d %b %Y}")
        if job.scope:
            lines.append("")
            lines.append(job.scope)
        activity = Activity(
            type=ActivityType.TASK, subject=f"{supplier.name}: {job.title}"[:255], note="\n".join(lines),
            due_date=job.start_date, deal_id=job.deal_id, customer_id=customer_id,
            owner_id=job.offered_by, created_by=job.offered_by, daily_reminders=False,
        )
        self.db.add(activity)
        await self.db.flush()
        job.activity_id = activity.id
        self.db.add(SubcontractUpdate(job_id=job.id, event="accepted"))
        await self.db.flush()
        return job

    async def decline(self, job: SubcontractJob, reason: str | None) -> SubcontractJob:
        if job.status == "declined":
            return job
        if job.status != "offered":
            raise ConflictError(_closed_message(job.status), "SUBCONTRACT_JOB_CLOSED")
        job.status, job.responded_at, job.decline_reason = "declined", _now(), _clean(reason)
        self.db.add(SubcontractUpdate(job_id=job.id, event="declined", note=_clean(reason)))
        await self.db.flush()
        return job

    async def complete(self, job: SubcontractJob, note: str | None) -> SubcontractJob:
        if job.status == "completed":
            return job
        if job.status != "accepted":
            raise ConflictError(_closed_message(job.status), "SUBCONTRACT_JOB_CLOSED")
        left = await self.db.scalar(
            select(func.count()).select_from(SubcontractTask).where(SubcontractTask.job_id == job.id, SubcontractTask.done_at.is_(None))
        )
        if left:
            plural = left != 1
            raise ConflictError(
                f"Tick off the {left} task{'s' if plural else ''} still open first, or ask the company to remove {'them' if plural else 'it'}",
                "SUBCONTRACT_TASKS_OPEN",
            )
        job.status, job.completed_at, job.progress = "completed", _now(), 100
        self.db.add(SubcontractUpdate(job_id=job.id, event="completed", progress=100, note=_clean(note)))
        await self.db.flush()
        return job

    # ---------- Telling the company ----------

    async def tell_company(self, job: SubcontractJob, event: str, note: str | None = None) -> None:
        """The person who offered the job, and the project's owner. Commits."""
        from app.services.notify import notify

        supplier = await self.db.get(Supplier, job.supplier_id)
        people = {job.offered_by}
        if job.deal_id:
            deal = await self.db.get(Deal, job.deal_id)
            if deal and deal.owner_id:
                people.add(deal.owner_id)
        titles = {
            "accepted": f"{supplier.name} accepted {job.title}",
            "declined": f"{supplier.name} declined {job.title}",
            "progress": f"{supplier.name} updated {job.title}" + (f" ({job.progress}%)" if job.progress else ""),
            "completed": f"{supplier.name} finished {job.title}: please confirm",
        }
        params = {"event": event, "sub": supplier.name, "job": job.title, "progress": job.progress, "note": note}
        stamp = _now().strftime("%Y%m%d%H%M%S%f")
        for person_id in [p for p in people if p]:
            user = await self.db.get(User, person_id)
            if user is None:
                continue
            await notify(
                self.db, user, kind="subcontract", title=titles[event], body=note, link=job_link(job.id),
                params=params, key=f"subcontract:{job.id}:{event}:{stamp}", email=event != "progress",
            )


def _closed_message(status: str) -> str:
    return {
        "withdrawn": "This job has been withdrawn. Contact the company if you have questions.",
        "declined": "You declined this job.",
        "accepted": "You've already accepted this job.",
        "completed": "You've marked this job as done.",
        "confirmed": "This job is finished and confirmed.",
    }.get(status, "This job can't be changed now.")


# ---------- The private link ----------
