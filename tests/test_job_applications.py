"""
The application tracker (Step 15.6): one status per user per job.

- Any of the 6 statuses, forward or back; anything else is refused
- Only approved or closed jobs; pending / rejected refused, hidden jobs 404
- One row per user and job, however many times it is set
- Private: other users never see my status; admins see everyone's (name + status)
- "tracked" tab: my tracked jobs only, closed ones too
- Sending for a job sets "emailed" over nothing or "saved", never over a later status,
  and only for delivered emails
"""
from datetime import datetime, timedelta, timezone

from tests.helpers import headers_for
from tests.test_job_emails import add_job, get_job, sql
from tests.test_send import send_body, set_up_sender


async def set_status(client, who, job_id, value):
    return await client.put(f"/jobs/{job_id}/my-status", headers=headers_for(who), json={"status": value})


async def listed(client, who, tab):
    r = await client.get("/jobs", headers=headers_for(who), params={"status": tab})
    assert r.status_code == 200, r.text
    return {j["title"]: j for j in r.json()}


# ---------------------------------------------------------------- setting a status
async def test_any_status_forward_or_back(client, user, admin):
    job = await add_job(client, admin)
    assert job["my_status"] is None

    for value in ["saved", "applied", "interview", "rejected", "interview", "offer", "emailed", "saved"]:
        r = await set_status(client, user, job["id"], value)
        assert r.status_code == 200, r.text
        assert r.json()["my_status"] == value                  # the reply is the updated job

    assert (await get_job(client, user, job["id"]))["my_status"] == "saved"
    assert (await listed(client, user, "open"))["Python Developer"]["my_status"] == "saved"
    assert await sql("SELECT count(*) FROM job_applications") == [(1,)]   # still one row


async def test_unknown_or_missing_status_is_refused(client, user, admin):
    job = await add_job(client, admin)
    for body in [{"status": "hired"}, {"status": "Applied"}, {"status": ""}, {"status": None}, {}]:
        r = await client.put(f"/jobs/{job['id']}/my-status", headers=headers_for(user), json=body)
        assert r.status_code == 422, (body, r.text)
    assert await sql("SELECT count(*) FROM job_applications") == [(0,)]


async def test_only_approved_or_closed_jobs_can_be_tracked(client, user, other_user, admin):
    closed = await add_job(client, admin, title="Closed")
    await client.post(f"/jobs/{closed['id']}/close", headers=headers_for(admin))
    expired = await add_job(client, admin, title="Expired")
    await sql("UPDATE jobs SET expires_at = :t WHERE id = :id",
              t=datetime.now(timezone.utc) - timedelta(minutes=1), id=expired["id"])
    my_pending = await add_job(client, user, title="Mine, pending")
    my_rejected = await add_job(client, user, title="Mine, rejected")
    await client.post(f"/jobs/{my_rejected['id']}/reject", headers=headers_for(admin), json={"reason": "Not real"})
    their_pending = await add_job(client, other_user, title="Theirs, pending")

    # An interview can come after a job closes
    assert (await set_status(client, user, closed["id"], "interview")).status_code == 200
    assert (await set_status(client, user, expired["id"], "offer")).status_code == 200

    assert (await set_status(client, user, my_pending["id"], "saved")).status_code == 409
    assert (await set_status(client, user, my_rejected["id"], "saved")).status_code == 409
    assert (await set_status(client, user, their_pending["id"], "saved")).status_code == 404   # hidden
    assert (await set_status(client, user, 999999, "saved")).status_code == 404
    assert await sql("SELECT count(*) FROM job_applications") == [(2,)]


async def test_clearing_a_status(client, user, other_user, admin):
    job = await add_job(client, admin)
    await set_status(client, user, job["id"], "applied")
    await set_status(client, other_user, job["id"], "saved")

    assert (await client.delete(f"/jobs/{job['id']}/my-status", headers=headers_for(user))).status_code == 204
    assert (await get_job(client, user, job["id"]))["my_status"] is None
    assert (await client.delete(f"/jobs/{job['id']}/my-status", headers=headers_for(user))).status_code == 204  # again: fine
    assert (await get_job(client, other_user, job["id"]))["my_status"] == "saved"                             # theirs stays

    their_pending = await add_job(client, other_user, title="Theirs, pending")
    assert (await client.delete(f"/jobs/{their_pending['id']}/my-status", headers=headers_for(user))).status_code == 404


async def test_signed_out_people_cannot_track(client, admin):
    job = await add_job(client, admin)
    # No token: HTTPBearer refuses with 403 before the route runs
    assert (await client.put(f"/jobs/{job['id']}/my-status", json={"status": "saved"})).status_code == 403
    assert (await client.delete(f"/jobs/{job['id']}/my-status")).status_code == 403
    assert await sql("SELECT count(*) FROM job_applications") == [(0,)]


# ---------------------------------------------------------------- who sees what
async def test_my_status_is_private_but_admins_see_everyone(client, user, other_user, admin):
    job = await add_job(client, admin)
    await set_status(client, user, job["id"], "interview")
    await set_status(client, other_user, job["id"], "applied")

    for_other = await get_job(client, other_user, job["id"])
    assert for_other["my_status"] == "applied" and for_other["trackers"] is None
    assert (await listed(client, user, "open"))["Python Developer"]["trackers"] is None

    for_admin = await get_job(client, admin, job["id"])
    assert for_admin["my_status"] is None                                   # the admin isn't tracking it
    assert for_admin["trackers"] == [{"name": other_user.name, "status": "applied"},   # latest change first
                                     {"name": user.name, "status": "interview"}]
    assert (await listed(client, admin, "open"))["Python Developer"]["trackers"] == for_admin["trackers"]

    nobody = await add_job(client, admin, title="Nobody tracks this")
    assert (await get_job(client, admin, nobody["id"]))["trackers"] == []


async def test_tracked_tab_shows_only_my_tracked_jobs(client, user, other_user, admin):
    a = await add_job(client, admin, title="Applied, open")
    b = await add_job(client, admin, title="Interview, closed")
    await add_job(client, admin, title="Not tracked")
    theirs = await add_job(client, admin, title="Only they track it")
    await set_status(client, user, a["id"], "applied")
    await set_status(client, user, b["id"], "interview")
    await client.post(f"/jobs/{b['id']}/close", headers=headers_for(admin))
    await set_status(client, other_user, theirs["id"], "saved")

    mine = await listed(client, user, "tracked")
    assert {t: j["my_status"] for t, j in mine.items()} == {"Applied, open": "applied", "Interview, closed": "interview"}
    assert mine["Interview, closed"]["status"] == "closed"
    assert set(await listed(client, other_user, "tracked")) == {"Only they track it"}
    assert await listed(client, admin, "tracked") == {}                     # admins: their own, not everyone's


async def test_deleting_a_job_deletes_its_statuses(client, user, admin):
    job = await add_job(client, admin)
    await set_status(client, user, job["id"], "applied")
    assert (await client.delete(f"/jobs/{job['id']}", headers=headers_for(admin))).status_code == 204
    assert await sql("SELECT count(*) FROM job_applications") == [(0,)]


# ---------------------------------------------------------------- "emailed" by itself
async def test_sending_for_a_job_marks_it_emailed(client, user, admin):
    ready = await set_up_sender(client, user)
    fresh = await add_job(client, admin, title="Nothing yet")
    saved = await add_job(client, admin, title="Saved")
    further = await add_job(client, admin, title="Interview")
    await set_status(client, user, saved["id"], "saved")
    await set_status(client, user, further["id"], "interview")

    for job in (fresh, saved, further):
        r = await client.post("/email/send", headers=ready["h"], json={**send_body(ready, "ok1"), "job_id": job["id"]})
        assert r.status_code == 202, r.text

    mine = await listed(client, user, "tracked")
    assert {t: j["my_status"] for t, j in mine.items()} == {"Nothing yet": "emailed", "Saved": "emailed", "Interview": "interview"}


async def test_only_delivered_emails_for_a_job_mark_it(client, user, admin):
    ready = await set_up_sender(client, user)
    failed = await add_job(client, admin, title="Only a failed email")
    no_job = await add_job(client, admin, title="Emailed without the job")
    await client.post("/email/send", headers=ready["h"], json={**send_body(ready, "bad"), "job_id": failed["id"]})
    await client.post("/email/send", headers=ready["h"], json=send_body(ready, "ok1"))

    assert await sql("SELECT status FROM email_transactions ORDER BY id") == [("FAILED",), ("SUCCESS",)]
    assert await listed(client, user, "tracked") == {}
    assert (await get_job(client, user, no_job["id"]))["my_status"] is None


async def test_emailed_is_only_for_the_sender(client, user, other_user, admin):
    ready = await set_up_sender(client, user)
    job = await add_job(client, admin)
    await set_status(client, other_user, job["id"], "saved")
    await client.post("/email/send", headers=ready["h"], json={**send_body(ready, "ok1", "ok2"), "job_id": job["id"]})

    assert (await get_job(client, user, job["id"]))["my_status"] == "emailed"
    assert (await get_job(client, other_user, job["id"]))["my_status"] == "saved"     # theirs untouched
    assert await sql("SELECT count(*) FROM job_applications WHERE status = 'emailed'") == [(1,)]   # 2 emails, 1 row
