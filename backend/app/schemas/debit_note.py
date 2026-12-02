import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class DebitNoteItemIn(BaseModel):
    product_id: uuid.UUID | None = None
    description: str = Field(min_length=1, max_length=500)
    details: str | None = Field(default=None, max_length=5000)
    quantity: Decimal = Field(default=Decimal("1"), gt=0, max_digits=12, decimal_places=2)
    # Excluding VAT, like an invoice line.
    unit_price: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    tax_rate: Decimal = Field(default=Decimal("0"), ge=0, le=100)


class DebitNoteCreate(BaseModel):
    """Add to an invoice that has gone out: the extra lines (priced like the
    invoice's, VAT per line) and why."""

    items: list[DebitNoteItemIn] = Field(min_length=1, max_length=50)
    # Why, printed on the debit note: "Extra call-out on 2 Dec".
    reason: str = Field(min_length=2, max_length=500)
    issue_date: date | None = None
    # When the extra is to be paid. Only used when the invoice is already
    # past its due date: the invoice's due date then moves here, so the new
    # charge isn't overdue the moment it's added.
    due_date: date | None = None

    @model_validator(mode="after")
    def _clean(self):
        self.reason = self.reason.strip()
        if len(self.reason) < 2:
            raise ValueError("a reason is needed")
        for item in self.items:
            item.description = item.description.strip()
            if not item.description:
                raise ValueError("each line needs a description")
        return self


class DebitNoteItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    product_id: uuid.UUID | None = None
    description: str
    details: str | None = None
    quantity: Decimal
    unit_price: Decimal
    tax_rate: Decimal
    line_total: Decimal
    sort_order: int


class DebitNoteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    debit_note_number: str
    invoice_id: uuid.UUID
    invoice_number: str | None = None
    customer_id: uuid.UUID
    status: Literal["issued", "void"]
    issue_date: date
    reason: str
    subtotal: Decimal
    tax_total: Decimal
    total: Decimal
    items: list[DebitNoteItemOut]
    created_by: uuid.UUID | None = None
    created_at: datetime
    voided_at: datetime | None = None
