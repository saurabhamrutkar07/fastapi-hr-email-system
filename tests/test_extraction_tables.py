"""
The tables behind AI uploads (Step 17): extraction_jobs and job_contacts.

These check the rules the database itself enforces, so they hold even if
some code forgets them: a job needs files or text, only known statuses,
what happens when a user, a job or a contact is deleted, and one link per
HR and job.
"""
import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError

from app.database.database import AsyncSessionLocal
from app.models.models import EXTRACTION_STATUSES, ExtractionJob, HRContactsV2, Job, JobContact, User
from tests.helpers import create_user, headers_for


async def save(*rows):
    async with AsyncSessionLocal() as session:
        session.add_all(rows)
        await session.commit()
        for row in rows:
            await session.refresh(row)
    return rows[0] if len(rows) == 1 else rows


async def fetch(model, **where):
    async with AsyncSessionLocal() as session:
        return (await session.execute(select(model).filter_by(**where))).scalars().all()


async def remove(model, **where):
    async with AsyncSessionLocal() as session:
        await session.execute(delete(model).filter_by(**where))
        await session.commit()


async def refused(row, constraint):
    """Saving `row` must fail, and the error must name the rule that stopped it."""
    with pytest.raises(IntegrityError) as error:
        await save(row)
    assert constraint in str(error.value)


async def make_job(client, admin, title="Python Developer"):
    r = await client.post("/jobs", headers=headers_for(admin), json={"company_name": "Zoho", "title": title})
    assert r.status_code == 201
    return r.json()["id"]


async def make_contact(client, admin, email="priya@zoho.com"):
    r = await client.post("/hr-contacts/v2/add", headers=headers_for(admin),
                          json={"name": "Priya Sharma", "email": email, "company_name": "Zoho"})
    assert r.status_code == 201
    return r.json()["contact_id"]


# ---------------------------------------------------------------- extraction_jobs
async def test_a_text_upload_starts_queued_with_no_tries(user):
    job = await save(ExtractionJob(user_id=user.id, text="We're hiring at Zoho, mail priya@zoho.com"))
    assert job.status == "queued" and job.attempts == 0
    assert job.created_at is not None and job.updated_at is not None
    assert job.file_keys is None and job.locked_at is None and job.result is None and job.finished_at is None


async def test_a_file_upload_keeps_its_lists_and_the_ai_result_keeps_its_shape(user):
    result = {"company": "Zoho", "contacts": [{"name": "Priya", "email": "priya@zoho.com"}], "job": None}
    job = await save(ExtractionJob(user_id=user.id, file_keys=["extractions/1/a.png", "extractions/1/b.png"],
                                   file_names=["post 1.png", "post 2.png"], file_hash="ab" * 32,
                                   result=result, warnings=["phone '12345' is not a 10-digit number, removed"]))
    [stored] = await fetch(ExtractionJob, id=job.id)
    assert stored.file_keys == ["extractions/1/a.png", "extractions/1/b.png"]
    assert stored.file_names == ["post 1.png", "post 2.png"]
    assert stored.result == result and stored.warnings[0].startswith("phone")


async def test_the_database_itself_fills_in_status_and_tries(user):
    # A row added outside the app (a script, psql) gets the same starting values
    async with AsyncSessionLocal() as session:
        await session.execute(text("INSERT INTO extraction_jobs (user_id, text) VALUES (:user, 'hi')"), {"user": user.id})
        await session.commit()
    [job] = await fetch(ExtractionJob)
    assert job.status == "queued" and job.attempts == 0 and job.created_at is not None


async def test_an_upload_with_neither_files_nor_text_is_refused(user):
    await refused(ExtractionJob(user_id=user.id), "ck_extraction_jobs_input")


@pytest.mark.parametrize("status", EXTRACTION_STATUSES)
async def test_every_known_status_is_accepted(user, status):
    job = await save(ExtractionJob(user_id=user.id, text="x", status=status))
    assert job.status == status


@pytest.mark.parametrize("status", ["pending", "QUEUED", "done ", ""])
async def test_an_unknown_status_is_refused(user, status):
    await refused(ExtractionJob(user_id=user.id, text="x", status=status), "ck_extraction_jobs_status")


def test_the_statuses_follow_the_journey_of_an_upload():
    assert EXTRACTION_STATUSES == ("queued", "processing", "done", "failed",
                                   "submitted", "approved", "rejected", "discarded")


async def test_deleting_the_uploader_deletes_their_uploads(user):
    other = await create_user("other@example.com")
    await save(ExtractionJob(user_id=user.id, text="mine"), ExtractionJob(user_id=other.id, text="theirs"))
    await remove(User, id=user.id)
    assert [j.text for j in await fetch(ExtractionJob)] == ["theirs"]


async def test_deleting_the_admin_who_reviewed_keeps_the_upload(user):
    reviewer = await create_user("reviewer@example.com", role="admin")
    job = await save(ExtractionJob(user_id=user.id, text="x", status="rejected", reviewed_by=reviewer.id,
                                   reject_reason="Not a job post"))
    await remove(User, id=reviewer.id)
    [stored] = await fetch(ExtractionJob, id=job.id)
    assert stored.reviewed_by is None and stored.reject_reason == "Not a job post"


async def test_deleting_the_job_made_on_approval_keeps_the_upload(client, user, admin):
    job_id = await make_job(client, admin)
    upload = await save(ExtractionJob(user_id=user.id, text="x", status="approved", job_id=job_id))
    await remove(Job, id=job_id)
    [stored] = await fetch(ExtractionJob, id=upload.id)
    assert stored.job_id is None and stored.status == "approved"


async def test_an_upload_cannot_point_at_a_job_that_does_not_exist(user):
    with pytest.raises(IntegrityError):
        await save(ExtractionJob(user_id=user.id, text="x", job_id=9999))


# ---------------------------------------------------------------- job_contacts
async def test_one_hr_can_have_many_jobs_and_one_job_many_hrs(client, admin):
    python, react = await make_job(client, admin), await make_job(client, admin, "React Developer")
    priya, rahul = await make_contact(client, admin), await make_contact(client, admin, "rahul@zoho.com")
    await save(JobContact(job_id=python, contact_id=priya), JobContact(job_id=react, contact_id=priya),
               JobContact(job_id=python, contact_id=rahul))
    assert {link.job_id for link in await fetch(JobContact, contact_id=priya)} == {python, react}
    assert {link.contact_id for link in await fetch(JobContact, job_id=python)} == {priya, rahul}


async def test_the_same_link_cannot_be_added_twice(client, admin):
    job_id, contact_id = await make_job(client, admin), await make_contact(client, admin)
    await save(JobContact(job_id=job_id, contact_id=contact_id))
    await refused(JobContact(job_id=job_id, contact_id=contact_id), "job_contacts_pkey")


async def test_deleting_a_job_or_a_contact_removes_its_links_only(client, admin):
    python, react = await make_job(client, admin), await make_job(client, admin, "React Developer")
    priya, rahul = await make_contact(client, admin), await make_contact(client, admin, "rahul@zoho.com")
    await save(JobContact(job_id=python, contact_id=priya), JobContact(job_id=react, contact_id=rahul))

    await remove(Job, id=python)
    assert [(link.job_id, link.contact_id) for link in await fetch(JobContact)] == [(react, rahul)]
    await remove(HRContactsV2, id=rahul)
    assert await fetch(JobContact) == []
    assert len(await fetch(HRContactsV2)) == 1 and len(await fetch(Job)) == 1   # the HR and the job stay


async def test_a_link_needs_a_real_job_and_a_real_contact(client, admin):
    job_id, contact_id = await make_job(client, admin), await make_contact(client, admin)
    for link in [JobContact(job_id=9999, contact_id=contact_id), JobContact(job_id=job_id, contact_id=9999)]:
        with pytest.raises(IntegrityError):
            await save(link)
