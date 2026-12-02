"""Subcontractors (Scale plan): a company's network of people who do the work
on site, the jobs it offers them, and the progress they report.

A subcontractor is a Supplier with is_subcontractor set, so purchase orders
and costs already link to them. A job is offered to one subcontractor; the
subcontractor answers and reports progress from a private link
(Supplier.portal_token) without a YGT account. A job can belong to a deal,
which is the project."""
import uuid
from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Integer, LargeBinary, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, deferred, mapped_column

from app.core.database import Base
from app.core.tenancy import TenantMixin
from app.models.base import TimestampMixin, UUIDPKMixin

DOCUMENT_KINDS = ("tax_clearance", "coida", "cidb", "public_liability", "other")
# offered -> accepted | declined | withdrawn; accepted -> completed (the
# subcontractor says it's done) | withdrawn; completed -> confirmed (the
# company agrees) or back to accepted (not done yet).
JOB_STATUSES = ("offered", "accepted", "declined", "withdrawn", "completed", "confirmed")


class SubcontractorDocument(TenantMixin, UUIDPKMixin, TimestampMixin, Base):
    """A compliance document: tax clearance, COIDA letter of good standing,
    CIDB grading, public liability insurance, or another. Only the company
    sees these, never the subcontractor's link."""

    __tablename__ = "subcontractor_documents"
    __table_args__ = (CheckConstraint(f"kind IN {DOCUMENT_KINDS}", name="ck_subcontractor_documents_kind"),)

    supplier_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("suppliers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    # The name of an "other" document, or a CIDB grade such as "5CE".
    label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    expires_on: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    content_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    data: Mapped[bytes | None] = deferred(mapped_column(LargeBinary, nullable=True))
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class SubcontractJob(TenantMixin, UUIDPKMixin, TimestampMixin, Base):
    """Work offered to one subcontractor, at the amount agreed with them."""

    __tablename__ = "subcontract_jobs"
    __table_args__ = (
        CheckConstraint(f"status IN {JOB_STATUSES}", name="ck_subcontract_jobs_status"),
        CheckConstraint("progress BETWEEN 0 AND 100", name="ck_subcontract_jobs_progress"),
    )

    supplier_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("suppliers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    deal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("deals.id", ondelete="SET NULL"), nullable=True, index=True)
    # On the calendar once accepted.
    activity_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("activities.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    scope: Mapped[str | None] = mapped_column(Text, nullable=True)
    site_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # What the company pays this subcontractor (not the client's price).
    amount: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="offered", server_default="offered", index=True)
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    decline_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    offered_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class SubcontractTask(TenantMixin, UUIDPKMixin, TimestampMixin, Base):
    """One thing to do on a job, added by the company. The subcontractor
    ticks it off from their link; the person who added it is told. When a
    job has tasks, its progress is the share of tasks done."""

    __tablename__ = "subcontract_tasks"

    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("subcontract_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    done_note: Mapped[str | None] = mapped_column(Text, nullable=True)


class SubcontractUpdate(TenantMixin, UUIDPKMixin, TimestampMixin, Base):
    """Progress on a job: a percentage, a note, photos. From the
    subcontractor's link (author_id empty) or from the company's team."""

    __tablename__ = "subcontract_updates"

    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("subcontract_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    author_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    # accepted | declined | progress | completed | confirmed | reopened | withdrawn
    # ... | task_done | task_reopened (with task_id)
    event: Mapped[str] = mapped_column(String(20), nullable=False, default="progress")
    task_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("subcontract_tasks.id", ondelete="SET NULL"), nullable=True
    )
    progress: Mapped[int | None] = mapped_column(Integer, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


class SubcontractPhoto(TenantMixin, UUIDPKMixin, TimestampMixin, Base):
    """A photo on a progress update. Phones shrink photos before sending
    them, so each is a few hundred KB."""

    __tablename__ = "subcontract_photos"

    update_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("subcontract_updates.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("subcontract_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    content_type: Mapped[str] = mapped_column(String(40), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    data: Mapped[bytes] = deferred(mapped_column(LargeBinary, nullable=False))


# ---------- Signing in (not per company: one sign-in, every company's jobs) ----------


class SubcontractorSignInCode(UUIDPKMixin, Base):
    """A 6-digit code emailed to a subcontractor. Stored hashed; good for
    10 minutes and 5 tries, once."""

    __tablename__ = "subcontractor_sign_in_codes"

    email: Mapped[str] = mapped_column(String(255), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class SubcontractorSession(UUIDPKMixin, Base):
    """A phone or computer a subcontractor signed in on, for 90 days. The
    token is stored hashed; signing out revokes it."""

    __tablename__ = "subcontractor_sessions"

    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    device: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
