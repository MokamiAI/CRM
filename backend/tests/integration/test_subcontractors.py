"""Subcontractors (Scale plan): the company keeps its list and documents,
offers jobs, and each subcontractor signs in with a code emailed to them,
then answers and reports progress. They see only their own jobs, from every
company they work for."""
import io
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.core.tenancy import set_system
from app.models.crm import Activity
from app.models.notification import Notification

from .conftest import new_company

TODAY = date.today()
# The smallest valid JPEG header is enough: photos are checked by their first bytes.
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 200
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 200


def _token(url: str) -> str:
    return url.rsplit("/sub/", 1)[1]


async def _scale(api, name="Blackwood"):
    company = await new_company(api, f"{name} {uuid.uuid4().hex[:4]}", plan="scale")
    return company, company["headers"]


async def _sub(api, h, **extra):
    # Each test's subcontractor has their own email: a sign-in shows every
    # company's jobs for that email.
    body = {"name": "Thabo Plumbing", "contact_name": "Thabo", "email": f"thabo.{uuid.uuid4().hex[:8]}@example.com", "phone": "082 555 0101",
            "trade": "Plumbing", "areas": "Polokwane, Mokopane", "rates": "R450 a day", **extra}
    res = await api.post("/subcontractors", json=body, headers=h)
    assert res.status_code == 201, res.text
    return res.json()


def _code(api) -> str:
    """The last sign-in code emailed (tests record emails instead of sending)."""
    for name, args in reversed(api.queued):
        if name.endswith("send_platform_email_task") and "sign-in code" in args[0]["subject"]:
            return args[0]["subject"][:6]
    raise AssertionError("no sign-in code was emailed")


async def _sign_in(api, link_url=None, email=None) -> dict:
    """Signs in the way they would: from the company's link, or by typing their email."""
    who = {"link": _token(link_url)} if link_url else {"email": email}
    res = await api.post("/public/sub/sign-in/start", json=who)
    assert res.status_code == 202, res.text
    res = await api.post("/public/sub/sign-in/verify", json={**who, "code": _code(api)})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['token']}"}


async def _offer(api, h, supplier_ids, **extra):
    body = {"supplier_ids": supplier_ids, "title": "Bathroom first fix", "scope": "Supply lines for 2 bathrooms",
            "site_address": "4 Hospital St, Polokwane", "start_date": (TODAY + timedelta(days=3)).isoformat(),
            "amount": "8500.00", **extra}
    res = await api.post("/subcontract-jobs", json=body, headers=h)
    assert res.status_code == 201, res.text
    return res.json()


@pytest.mark.asyncio
async def test_only_scale_has_subcontractors(api):
    grow = await new_company(api, f"Grow {uuid.uuid4().hex[:4]}", plan="grow")
    res = await api.get("/subcontractors", headers=grow["headers"])
    assert res.status_code == 402 and res.json()["error_code"] == "PLAN_FEATURE_SUBCONTRACTORS"
    billing = (await api.get("/billing", headers=grow["headers"])).json()
    assert "subcontractors" not in billing["features"]

    _, h = await _scale(api)
    assert (await api.get("/subcontractors", headers=h)).status_code == 200
    assert "subcontractors" in (await api.get("/billing", headers=h)).json()["features"]


@pytest.mark.asyncio
async def test_list_documents_and_expiry_warnings(api):
    _, h = await _scale(api)
    sub = await _sub(api, h)
    assert sub["trade"] == "Plumbing" and sub["link_url"] is None
    await _sub(api, h, name="Lerato Electrical", trade="Electrical", email=None)

    # An expired COIDA letter, tax clearance expiring in 10 days, a CIDB grade with no expiry.
    for kind, expires in (("coida", TODAY - timedelta(days=1)), ("tax_clearance", TODAY + timedelta(days=10))):
        res = await api.post(f"/subcontractors/{sub['id']}/documents", data={"kind": kind, "expires_on": expires.isoformat()}, headers=h)
        assert res.status_code == 201, res.text
    res = await api.post(
        f"/subcontractors/{sub['id']}/documents", data={"kind": "cidb", "label": "3CE"},
        files={"file": ("cidb.pdf", io.BytesIO(b"%PDF-1.4 test"), "application/pdf")}, headers=h,
    )
    assert res.status_code == 201 and res.json()["filename"] == "cidb.pdf"
    file = await api.get(f"/subcontractor-documents/{res.json()['id']}/file", headers=h)
    assert file.status_code == 200 and file.content.startswith(b"%PDF") and "attachment" in file.headers["content-disposition"]
    # A program renamed to .pdf is refused.
    bad = await api.post(f"/subcontractors/{sub['id']}/documents", data={"kind": "other", "label": "x"},
                         files={"file": ("x.pdf", io.BytesIO(b"MZ\x90\x00"), "application/pdf")}, headers=h)
    assert bad.status_code == 422
    # "Other" needs to say what it is.
    assert (await api.post(f"/subcontractors/{sub['id']}/documents", data={"kind": "other"}, headers=h)).status_code == 422

    listed = {s["name"]: s for s in (await api.get("/subcontractors", headers=h)).json()}
    assert listed["Thabo Plumbing"]["expired"] == 1 and listed["Thabo Plumbing"]["expiring"] == 1
    assert listed["Thabo Plumbing"]["next_expiry"] == (TODAY + timedelta(days=10)).isoformat()
    assert (await api.get("/subcontractors/trades", headers=h)).json() == ["Electrical", "Plumbing"]
    only = (await api.get("/subcontractors", params={"trade": "electrical"}, headers=h)).json()
    assert [s["name"] for s in only] == ["Lerato Electrical"]
    detail = (await api.get(f"/subcontractors/{sub['id']}", headers=h)).json()
    assert [d["kind"] for d in detail["documents"]][:2] == ["coida", "tax_clearance"]


@pytest.mark.asyncio
async def test_offer_accept_progress_done_confirm(api):
    owner, h = await _scale(api)
    sub = await _sub(api, h)
    other = await _sub(api, h, name="Sipho Plumbing", contact_name="Sipho")
    customer = (await api.post("/customers", json={"name": "Mokoena family"}, headers=h)).json()
    deal = (await api.post("/deals", json={"title": "Mokoena house renovation", "customer_id": customer["id"], "stage": "won", "value": "250000"}, headers=h)).json()

    api.queued.clear()
    jobs = await _offer(api, h, [sub["id"], other["id"]], deal_id=deal["id"])
    assert len(jobs) == 2 and all(j["status"] == "offered" and j["link_url"] for j in jobs)
    assert jobs[0]["deal_title"] == "Mokoena house renovation"
    assert sum(1 for name, _ in api.queued if name.endswith("send_subcontract_offer_task")) == 2
    job = next(j for j in jobs if j["supplier_id"] == sub["id"])
    me = await _sign_in(api, job["link_url"])

    # They see only their own jobs, never the client or other subcontractors.
    page = await api.get("/public/sub/me", headers=me)
    assert page.status_code == 200 and page.headers["cache-control"] == "no-store"
    body = page.json()
    assert body["name"] == "Thabo" and [j["id"] for j in body["jobs"]] == [job["id"]]
    assert body["email"] == sub["email"] and len(body["companies"]) == 1
    assert "Mokoena" not in page.text and "Sipho" not in page.text

    # Progress before accepting is refused; accepting puts it on the calendar and tells the company.
    assert (await api.post(f"/public/sub/jobs/{job['id']}/updates", data={"progress": "10"}, headers=me)).status_code == 409
    res = await api.post(f"/public/sub/jobs/{job['id']}/accept", headers=me)
    assert res.status_code == 200 and res.json()["jobs"][0]["status"] == "accepted"
    detail = (await api.get(f"/subcontract-jobs/{job['id']}", headers=h)).json()
    assert detail["status"] == "accepted" and detail["activity_id"]
    async with AsyncSessionLocal() as db:
        set_system(db)
        activity = await db.get(Activity, uuid.UUID(detail["activity_id"]))
        assert activity.due_date == TODAY + timedelta(days=3) and str(activity.deal_id) == deal["id"]
        assert activity.subject == "Thabo Plumbing: Bathroom first fix" and str(activity.owner_id) == str(owner["user_id"])
        kinds = (await db.scalars(select(Notification.params).where(Notification.user_id == owner["user_id"], Notification.kind == "subcontract"))).all()
        assert [k["event"] for k in kinds] == ["accepted"]
    # Accepting twice is harmless.
    assert (await api.post(f"/public/sub/jobs/{job['id']}/accept", headers=me)).status_code == 200

    # Progress with photos from the phone.
    res = await api.post(
        f"/public/sub/jobs/{job['id']}/updates", data={"progress": "40", "note": "Pipes in"}, headers=me,
        files=[("photos", ("a.jpg", io.BytesIO(JPEG), "image/jpeg")), ("photos", ("b.png", io.BytesIO(PNG), "image/png"))],
    )
    assert res.status_code == 200, res.text
    update = res.json()["jobs"][0]["updates"][0]
    assert update["progress"] == 40 and len(update["photo_ids"]) == 2 and update["by_you"]
    photo = await api.get(f"/public/sub/jobs/{job['id']}/photos/{update['photo_ids'][0]}", headers=me)
    assert photo.status_code == 200 and photo.headers["content-type"] == "image/jpeg"
    assert (await api.get(f"/subcontract-photos/{update['photo_ids'][1]}", headers=h)).headers["content-type"] == "image/png"
    # Not a photo, too many photos, nothing at all: refused.
    bad = await api.post(f"/public/sub/jobs/{job['id']}/updates", files=[("photos", ("x.jpg", io.BytesIO(b"<svg/>"), "image/jpeg"))], headers=me)
    assert bad.status_code == 422
    many = [("photos", (f"{i}.jpg", io.BytesIO(JPEG), "image/jpeg")) for i in range(7)]
    assert (await api.post(f"/public/sub/jobs/{job['id']}/updates", files=many, headers=me)).status_code == 422
    assert (await api.post(f"/public/sub/jobs/{job['id']}/updates", data={"note": " "}, headers=me)).status_code == 422

    # The other subcontractor can't see or touch this job, or its photos.
    them = await _sign_in(api, next(j for j in jobs if j["supplier_id"] == other["id"])["link_url"])
    assert (await api.post(f"/public/sub/jobs/{job['id']}/accept", headers=them)).status_code == 404
    assert (await api.get(f"/public/sub/jobs/{job['id']}/photos/{update['photo_ids'][0]}", headers=them)).status_code == 404
    # Signed out: nothing.
    assert (await api.get("/public/sub/me")).status_code == 401

    # Done -> the company sends it back -> done again -> confirmed: the calendar task is ticked off.
    assert (await api.post(f"/subcontract-jobs/{job['id']}/confirm", json={}, headers=h)).status_code == 409
    done = await api.post(f"/public/sub/jobs/{job['id']}/done", json={"reason": "All tested"}, headers=me)
    assert done.json()["jobs"][0]["status"] == "completed"
    assert (await api.post(f"/subcontract-jobs/{job['id']}/reopen", json={}, headers=h)).status_code == 422
    api.queued.clear()
    back = await api.post(f"/subcontract-jobs/{job['id']}/reopen", json={"reason": "Geyser valve leaking"}, headers=h)
    assert back.json()["status"] == "accepted"
    # They're emailed that it came back, with the reason.
    told = [args for name, args in api.queued if name.endswith("send_subcontract_update_task")]
    assert told == [(job["id"], "reopened", "Geyser valve leaking", None)]
    page = (await api.get("/public/sub/me", headers=me)).json()
    assert page["jobs"][0]["updates"][0]["note"] == "Geyser valve leaking" and not page["jobs"][0]["updates"][0]["by_you"]
    await api.post(f"/public/sub/jobs/{job['id']}/done", json={}, headers=me)
    confirmed = (await api.post(f"/subcontract-jobs/{job['id']}/confirm", json={}, headers=h)).json()
    assert confirmed["status"] == "confirmed" and confirmed["progress"] == 100
    async with AsyncSessionLocal() as db:
        set_system(db)
        assert (await db.get(Activity, uuid.UUID(detail["activity_id"]))).done
    # The project shows its subcontracted work.
    on_deal = (await api.get("/subcontract-jobs", params={"deal_id": deal["id"]}, headers=h)).json()
    assert {j["status"] for j in on_deal} == {"confirmed", "offered"}


@pytest.mark.asyncio
async def test_decline_withdraw_and_links(api):
    _, h = await _scale(api)
    sub = await _sub(api, h)
    job = (await _offer(api, h, [sub["id"]], send_email=False))[0]
    token = _token(job["link_url"])
    me = await _sign_in(api, job["link_url"])

    declined = await api.post(f"/public/sub/jobs/{job['id']}/decline", json={"reason": "Booked that week"}, headers=me)
    assert declined.json()["jobs"][0]["status"] == "declined"
    assert (await api.get(f"/subcontract-jobs/{job['id']}", headers=h)).json()["decline_reason"] == "Booked that week"
    assert (await api.post(f"/public/sub/jobs/{job['id']}/accept", headers=me)).status_code == 409

    # Withdrawn before an answer: gone from their page, and can't be accepted.
    second = (await _offer(api, h, [sub["id"]], title="Kitchen", send_email=False))[0]
    assert (await api.patch(f"/subcontract-jobs/{second['id']}", json={"amount": "9000"}, headers=h)).json()["amount"] == "9000.00"
    api.queued.clear()
    assert (await api.post(f"/subcontract-jobs/{second['id']}/withdraw", json={}, headers=h)).json()["status"] == "withdrawn"
    assert [a[1] for n, a in api.queued if n.endswith("send_subcontract_update_task")] == ["withdrawn"]
    assert second["id"] not in [j["id"] for j in (await api.get("/public/sub/me", headers=me)).json()["jobs"]]
    refused = await api.post(f"/public/sub/jobs/{second['id']}/accept", headers=me)
    assert refused.status_code == 409 and "withdrawn" in refused.json()["message"]
    # An answered job can't be edited.
    assert (await api.patch(f"/subcontract-jobs/{job['id']}", json={"title": "x"}, headers=h)).status_code == 409

    # A link greets them and fills in their email; a new link stops the old one.
    hello = (await api.get(f"/public/sub/link/{token}")).json()
    assert hello["name"] == "Thabo" and hello["email_hint"].startswith("th") and "•••@example.com" in hello["email_hint"]
    renewed = (await api.post(f"/subcontractors/{sub['id']}/link", headers=h)).json()
    new_token = _token(renewed["link_url"])
    assert new_token != token
    assert (await api.get(f"/public/sub/link/{token}")).status_code == 404
    assert (await api.get(f"/public/sub/link/{new_token}")).status_code == 200
    # Stopping their access hides this company's jobs, even when signed in.
    off = (await api.delete(f"/subcontractors/{sub['id']}/link", headers=h)).json()
    assert off["link_url"] is None and off["portal_enabled"] is False
    assert (await api.get("/public/sub/me", headers=me)).json()["jobs"] == []
    assert (await api.get(f"/public/sub/link/{new_token}")).status_code == 404
    # Offering a job turns it back on; deactivating the subcontractor stops it.
    third = (await _offer(api, h, [sub["id"]], title="Geyser", send_email=False))[0]
    assert third["link_url"]
    assert "Geyser" in [j["title"] for j in (await api.get("/public/sub/me", headers=me)).json()["jobs"]]
    await api.patch(f"/subcontractors/{sub['id']}", json={"is_active": False}, headers=h)
    assert (await api.get("/public/sub/me", headers=me)).json()["jobs"] == []
    assert (await api.post("/subcontract-jobs", json={"supplier_ids": [sub["id"]], "title": "x", "start_date": TODAY.isoformat()}, headers=h)).status_code == 409


@pytest.mark.asyncio
async def test_companies_never_see_each_others_subcontractors(api):
    _, h = await _scale(api, "Alpha")
    _, other_h = await _scale(api, "Beta")
    sub = await _sub(api, h)
    job = (await _offer(api, h, [sub["id"]], send_email=False))[0]
    assert (await api.get(f"/subcontractors/{sub['id']}", headers=other_h)).status_code == 404
    assert (await api.get(f"/subcontract-jobs/{job['id']}", headers=other_h)).status_code == 404
    assert (await api.get("/subcontractors", headers=other_h)).json() == []
    assert (await api.get("/subcontract-jobs", headers=other_h)).json() == []
    # A job can't be offered to another company's subcontractor.
    res = await api.post("/subcontract-jobs", json={"supplier_ids": [sub["id"]], "title": "x", "start_date": TODAY.isoformat()}, headers=other_h)
    assert res.status_code == 404
    # A plain supplier can be marked as a subcontractor.
    supplier = (await api.post("/suppliers", json={"name": "Builders Warehouse"}, headers=other_h)).json()
    assert (await api.post(f"/subcontractors/from-supplier/{supplier['id']}", headers=other_h)).json()["name"] == "Builders Warehouse"
    assert (await api.post(f"/subcontractors/from-supplier/{supplier['id']}", headers=h)).status_code == 404


@pytest.mark.asyncio
async def test_bad_links_and_dates(api):
    _, h = await _scale(api)
    assert (await api.get("/public/sub/link/not-a-real-token")).status_code == 404
    assert (await api.get("/public/sub/link/" + "x" * 80)).status_code == 404
    assert (await api.get("/public/sub/me", headers={"Authorization": "Bearer not-a-session"})).status_code == 401
    sub = await _sub(api, h)
    end_before_start = {"supplier_ids": [sub["id"]], "title": "x", "start_date": TODAY.isoformat(), "end_date": (TODAY - timedelta(days=1)).isoformat()}
    assert (await api.post("/subcontract-jobs", json=end_before_start, headers=h)).status_code == 422


@pytest.mark.asyncio
async def test_tasks_ticked_off_from_the_link(api):
    owner, h = await _scale(api)
    sub = await _sub(api, h)
    other = await _sub(api, h, name="Sipho Plumbing", contact_name="Sipho")
    tasks = [{"title": "Chase walls"}, {"title": "Fit DB board", "due_date": (TODAY - timedelta(days=1)).isoformat()}, {"title": "Pressure test"}]
    jobs = await _offer(api, h, [sub["id"], other["id"]], tasks=tasks, send_email=False)
    job = next(j for j in jobs if j["supplier_id"] == sub["id"])
    assert job["tasks_total"] == 3 and job["tasks_done"] == 0 and job["tasks_overdue"] == 1
    detail = (await api.get(f"/subcontract-jobs/{job['id']}", headers=h)).json()
    chase, board, test = detail["tasks"]
    assert [t["title"] for t in detail["tasks"]] == ["Chase walls", "Fit DB board", "Pressure test"]
    assert board["overdue"] and str(chase["created_by"]) == str(owner["user_id"])
    me = await _sign_in(api, job["link_url"])

    # They see the tasks before accepting, but can't tick them yet.
    page = (await api.get("/public/sub/me", headers=me)).json()
    assert [t["title"] for t in page["jobs"][0]["tasks"]] == ["Chase walls", "Fit DB board", "Pressure test"]
    assert (await api.post(f"/public/sub/tasks/{chase['id']}/done", headers=me)).status_code == 409
    await api.post(f"/public/sub/jobs/{job['id']}/accept", headers=me)

    # Ticking a task: progress follows the list; whoever added it is told (no email).
    api.queued.clear()
    res = await api.post(f"/public/sub/tasks/{chase['id']}/done", data={"note": "Both bathrooms"},
                         files=[("photos", ("a.jpg", io.BytesIO(JPEG), "image/jpeg"))], headers=me)
    assert res.status_code == 200, res.text
    pjob = res.json()["jobs"][0]
    assert pjob["progress"] == 33 and pjob["tasks"][0]["done_at"] and pjob["tasks"][0]["done_note"] == "Both bathrooms"
    assert pjob["updates"][0]["task_title"] == "Chase walls" and len(pjob["updates"][0]["photo_ids"]) == 1
    # Ticking it again changes nothing and tells no one twice.
    await api.post(f"/public/sub/tasks/{chase['id']}/done", headers=me)
    async with AsyncSessionLocal() as db:
        set_system(db)
        told = (await db.scalars(select(Notification.params).where(Notification.user_id == owner["user_id"], Notification.kind == "subcontract"))).all()
    assert [n["event"] for n in told if n.get("task")].count("task_done") == 1
    # A manual percentage isn't taken when the job has tasks.
    assert (await api.post(f"/public/sub/jobs/{job['id']}/updates", data={"progress": "90"}, headers=me)).status_code == 422
    assert (await api.post(f"/public/sub/jobs/{job['id']}/updates", data={"note": "Waiting for the DB board"}, headers=me)).status_code == 200
    # The other subcontractor can't tick this job's tasks.
    them = await _sign_in(api, next(j for j in jobs if j["supplier_id"] == other["id"])["link_url"])
    assert (await api.post(f"/public/sub/tasks/{board['id']}/done", headers=them)).status_code == 404

    # The job can't be marked done with tasks open.
    res = await api.post(f"/public/sub/jobs/{job['id']}/done", json={}, headers=me)
    assert res.status_code == 409 and res.json()["error_code"] == "SUBCONTRACT_TASKS_OPEN"

    # Blackwood adds a task, removes one, edits one.
    added = (await api.post(f"/subcontract-jobs/{job['id']}/tasks", json={"title": "Fit geyser"}, headers=h)).json()
    assert added["tasks_total"] == 4 and added["progress"] == 25
    removed = (await api.delete(f"/subcontract-tasks/{test['id']}", headers=h)).json()
    assert removed["tasks_total"] == 3 and removed["progress"] == 33
    renamed = (await api.patch(f"/subcontract-tasks/{board['id']}", json={"title": "Fit and label DB board"}, headers=h)).json()
    assert "Fit and label DB board" in [t["title"] for t in renamed["tasks"]]
    assert (await api.patch(f"/subcontract-tasks/{chase['id']}", json={"title": "x"}, headers=h)).status_code == 409

    # Overdue: the person who added it is told once, by email too.
    from app.services.subcontract_service import SubcontractJobService
    from app.core.tenancy import set_tenant
    async with AsyncSessionLocal() as db:
        set_tenant(db, owner["company_id"])
        assert await SubcontractJobService(db).remind_overdue(TODAY) == 1
        assert await SubcontractJobService(db).remind_overdue(TODAY) == 0
        await db.commit()

    # Finish every task, mark done; Blackwood reopens one: the job goes back to under way.
    for t in (await api.get(f"/subcontract-jobs/{job['id']}", headers=h)).json()["tasks"]:
        if not t["done_at"]:
            await api.post(f"/public/sub/tasks/{t['id']}/done", headers=me)
    done = (await api.post(f"/public/sub/jobs/{job['id']}/done", json={}, headers=me)).json()
    assert done["jobs"][0]["status"] == "completed" and done["jobs"][0]["progress"] == 100
    assert (await api.post(f"/subcontract-tasks/{board['id']}/reopen", json={}, headers=h)).status_code == 422
    api.queued.clear()
    back = (await api.post(f"/subcontract-tasks/{board['id']}/reopen", json={"reason": "Labels missing"}, headers=h)).json()
    assert [a for n, a in api.queued if n.endswith("send_subcontract_update_task")] == [(job["id"], "task_reopened", "Labels missing", "Fit and label DB board")]
    assert back["status"] == "accepted" and back["progress"] == 67 and back["tasks_done"] == 2
    page = (await api.get("/public/sub/me", headers=me)).json()["jobs"][0]
    assert page["updates"][0]["event"] == "task_reopened" and page["updates"][0]["note"] == "Labels missing"
    assert next(t for t in page["tasks"] if t["id"] == board["id"])["done_at"] is None
    # Another company can't touch these tasks.
    _, other_h = await _scale(api, "Gamma")
    assert (await api.delete(f"/subcontract-tasks/{chase['id']}", headers=other_h)).status_code == 404


@pytest.mark.asyncio
async def test_signing_in_with_a_code(api):
    _, h = await _scale(api)
    sub = await _sub(api, h)
    await _offer(api, h, [sub["id"]], send_email=False)

    # An unknown email gets the same answer, and no email goes out.
    api.queued.clear()
    res = await api.post("/public/sub/sign-in/start", json={"email": "nobody@example.com"})
    assert res.status_code == 202 and res.json()["sent_to"] == "no•••@example.com"
    assert not [n for n, _ in api.queued if n.endswith("send_platform_email_task")]
    assert (await api.post("/public/sub/sign-in/start", json={"email": "not an email"})).status_code == 422

    # Typing their email (any case): a code by email, from YGT.
    res = await api.post("/public/sub/sign-in/start", json={"email": sub["email"].upper()})
    assert res.status_code == 202
    code = _code(api)
    email = next(a[0] for n, a in api.queued if n.endswith("send_platform_email_task"))
    assert email["to"] == sub["email"] and code in email["subject"]

    # Wrong codes count; after five, even the right one is refused.
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        bad = await api.post("/public/sub/sign-in/verify", json={"email": sub["email"], "code": wrong})
        assert bad.status_code == 401 and bad.json()["error_code"] == "SUB_CODE_INVALID"
    assert (await api.post("/public/sub/sign-in/verify", json={"email": sub["email"], "code": code})).status_code == 401

    # A fresh code works once.
    me = await _sign_in(api, email=sub["email"])
    assert (await api.get("/public/sub/me", headers=me)).status_code == 200
    again = await api.post("/public/sub/sign-in/verify", json={"email": sub["email"], "code": _code(api)})
    assert again.status_code == 401

    # Signing out here, and everywhere.
    other_phone = await _sign_in(api, email=sub["email"])
    assert (await api.post("/public/sub/sign-out", headers=me)).status_code == 204
    assert (await api.get("/public/sub/me", headers=me)).status_code == 401
    assert (await api.get("/public/sub/me", headers=other_phone)).status_code == 200
    third = await _sign_in(api, email=sub["email"])
    assert (await api.post("/public/sub/sign-out", params={"everywhere": "true"}, headers=third)).status_code == 204
    assert (await api.get("/public/sub/me", headers=other_phone)).status_code == 401

    # Only so many codes an hour.
    api.queued.clear()
    for _ in range(6):
        await api.post("/public/sub/sign-in/start", json={"email": sub["email"]})
    sent = [n for n, _ in api.queued if n.endswith("send_platform_email_task")]
    assert len(sent) < 6


@pytest.mark.asyncio
async def test_one_sign_in_sees_every_companys_jobs(api):
    _, alpha = await _scale(api, "Alpha Build")
    _, beta = await _scale(api, "Beta Build")
    email = f"lerato.{uuid.uuid4().hex[:8]}@example.com"
    a = await _sub(api, alpha, name="Lerato Electrical", contact_name="Lerato", email=email)
    b = await _sub(api, beta, name="L. Mokoena Electrical", contact_name="Lerato", email=email.upper())
    ja = (await _offer(api, alpha, [a["id"]], title="DB board", send_email=False))[0]
    jb = (await _offer(api, beta, [b["id"]], title="Kitchen circuits", send_email=False))[0]

    me = await _sign_in(api, ja["link_url"])
    body = (await api.get("/public/sub/me", headers=me)).json()
    assert {j["title"] for j in body["jobs"]} == {"DB board", "Kitchen circuits"}
    assert len(body["companies"]) == 2 and {c["you_are"] for c in body["companies"]} == {"Lerato Electrical", "L. Mokoena Electrical"}
    by_company = {j["title"]: j["company_id"] for j in body["jobs"]}
    assert by_company["DB board"] != by_company["Kitchen circuits"]

    # Accepting one company's job tells that company only.
    assert (await api.post(f"/public/sub/jobs/{jb['id']}/accept", headers=me)).status_code == 200
    assert (await api.get(f"/subcontract-jobs/{jb['id']}", headers=beta)).json()["status"] == "accepted"
    assert (await api.get(f"/subcontract-jobs/{ja['id']}", headers=alpha)).json()["status"] == "offered"

    # One company stopping access hides only its own jobs.
    await api.delete(f"/subcontractors/{a['id']}/link", headers=alpha)
    assert [j["title"] for j in (await api.get("/public/sub/me", headers=me)).json()["jobs"]] == ["Kitchen circuits"]
    assert (await api.post(f"/public/sub/jobs/{ja['id']}/accept", headers=me)).status_code == 404


@pytest.mark.asyncio
async def test_notes_reach_them_and_documents_warn_before_expiry(api):
    owner, h = await _scale(api)
    sub = await _sub(api, h)
    job = (await _offer(api, h, [sub["id"]], send_email=False))[0]
    me = await _sign_in(api, job["link_url"])
    await api.post(f"/public/sub/jobs/{job['id']}/accept", headers=me)

    # The office's note: emailed to them, and on their page.
    api.queued.clear()
    assert (await api.post(f"/subcontract-jobs/{job['id']}/updates", json={"note": "Client wants white fittings"}, headers=h)).status_code == 201
    assert [a for n, a in api.queued if n.endswith("send_subcontract_update_task")] == [(job["id"], "note", "Client wants white fittings", None)]
    page = (await api.get("/public/sub/me", headers=me)).json()["jobs"][0]
    assert page["updates"][0]["note"] == "Client wants white fittings" and not page["updates"][0]["by_you"]

    from app.core.tenancy import set_tenant
    from app.services.notification_service import NotificationService

    async with AsyncSessionLocal() as db:
        set_tenant(db, owner["company_id"])
        email = await NotificationService(db).compose_subcontract_update(uuid.UUID(job["id"]), "note", "Client wants white fittings", None)
    assert email.to == sub["email"] and "added a note" in email.subject and "white fittings" in email.text

    # Documents: one expiring in 20 days, one expiring today, one far off.
    for kind, expires in (("tax_clearance", TODAY + timedelta(days=20)), ("coida", TODAY), ("cidb", TODAY + timedelta(days=200))):
        await api.post(f"/subcontractors/{sub['id']}/documents", data={"kind": kind, "expires_on": expires.isoformat()}, headers=h)
    from app.services.subcontract_service import SubcontractorService

    async with AsyncSessionLocal() as db:
        set_tenant(db, owner["company_id"])
        assert await SubcontractorService(db).warn_documents(TODAY) == 2
        assert await SubcontractorService(db).warn_documents(TODAY) == 0  # once each
        await db.commit()
    async with AsyncSessionLocal() as db:
        set_system(db)
        warned = (await db.scalars(select(Notification.title).where(Notification.user_id == owner["user_id"], Notification.kind == "subcontract_document"))).all()
    assert sorted(warned) == sorted([
        f"Thabo Plumbing's tax clearance expires on {(TODAY + timedelta(days=20)).strftime('%d %b %Y')}",
        "Thabo Plumbing's COIDA letter expires today",
    ])
