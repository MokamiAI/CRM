import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

DocumentKind = Literal["tax_clearance", "coida", "cidb", "public_liability", "other"]


def _blank_to_none(value):
    return value.strip() or None if isinstance(value, str) else value


class SubcontractorCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    contact_name: str | None = Field(default=None, max_length=255)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=50)
    tax_number: str | None = Field(default=None, max_length=100)
    address: str | None = None
    notes: str | None = None
    trade: str | None = Field(default=None, max_length=80)
    areas: str | None = Field(default=None, max_length=255)
    rates: str | None = Field(default=None, max_length=2000)

    @field_validator("email", mode="before")
    @classmethod
    def _empty_email(cls, value):
        return _blank_to_none(value)


class SubcontractorUpdate(SubcontractorCreate):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    is_active: bool | None = None


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: DocumentKind
    label: str | None
    reference: str | None
    expires_on: date | None
    filename: str | None
    size: int | None
    created_at: datetime


class SubcontractorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    contact_name: str | None
    email: str | None
    phone: str | None
    tax_number: str | None
    address: str | None
    notes: str | None
    trade: str | None
    areas: str | None
    rates: str | None
    is_active: bool
    created_at: datetime
    # Filled in by the service.
    link_url: str | None = None
    # False: the company stopped them seeing its jobs.
    portal_enabled: bool = True
    # Documents expired, and expiring within EXPIRY_WARNING_DAYS.
    expired: int = 0
    expiring: int = 0
    next_expiry: date | None = None
    open_jobs: int = 0


class SubcontractorDetail(SubcontractorOut):
    documents: list[DocumentOut] = []


class TaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    due_date: date | None = None


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    due_date: date | None = None


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    due_date: date | None
    position: int
    created_by: uuid.UUID | None
    created_at: datetime
    done_at: datetime | None
    done_note: str | None
    overdue: bool = False


class JobCreate(BaseModel):
    supplier_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)
    deal_id: uuid.UUID | None = None
    title: str = Field(min_length=1, max_length=255)
    scope: str | None = Field(default=None, max_length=5000)
    site_address: str | None = Field(default=None, max_length=1000)
    start_date: date
    end_date: date | None = None
    amount: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    # The job's task list (each subcontractor gets their own copy).
    tasks: list[TaskIn] = Field(default=[], max_length=50)
    # Email each subcontractor who has an address. WhatsApp is sent from
    # the person's own phone (a button in the app).
    send_email: bool = True

    @model_validator(mode="after")
    def _dates(self):
        if self.end_date and self.end_date < self.start_date:
            raise ValueError("The end date can't be before the start date")
        return self


class JobUpdate(BaseModel):
    """Only while the job is still on offer: what was offered can change."""

    title: str | None = Field(default=None, min_length=1, max_length=255)
    scope: str | None = Field(default=None, max_length=5000)
    site_address: str | None = Field(default=None, max_length=1000)
    start_date: date | None = None
    end_date: date | None = None
    amount: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    deal_id: uuid.UUID | None = None


class ProgressIn(BaseModel):
    progress: int | None = Field(default=None, ge=0, le=100)
    note: str | None = Field(default=None, max_length=2000)


class ReasonIn(BaseModel):
    reason: str | None = Field(default=None, max_length=2000)


class UpdateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    event: str
    task_id: uuid.UUID | None = None
    task_title: str | None = None
    progress: int | None
    note: str | None
    author_id: uuid.UUID | None
    created_at: datetime
    photo_ids: list[uuid.UUID] = []


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    supplier_id: uuid.UUID
    supplier_name: str = ""
    supplier_phone: str | None = None
    deal_id: uuid.UUID | None
    deal_title: str | None = None
    activity_id: uuid.UUID | None
    title: str
    scope: str | None
    site_address: str | None
    start_date: date
    end_date: date | None
    amount: Decimal | None
    status: str
    progress: int
    decline_reason: str | None
    responded_at: datetime | None
    completed_at: datetime | None
    confirmed_at: datetime | None
    offered_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    link_url: str | None = None
    emailed: bool = False
    tasks_total: int = 0
    tasks_done: int = 0
    tasks_overdue: int = 0


class JobDetail(JobOut):
    updates: list[UpdateOut] = []
    tasks: list[TaskOut] = []


# ---------- What the subcontractor sees on their link ----------


class PortalTask(BaseModel):
    id: uuid.UUID
    title: str
    due_date: date | None
    done_at: datetime | None
    done_note: str | None
    overdue: bool = False


class PortalUpdate(BaseModel):
    event: str
    task_title: str | None = None
    progress: int | None
    note: str | None
    by_you: bool
    created_at: datetime
    photo_ids: list[uuid.UUID] = []


class PortalJob(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID
    title: str
    scope: str | None
    site_address: str | None
    start_date: date
    end_date: date | None
    amount: Decimal | None
    status: str
    progress: int
    created_at: datetime
    tasks: list[PortalTask] = []
    updates: list[PortalUpdate] = []


class PortalCompany(BaseModel):
    id: uuid.UUID
    name: str
    phone: str | None
    email: str | None
    currency: str
    # Their name on this company's books.
    you_are: str


class PortalOut(BaseModel):
    """Everything a signed-in subcontractor sees: their jobs from every
    company they work for."""

    email: str
    name: str
    companies: list[PortalCompany]
    jobs: list[PortalJob]


class PortalLinkOut(BaseModel):
    name: str
    company_name: str
    # th•••@example.com, or None when the company has no email for them.
    email_hint: str | None
