"""Debit notes: add to an invoice that has gone out, even after it has been
paid. Anyone who can make invoices can add one; voiding one (which lowers
what's owed) is for those who may correct invoices."""
import uuid

from fastapi import APIRouter, Depends, Query
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db, require_invoice_correction, require_role
from app.api.email_dispatch import commit_and_enqueue
from app.core.database import CommitBeforeResponseRoute
from app.core.exceptions import ConflictError
from app.models.debit_note import ISSUED
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.debit_note import DebitNoteCreate, DebitNoteOut
from app.services.debit_note_service import DebitNoteService
from app.services.document_service import DocumentService
from app.tasks.email_tasks import send_debit_note_email_task

router = APIRouter(route_class=CommitBeforeResponseRoute, tags=["debit notes"])

_can_write = require_role(UserRole.ADMIN, UserRole.MANAGER, UserRole.STAFF)


@router.get("/invoices/{invoice_id}/debit-notes", response_model=list[DebitNoteOut])
async def list_invoice_debit_notes(invoice_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    service = DebitNoteService(db)
    return await service.with_numbers(await service.list_for_invoice(invoice_id))


@router.post("/invoices/{invoice_id}/debit-notes", response_model=DebitNoteOut, status_code=201)
async def create_debit_note(
    invoice_id: uuid.UUID,
    data: DebitNoteCreate,
    notify: bool = Query(False, description="Email the debit note to the customer"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(_can_write),
):
    note = await DebitNoteService(db).create(invoice_id, data, created_by_id=user.id)
    if notify:
        await commit_and_enqueue(db, send_debit_note_email_task, str(note.id))
    return note


@router.get("/debit-notes", response_model=list[DebitNoteOut])
async def list_debit_notes(
    customer_id: uuid.UUID | None = None, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)
):
    service = DebitNoteService(db)
    return await service.with_numbers(await service.list_all(customer_id=customer_id))


@router.get("/debit-notes/{debit_note_id}", response_model=DebitNoteOut)
async def get_debit_note(debit_note_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    service = DebitNoteService(db)
    return (await service.with_numbers([await service.get(debit_note_id)]))[0]


@router.post("/debit-notes/{debit_note_id}/void", response_model=DebitNoteOut)
async def void_debit_note(
    debit_note_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: User = Depends(require_invoice_correction())
):
    return await DebitNoteService(db).void(debit_note_id, voided_by_id=user.id)


@router.post("/debit-notes/{debit_note_id}/send", response_model=DebitNoteOut)
async def send_debit_note(debit_note_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: User = Depends(_can_write)):
    service = DebitNoteService(db)
    note = await service.get(debit_note_id)
    if note.status != ISSUED:
        raise ConflictError("A void debit note isn't sent", "DEBIT_NOTE_VOID")
    await commit_and_enqueue(db, send_debit_note_email_task, str(note.id))
    return (await service.with_numbers([note]))[0]


@router.get("/debit-notes/{debit_note_id}/document", response_class=HTMLResponse)
async def debit_note_document(debit_note_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    """The debit note as a printable A4 page, styled by Settings > Documents."""
    return HTMLResponse(await DocumentService(db).debit_note_html(debit_note_id))
