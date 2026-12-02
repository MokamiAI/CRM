"""Debit notes: add to an invoice after it has gone out, even after it has
been paid. The invoice keeps its total (it's the customer's tax invoice);
what's owed, its status, its due date when it was already overdue, the
quote's final amount, the statement and the exports all follow the debit
note. One issued by mistake is voided and its amount comes off again.

Also: who may correct a sent invoice (staff an admin trusts, with the
admins told), and a void invoice copied into a new draft."""
import uuid
from datetime import date
from decimal import Decimal

import pytest

from .conftest import mark_verified, new_company

FOOD = {"description": "Wedding buffet, 120 guests", "quantity": "120", "unit_price": "185.00", "tax_rate": "15"}
CALLOUT = {"description": "Extra call-out, Saturday", "quantity": "2", "unit_price": "850.00", "tax_rate": "15"}
PERMIT = {"description": "Municipal permit (no VAT)", "quantity": "1", "unit_price": "300.00", "tax_rate": "0"}


async def sent_invoice(api, name, due="2099-12-01", issue="2026-11-01"):
    owner = await new_company(api, name)
    h = owner["headers"]
    customer = (await api.post("/customers", json={"name": "Ops Office Client", "email": "accounts@client.example.com"}, headers=h)).json()
    invoice = (await api.post("/invoices", json={"customer_id": customer["id"], "issue_date": issue, "due_date": due, "items": [FOOD]}, headers=h)).json()
    await api.post(f"/invoices/{invoice['id']}/send", params={"notify": "false"}, headers=h)
    return h, customer, invoice


async def pay(api, h, invoice_id, amount):
    res = await api.post(f"/invoices/{invoice_id}/payments", json={"amount": str(amount), "method": "eft"}, params={"notify": "false"}, headers=h)
    assert res.status_code == 201, res.text


async def member(api, h, role):
    email = f"{uuid.uuid4().hex[:10]}@example.com"
    person = (await api.post("/users", json={"email": email, "password": "Correct-Horse-9", "full_name": f"Sam {role.title()}", "role": role}, headers=h)).json()
    await mark_verified(email)
    token = (await api.post("/auth/login", json={"email": email, "password": "Correct-Horse-9"})).json()["access_token"]
    return person, {"Authorization": f"Bearer {token}"}


def debit(*items, reason="Extra work on site", **extra):
    return {"items": list(items), "reason": reason, **extra}


@pytest.mark.asyncio
async def test_a_debit_note_after_full_payment_opens_the_invoice_again(api):
    h, customer, invoice = await sent_invoice(api, "Debit After Payment")
    total = Decimal(invoice["total"])
    await pay(api, h, invoice["id"], total)
    assert (await api.get(f"/invoices/{invoice['id']}", headers=h)).json()["status"] == "paid"

    res = await api.post(f"/invoices/{invoice['id']}/debit-notes", json=debit(CALLOUT, PERMIT, reason="Two extra call-outs and the permit"), headers=h)
    assert res.status_code == 201, res.text
    note = res.json()
    # 2 x 850 + 15% = 1 955.00, plus 300.00 with no VAT.
    assert note["debit_note_number"] == "DN-0001" and note["invoice_number"] == invoice["invoice_number"]
    assert Decimal(note["subtotal"]) == Decimal("2000.00") and Decimal(note["tax_total"]) == Decimal("255.00")
    assert Decimal(note["total"]) == Decimal("2255.00") and len(note["items"]) == 2

    after = (await api.get(f"/invoices/{invoice['id']}", headers=h)).json()
    assert Decimal(after["total"]) == total  # the tax invoice itself is unchanged
    assert Decimal(after["amount_debited"]) == Decimal("2255.00")
    assert Decimal(after["amount_due"]) == Decimal("2255.00")
    assert after["status"] == "partially_paid"
    assert after["due_date"] == "2099-12-01"  # not overdue: its due date stays

    # The extra is paid like any balance; a cent more is refused.
    over = await api.post(f"/invoices/{invoice['id']}/payments", json={"amount": "2255.01", "method": "eft"}, headers=h)
    assert over.status_code == 409
    await pay(api, h, invoice["id"], "2255.00")
    assert (await api.get(f"/invoices/{invoice['id']}", headers=h)).json()["status"] == "paid"

    listed = (await api.get(f"/invoices/{invoice['id']}/debit-notes", headers=h)).json()
    assert [n["debit_note_number"] for n in listed] == ["DN-0001"]
    doc = await api.get(f"/debit-notes/{note['id']}/document", headers=h)
    assert doc.status_code == 200 and "Debit note" in doc.text and invoice["invoice_number"] in doc.text and "permit" in doc.text
    assert "Debit notes" in (await api.get(f"/invoices/{invoice['id']}/document", headers=h)).text
    timeline = (await api.get(f"/customers/{customer['id']}/timeline", headers=h)).json()
    assert any(item["kind"] == "debit_note" for item in timeline)


@pytest.mark.asyncio
async def test_on_an_overdue_invoice_the_new_charge_gets_time_to_be_paid(api):
    h, customer, invoice = await sent_invoice(api, "Debit Overdue", issue="2026-01-01", due="2026-01-31")
    past = await api.post(f"/invoices/{invoice['id']}/debit-notes", json=debit(CALLOUT, due_date="2026-02-01"), headers=h)
    assert past.status_code == 409 and past.json()["error_code"] == "DUE_DATE_PAST"

    res = await api.post(f"/invoices/{invoice['id']}/debit-notes", json=debit(CALLOUT), headers=h)
    assert res.status_code == 201, res.text
    after = (await api.get(f"/invoices/{invoice['id']}", headers=h)).json()
    # Moved to today + the company's payment terms (30 days), so not overdue.
    assert after["due_date"] > date.today().isoformat() and after["status"] == "sent"

    chosen = (await api.post(f"/invoices/{invoice['id']}/debit-notes", json=debit(PERMIT, due_date="2099-06-30"), headers=h)).json()
    assert chosen["debit_note_number"] == "DN-0002"
    # Not overdue any more: the due date it now has stays.
    assert (await api.get(f"/invoices/{invoice['id']}", headers=h)).json()["due_date"] == after["due_date"]


@pytest.mark.asyncio
async def test_voiding_and_the_rules_around_it(api):
    h, customer, invoice = await sent_invoice(api, "Debit Void")
    total = Decimal(invoice["total"])
    await pay(api, h, invoice["id"], total)
    staff, sh = await member(api, h, "staff")
    viewer, vh = await member(api, h, "viewer")

    # Staff can add a charge (like making an invoice); a viewer can't.
    assert (await api.post(f"/invoices/{invoice['id']}/debit-notes", json=debit(PERMIT), headers=vh)).status_code == 403
    res = await api.post(f"/invoices/{invoice['id']}/debit-notes", json=debit(CALLOUT, reason="Typed in error"), headers=sh)
    assert res.status_code == 201, res.text
    note = res.json()

    # With a debit note on it, an unpaid invoice can't be voided or "corrected".
    unpaid = (await api.post("/invoices", json={"customer_id": customer["id"], "issue_date": "2026-11-01", "due_date": "2099-12-01", "items": [FOOD]}, headers=h)).json()
    await api.post(f"/invoices/{unpaid['id']}/send", params={"notify": "false"}, headers=h)
    await api.post(f"/invoices/{unpaid['id']}/debit-notes", json=debit(PERMIT), headers=h)
    void = await api.post(f"/invoices/{unpaid['id']}/void", headers=h)
    assert void.status_code == 409 and void.json()["error_code"] == "INVOICE_HAS_DEBIT_NOTES"
    fix = await api.post(f"/invoices/{unpaid['id']}/correct", headers=h)
    assert fix.status_code == 409 and fix.json()["error_code"] == "INVOICE_NOT_CORRECTABLE"

    # Voiding one lowers what's owed: not for ordinary staff.
    assert (await api.post(f"/debit-notes/{note['id']}/void", headers=sh)).status_code == 403
    voided = await api.post(f"/debit-notes/{note['id']}/void", headers=h)
    assert voided.status_code == 200 and voided.json()["status"] == "void"
    after = (await api.get(f"/invoices/{invoice['id']}", headers=h)).json()
    assert after["status"] == "paid" and Decimal(after["amount_debited"]) == 0 and Decimal(after["amount_due"]) == 0
    assert (await api.post(f"/debit-notes/{note['id']}/void", headers=h)).status_code == 409

    # Bad input: no lines, a zero price, no reason, a draft invoice.
    assert (await api.post(f"/invoices/{invoice['id']}/debit-notes", json=debit(), headers=h)).status_code == 422
    assert (await api.post(f"/invoices/{invoice['id']}/debit-notes", json=debit({**PERMIT, "unit_price": "0"}), headers=h)).status_code == 422
    assert (await api.post(f"/invoices/{invoice['id']}/debit-notes", json=debit(PERMIT, reason=" "), headers=h)).status_code == 422
    draft = (await api.post("/invoices", json={"customer_id": customer["id"], "issue_date": "2026-11-01", "items": [FOOD]}, headers=h)).json()
    res = await api.post(f"/invoices/{draft['id']}/debit-notes", json=debit(PERMIT), headers=h)
    assert res.status_code == 409 and res.json()["error_code"] == "INVOICE_NOT_DEBITABLE"

    # Another company can't see or add to it.
    other = await new_company(api, "Debit Outsider")
    assert (await api.get(f"/invoices/{invoice['id']}/debit-notes", headers=other["headers"])).json() == []
    assert (await api.post(f"/invoices/{invoice['id']}/debit-notes", json=debit(PERMIT), headers=other["headers"])).status_code == 404


@pytest.mark.asyncio
async def test_email_goes_only_when_asked_with_a_pay_link_and_the_lines(api):
    h, customer, invoice = await sent_invoice(api, "Debit Email")
    api.queued.clear()
    await api.post(f"/invoices/{invoice['id']}/debit-notes", json=debit(PERMIT, reason="Quiet"), headers=h)
    assert not [q for q in api.queued if "debit_note" in q[0]]
    note = (await api.post(f"/invoices/{invoice['id']}/debit-notes", params={"notify": "true"}, json=debit(CALLOUT, reason="Loud"), headers=h)).json()
    assert [q for q in api.queued if "debit_note" in q[0]] == [("app.tasks.email_tasks.send_debit_note_email_task", (note["id"],))]

    from app.core.database import AsyncSessionLocal
    from app.core.tenancy import set_system
    from app.services.notification_service import NotificationService

    async with AsyncSessionLocal() as db:
        set_system(db)
        email = await NotificationService(db).compose_debit_note_sent(uuid.UUID(note["id"]))
    assert email.to == "accounts@client.example.com" and note["debit_note_number"] in email.subject
    assert "Loud" in email.text and "Extra call-out" in email.text


@pytest.mark.asyncio
async def test_quote_statement_and_export_include_the_debit_note(api):
    owner = await new_company(api, "Debit Quote")
    h = owner["headers"]
    customer = (await api.post("/customers", json={"name": "Mokoena Wedding"}, headers=h)).json()
    quote = (await api.post("/quotes", json={"customer_id": customer["id"], "issue_date": "2026-11-01", "items": [FOOD]}, headers=h)).json()
    await api.post(f"/quotes/{quote['id']}/send", params={"notify": "false"}, headers=h)
    await api.post(f"/quotes/{quote['id']}/accept", headers=h)
    deposit = (await api.post(f"/invoices/from-quote/{quote['id']}/part", json={"kind": "percent", "value": "50", "replace_draft": True}, headers=h)).json()
    await api.post(f"/invoices/{deposit['id']}/send", params={"notify": "false"}, headers=h)
    await api.post(f"/invoices/{deposit['id']}/debit-notes", json=debit(CALLOUT, reason="Ten more guests"), headers=h)
    await pay(api, h, deposit["id"], "5000.00")

    billing = (await api.get(f"/invoices/from-quote/{quote['id']}/billing", headers=h)).json()
    assert Decimal(billing["total"]) == Decimal(quote["total"])  # what was agreed stays
    assert Decimal(billing["debited"]) == Decimal("1955.00")
    assert Decimal(billing["final_total"]) == Decimal(quote["total"]) + Decimal("1955.00")

    statement = (await api.get(f"/customers/{customer['id']}/statement", params={"start": "2026-01-01", "end": "2099-01-01"}, headers=h)).json()
    assert [line["kind"] for line in statement["lines"]] == ["invoice", "debit_note", "payment"]
    assert Decimal(str(statement["closing_balance"])) == Decimal(deposit["total"]) + Decimal("1955.00") - Decimal("5000.00")
    assert Decimal(str(statement["invoiced"])) == Decimal(deposit["total"]) + Decimal("1955.00")

    csv = await api.get("/exports/debit_notes", headers=h)
    assert csv.status_code == 200 and "DN-0001" in csv.text and "Ten more guests" in csv.text
    invoices_csv = (await api.get("/exports/invoices", headers=h)).text
    assert "debited" in invoices_csv.splitlines()[0]


@pytest.mark.asyncio
async def test_trusted_staff_can_correct_a_sent_invoice_and_admins_are_told(api):
    h, customer, invoice = await sent_invoice(api, "The Ops Office")
    staff, sh = await member(api, h, "staff")
    manager, mh = await member(api, h, "manager")

    # Ordinary staff can't; nor can they trust themselves.
    assert (await api.post(f"/invoices/{invoice['id']}/correct", headers=sh)).status_code == 403
    assert (await api.put(f"/users/{staff['id']}/invoice-corrections", json={"allowed": True}, headers=sh)).status_code == 403
    # Only staff are given it: managers and admins already can.
    refused = await api.put(f"/users/{manager['id']}/invoice-corrections", json={"allowed": True}, headers=h)
    assert refused.status_code == 409 and refused.json()["error_code"] == "STAFF_ONLY"

    trusted = await api.put(f"/users/{staff['id']}/invoice-corrections", json={"allowed": True}, headers=h)
    assert trusted.status_code == 200 and trusted.json()["can_correct_invoices"] is True
    me = (await api.get("/auth/me", headers=sh)).json()
    assert me["can_correct_invoices"] is True

    res = await api.post(f"/invoices/{invoice['id']}/correct", headers=sh)
    assert res.status_code == 201, res.text
    copy = res.json()
    assert copy["status"] == "draft" and copy["invoice_number"] != invoice["invoice_number"]
    assert (await api.get(f"/invoices/{invoice['id']}", headers=h)).json()["status"] == "void"

    notes = (await api.get("/notifications", headers=h)).json()["items"]
    told = [n for n in notes if n["kind"] == "invoice_corrected"]
    assert len(told) == 1 and told[0]["params"]["old"] == invoice["invoice_number"] and told[0]["params"]["new"] == copy["invoice_number"]

    # Taken away again: refused.
    await api.put(f"/users/{staff['id']}/invoice-corrections", json={"allowed": False}, headers=h)
    await api.post(f"/invoices/{copy['id']}/send", params={"notify": "false"}, headers=h)
    assert (await api.post(f"/invoices/{copy['id']}/correct", headers=sh)).status_code == 403
    # A manager correcting doesn't send the admins a note.
    assert (await api.post(f"/invoices/{copy['id']}/correct", headers=mh)).status_code == 201
    notes = (await api.get("/notifications", headers=h)).json()["items"]
    assert len([n for n in notes if n["kind"] == "invoice_corrected"]) == 1


@pytest.mark.asyncio
async def test_a_void_invoice_is_copied_into_a_new_draft(api):
    h, customer, invoice = await sent_invoice(api, "Copy Void")
    not_void = await api.post(f"/invoices/{invoice['id']}/copy", headers=h)
    assert not_void.status_code == 409 and not_void.json()["error_code"] == "INVOICE_NOT_VOID"
    assert (await api.post(f"/invoices/{invoice['id']}/void", headers=h)).status_code == 200

    staff, sh = await member(api, h, "staff")
    res = await api.post(f"/invoices/{invoice['id']}/copy", headers=sh)
    assert res.status_code == 201, res.text
    copy = res.json()
    assert copy["status"] == "draft" and copy["customer_id"] == customer["id"]
    assert copy["invoice_number"] != invoice["invoice_number"] and Decimal(copy["total"]) == Decimal(invoice["total"])
    assert [i["description"] for i in copy["items"]] == [FOOD["description"]]
    assert (await api.get(f"/invoices/{invoice['id']}", headers=h)).json()["status"] == "void"
