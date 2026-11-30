"""
Job openings (app/services/job_service.py).

Anyone adds a job; a user's job waits for an admin, an admin's is approved
at once. Pending and rejected jobs are seen only by the person who added
them and by admins. Approved jobs close by themselves after 30 days.
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from app.database.database import engine
from app.services.job_service import DAILY_LIMIT
from tests.helpers import headers_for

JOB = {"company_name": "Zoho Pvt Ltd", "title": "Python Developer", "location": "Chennai",
       "experience": "2-4 years", "description": "FastAPI, PostgreSQL",
       "source_url": "https://www.linkedin.com/jobs/view/1"}


async def add_job(client, who, **changes):
    r = await client.post("/jobs", headers=headers_for(who), json={**JOB, **changes})
    assert r.status_code == 201, r.text
    return r.json()


async def jobs(client, who, status="open"):
    r = await client.get("/jobs", headers=headers_for(who), params={"status": status})
    assert r.status_code == 200, r.text
    return [j["title"] for j in r.json()]


# ---------------------------------------------------------------- adding
async def test_a_users_job_waits_for_an_admin(client, user, other_user, admin):
    job = await add_job(client, user)
    assert job["status"] == "pending" and job["submitted_by_me"] is True
    assert job["company"] == "Zoho Pvt Ltd"

    assert await jobs(client, other_user) == []                     # not open yet
    assert await jobs(client, other_user, "pending") == []          # and not someone else's to see
    assert await jobs(client, user, "pending") == ["Python Developer"]
    assert await jobs(client, admin, "pending") == ["Python Developer"]
    r = await client.get(f"/jobs/{job['id']}", headers=headers_for(other_user))
    assert r.status_code == 404                                     # not even "it exists"


async def test_an_admins_job_is_approved_at_once_for_30_days(client, user, admin):
    job = await add_job(client, admin)
    assert job["status"] == "approved"
    opened = datetime.fromisoformat(job["approved_at"])
    assert datetime.fromisoformat(job["expires_at"]) - opened == timedelta(days=30)
    assert await jobs(client, user) == ["Python Developer"]


async def test_the_company_is_shared_with_contacts(client, user, admin):
    await client.post("/hr-contacts/v2/add", headers=headers_for(admin),
                      json={"name": "Priya Sharma", "email": "priya@zoho.com", "company_name": "Zoho"})
    job = await add_job(client, admin)                              # "Zoho Pvt Ltd" is the same company
    r = await client.get("/jobs", headers=headers_for(user), params={"company_id": job["company_id"]})
    assert [j["id"] for j in r.json()] == [job["id"]]
    async with engine.connect() as conn:
        assert (await conn.execute(text("SELECT count(*) FROM companies"))).scalar() == 1


async def test_bad_jobs_are_refused(client, user):
    def body(**changes):
        return {**JOB, **changes}
    for bad in [body(source_url="javascript:alert(1)"), body(source_url="www.zoho.com"),
                body(title="P"), body(company_name="   "), body(description="x" * 20001)]:
        r = await client.post("/jobs", headers=headers_for(user), json=bad)
        assert r.status_code == 422, bad
    r = await client.post("/jobs", headers=headers_for(user), json=body(company_name="..."))
    assert r.status_code == 422                                      # no letters, no company


async def test_a_user_can_add_20_jobs_a_day(client, user, admin):
    for i in range(DAILY_LIMIT):
        await add_job(client, user, title=f"Job {i}")
    r = await client.post("/jobs", headers=headers_for(user), json=JOB)
    assert r.status_code == 429
    await add_job(client, admin, title="Admins have no limit")


# ---------------------------------------------------------------- edit / delete
async def test_the_owner_edits_or_deletes_only_while_pending(client, user, other_user, admin):
    job = await add_job(client, user)
    url = f"/jobs/{job['id']}"

    r = await client.put(url, headers=headers_for(other_user), json=JOB)
    assert r.status_code == 404                                      # can't see it, can't touch it
    r = await client.put(url, headers=headers_for(user), json={**JOB, "title": "Backend Developer"})
    assert r.status_code == 200 and r.json()["title"] == "Backend Developer"

    await client.post(f"{url}/approve", headers=headers_for(admin))
    r = await client.put(url, headers=headers_for(user), json=JOB)
    assert r.status_code == 403                                      # approved: no more changes
    assert (await client.delete(url, headers=headers_for(user))).status_code == 403
    assert (await client.delete(url, headers=headers_for(admin))).status_code == 204
    assert await jobs(client, admin) == []


# ---------------------------------------------------------------- admin review
async def test_only_admins_review_jobs(client, user):
    job = await add_job(client, user)
    for action in ["approve", "close"]:
        assert (await client.post(f"/jobs/{job['id']}/{action}", headers=headers_for(user))).status_code == 403
    r = await client.post(f"/jobs/{job['id']}/reject", headers=headers_for(user), json={"reason": "Spam"})
    assert r.status_code == 403


async def test_a_rejected_job_shows_its_reason_to_its_owner_only(client, user, other_user, admin):
    job = await add_job(client, user)
    r = await client.post(f"/jobs/{job['id']}/reject", headers=headers_for(admin), json={"reason": "Link is broken"})
    assert r.status_code == 200 and r.json()["status"] == "rejected"

    mine = (await client.get(f"/jobs/{job['id']}", headers=headers_for(user))).json()
    assert mine["reject_reason"] == "Link is broken"
    assert await jobs(client, other_user, "rejected") == []
    # A rejected job can't be approved later, nor a pending one closed
    assert (await client.post(f"/jobs/{job['id']}/approve", headers=headers_for(admin))).status_code == 409
    other = await add_job(client, user, title="Another")
    assert (await client.post(f"/jobs/{other['id']}/close", headers=headers_for(admin))).status_code == 409


async def test_an_admin_closes_a_job(client, user, admin):
    job = await add_job(client, admin)
    r = await client.post(f"/jobs/{job['id']}/close", headers=headers_for(admin))
    assert r.status_code == 200 and r.json()["status"] == "closed"
    assert await jobs(client, user) == []
    assert await jobs(client, user, "closed") == ["Python Developer"]     # closed jobs stay visible


async def test_a_job_closes_by_itself_after_30_days(client, user, admin):
    job = await add_job(client, admin)
    # Pretend the 30 days are over: no nightly job runs, the queries check the time
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE jobs SET expires_at = :past WHERE id = :id"),
                           {"past": datetime.now(timezone.utc) - timedelta(minutes=1), "id": job["id"]})

    assert await jobs(client, user) == []
    assert await jobs(client, user, "closed") == ["Python Developer"]
    r = await client.get(f"/jobs/{job['id']}", headers=headers_for(user))
    assert r.json()["status"] == "closed"
    assert (await client.post(f"/jobs/{job['id']}/close", headers=headers_for(admin))).status_code == 409
