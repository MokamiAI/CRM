"""The subcontractors' own site: they sign in with a 6-digit code emailed to
them, and see their jobs from every YGT company they work for.

A subcontractor is known by their email address: each company keeps its own
record of them (a supplier marked as a subcontractor), and every record with
that email, active, with access on, in a company whose plan includes
subcontractors, belongs to the person who signs in with it. Codes and
sessions are stored hashed. A wrong or unknown email never says so: the
answer is the same whether or not a code went out."""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update

from app.core.config import settings
from app.core.exceptions import AppError, NotFoundError, UnauthorizedError
from app.core.plans import SUBCONTRACTORS
from app.core.tenancy import set_system, set_tenant
from app.models.purchasing import Supplier
from app.models.subcontract import SubcontractJob, SubcontractorSession, SubcontractorSignInCode

logger = logging.getLogger(__name__)

CODE_MINUTES = 10
CODE_TRIES = 5
CODES_PER_HOUR = 5
SESSION_DAYS = 90


def _now() -> datetime:
    return datetime.now(timezone.utc)


def clean_email(value: str | None) -> str:
    return (value or "").strip().lower()


def mask(email: str) -> str:
    """th•••@example.com: enough to recognise, not to read off a screen."""
    name, _, domain = email.partition("@")
    return f"{name[:2]}•••@{domain}" if domain else "•••"


def _code_hash(email: str, code: str) -> str:
    return hmac.new(settings.JWT_SECRET.encode(), f"sub-code:{email}:{code}".encode(), hashlib.sha256).hexdigest()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def _plan_allows(db, company_id: uuid.UUID) -> bool:
    from app.services.billing_service import BillingService

    set_tenant(db, company_id)
    current = await BillingService(db).current()
    return not current.locked and SUBCONTRACTORS in current.plan.features


async def records_for(db, email: str) -> list[Supplier]:
    """Every company's record of this subcontractor that may show its jobs."""
    if not email:
        return []
    set_system(db)
    found = list(
        await db.scalars(
            select(Supplier).where(
                func.lower(Supplier.email) == email,
                Supplier.is_subcontractor.is_(True),
                Supplier.is_active.is_(True),
                Supplier.portal_enabled.is_(True),
            )
        )
    )
    allowed = [s for s in found if await _plan_allows(db, s.company_id)]
    set_system(db)
    return allowed


async def link_record(db, token: str | None) -> Supplier | None:
    """The record a link from a company points at (it fills in the email)."""
    if not token or len(token) > 64:
        return None
    set_system(db)
    supplier = await db.scalar(select(Supplier).where(Supplier.portal_token == token))
    if supplier is None or not supplier.is_active or not supplier.is_subcontractor or not supplier.portal_enabled:
        return None
    return supplier


async def send_code(db, email: str) -> None:
    """Emails a code if this email belongs to a subcontractor with jobs to
    see, and hasn't asked too often. Silent either way."""
    from app.services import platform_email

    records = await records_for(db, email)
    if not records:
        return
    set_system(db)
    recent = await db.scalar(
        select(func.count()).select_from(SubcontractorSignInCode).where(
            SubcontractorSignInCode.email == email, SubcontractorSignInCode.created_at > _now() - timedelta(hours=1)
        )
    )
    if recent >= CODES_PER_HOUR:
        return
    code = f"{secrets.randbelow(10**6):06d}"
    db.add(SubcontractorSignInCode(email=email, code_hash=_code_hash(email, code), expires_at=_now() + timedelta(minutes=CODE_MINUTES)))
    await db.flush()
    name = (records[0].contact_name or records[0].name).split(" ")[0]
    message = platform_email.compose(
        to=email,
        subject=f"{code} is your YGT sign-in code",
        title="Your sign-in code",
        paragraphs=[
            f"Hi {name},",
            f"Your code to see your jobs is <strong style=\"font-size:22px;letter-spacing:4px;\">{code}</strong>",
            f"It works for {CODE_MINUTES} minutes. If you didn't ask for it, you can ignore this email.",
        ],
    )
    await platform_email.queue(db, message)
    if settings.ENVIRONMENT == "development" and not settings.SMTP_HOST:
        # Working locally with no mail server: the code goes to the API's
        # own log instead, so sign-in can be tried. Never on a server.
        logger.warning("Local only, no SMTP: sign-in code for %s is %s", email, code)


async def verify_code(db, email: str, code: str, device: str | None) -> tuple[str, datetime]:
    """A new session for the right code: (token, expires_at)."""
    wrong = AppError("That code isn't right, or it has expired. Ask for a new one.", "SUB_CODE_INVALID", 401)
    set_system(db)
    row = await db.scalar(
        select(SubcontractorSignInCode)
        .where(SubcontractorSignInCode.email == email, SubcontractorSignInCode.used_at.is_(None), SubcontractorSignInCode.expires_at > _now())
        .order_by(SubcontractorSignInCode.created_at.desc())
        .limit(1)
        .with_for_update()
    )
    if row is None or row.attempts >= CODE_TRIES:
        raise wrong
    row.attempts += 1
    if not hmac.compare_digest(row.code_hash, _code_hash(email, (code or "").strip())):
        await db.commit()  # the try counts even though the answer is no
        raise wrong
    row.used_at = _now()
    if not await records_for(db, email):
        raise wrong
    token = secrets.token_urlsafe(32)
    expires = _now() + timedelta(days=SESSION_DAYS)
    db.add(SubcontractorSession(email=email, token_hash=_token_hash(token), device=(device or "")[:255] or None, expires_at=expires))
    await db.flush()
    return token, expires


async def session_for(db, token: str | None) -> SubcontractorSession:
    """The signed-in subcontractor, from the Authorization header's token."""
    out = UnauthorizedError("Please sign in again", "SUB_SIGN_IN_NEEDED")
    if not token or len(token) > 64:
        raise out
    set_system(db)
    session = await db.scalar(select(SubcontractorSession).where(SubcontractorSession.token_hash == _token_hash(token)))
    if session is None or session.revoked_at is not None or session.expires_at <= _now():
        raise out
    if _now() - session.last_used_at > timedelta(minutes=5):
        session.last_used_at = _now()
    return session


async def sign_out(db, session: SubcontractorSession, everywhere: bool = False) -> None:
    set_system(db)
    if everywhere:
        await db.execute(
            update(SubcontractorSession)
            .where(SubcontractorSession.email == session.email, SubcontractorSession.revoked_at.is_(None))
            .values(revoked_at=_now())
        )
    else:
        session.revoked_at = _now()
    await db.flush()


async def job_for(db, session: SubcontractorSession, job_id: uuid.UUID) -> tuple[Supplier, SubcontractJob]:
    """One of their jobs, with the company it's from as the context from
    then on. Anyone else's job is simply not found."""
    records = {s.id: s for s in await records_for(db, session.email)}
    set_system(db)
    job = await db.scalar(select(SubcontractJob).where(SubcontractJob.id == job_id))
    if job is None or job.supplier_id not in records:
        raise NotFoundError("Job not found", "SUBCONTRACT_JOB_NOT_FOUND")
    set_tenant(db, job.company_id)
    return records[job.supplier_id], job


async def overview(db, session: SubcontractorSession) -> dict:
    """Their name, the companies they work for, and every job from them."""
    from app.repositories.company_settings_repository import CompanySettingsRepository
    from app.services.subcontract_service import SubcontractJobService

    records = await records_for(db, session.email)
    companies, jobs = [], []
    for supplier in records:
        set_tenant(db, supplier.company_id)
        company = await CompanySettingsRepository(db).get_current()
        service = SubcontractJobService(db)
        # Withdrawn offers they never answered aren't theirs to see any more.
        rows = list(
            await db.scalars(
                select(SubcontractJob)
                .where(SubcontractJob.supplier_id == supplier.id, ~((SubcontractJob.status == "withdrawn") & SubcontractJob.responded_at.is_(None)))
                .order_by(SubcontractJob.start_date.desc())
                .limit(100)
            )
        )
        updates = await service.updates([j.id for j in rows])
        tasks = await service.tasks([j.id for j in rows])
        today = await service.today()
        companies.append({
            "id": supplier.company_id,
            "name": company.company_name,
            "phone": company.phone,
            "email": company.sender_email,
            "currency": company.default_currency,
            "you_are": supplier.name,
        })
        for job in rows:
            jobs.append({
                **{c: getattr(job, c) for c in ("id", "title", "scope", "site_address", "start_date", "end_date", "amount", "status", "progress", "created_at")},
                "company_id": supplier.company_id,
                "tasks": [
                    {k: v for k, v in service.task_dict(t, today).items() if k in ("id", "title", "due_date", "done_at", "done_note", "overdue")}
                    for t in tasks.get(job.id, [])
                ],
                # Their own updates, and the company's answers.
                "updates": [
                    {**{k: u[k] for k in ("event", "progress", "note", "created_at", "photo_ids", "task_title")}, "by_you": u["author_id"] is None}
                    for u in updates.get(job.id, [])
                    if u["author_id"] is None or u["event"] in ("confirmed", "reopened", "withdrawn", "task_reopened", "progress")
                ],
            })
    set_system(db)
    first = records[0] if records else None
    return {
        "email": session.email,
        "name": (first.contact_name or first.name) if first else "",
        "companies": companies,
        "jobs": jobs,
    }
