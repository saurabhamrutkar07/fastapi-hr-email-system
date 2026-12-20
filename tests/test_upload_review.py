"""
Checking an AI upload before an admin sees it (Step 17, task 4):
the upload's page, fixing what the AI found, sending it for review, discarding it;
then the admin's preview, approve and reject.

Rows go straight into the table as the worker would leave them ("done" with a result).
"""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from sqlalchemy import func, select

from app.ai.extraction import check
from app.database.database import AsyncSessionLocal
from app.database.repositories import add_fresh_hr_contact, get_or_create_company
from app.models.models import ExtractionJob, HRContactEmail, HRContactsV2, Job, JobContact
from app.services import extraction_service
from tests.helpers import headers_for

POST = "Hiring Python developers at Zoho. Mail Priya Sharma at priya@zoho.com."
AI_REPLY = ('{"company": "Zoho", "contacts": [{"name": "Priya Sharma", "job_title": "HR", '
            '"email": "priya@zoho.com", "phone": "+91 98765 43210"}], "job": {"title": "Python Developer", '
            '"location": "Pune", "experience": "2-4 years", "skills": ["Python"], "description": null}}')


def contact(name="Priya Sharma", email="priya@zoho.com", phone=None, job_title="HR"):
    return {"name": name, "job_title": job_title, "email": email, "phone": phone}


def edit(contacts=None, company="Zoho", job=None):
    return {"company": company, "contacts": [contact()] if contacts is None else contacts, "job": job}


async def add_upload(user, status="done", **fields):
    """An upload the AI has read: the reply in raw, the checked answer in result."""
    result, warnings = check(AI_REPLY)
    fields = {"text": POST, "raw": AI_REPLY, "result": result.model_dump(), "warnings": warnings, **fields}
    async with AsyncSessionLocal() as session:
        job = ExtractionJob(user_id=user.id, status=status, **fields)
        session.add(job)
        await session.commit()
        return job.id


async def row(job_id):
    async with AsyncSessionLocal() as session:
        return await session.get(ExtractionJob, job_id)


async def put(client, who, job_id, body):
    return await client.put(f"/extractions/{job_id}/result", headers=headers_for(who), json=body)


async def post(client, who, job_id, action):
    return await client.post(f"/extractions/{job_id}/{action}", headers=headers_for(who))


# ---------------------------------------------------------------- the upload's page
async def test_page_shows_what_the_ai_found(client, user):
    job_id = await add_upload(user, warnings=["phone '123' is not a 10-digit number, removed"])
    r = await client.get(f"/extractions/{job_id}", headers=headers_for(user))
    assert r.status_code == 200
    body = r.json()
    assert body["result"]["contacts"][0]["phone"] == "9876543210"
    assert body["result"]["job"]["title"] == "Python Developer"
    assert body["warnings"] == ["phone '123' is not a 10-digit number, removed"]
    assert body["files"] == [] and body["submitted_at"] is None


async def test_page_links_each_file(client, user):
    job_id = await add_upload(user, text=None, file_keys=["extractions/1/a/1.png", "extractions/1/a/2.png"],
                              file_names=["post.png", "post-2.png"])
    body = (await client.get(f"/extractions/{job_id}", headers=headers_for(user))).json()
    assert body["files"] == [{"name": "post.png", "url": "https://fake-s3/extractions/1/a/1.png"},
                             {"name": "post-2.png", "url": "https://fake-s3/extractions/1/a/2.png"}]


async def test_page_before_the_ai_has_read_it(client, user):
    job_id = await add_upload(user, status="queued", raw=None, result=None, warnings=None)
    body = (await client.get(f"/extractions/{job_id}", headers=headers_for(user))).json()
    assert body["result"] is None and body["warnings"] == []


async def test_the_list_has_no_results(client, user):
    """The list stays small: what the AI found is only on the upload's own page."""
    await add_upload(user)
    item = (await client.get("/extractions", headers=headers_for(user))).json()[0]
    assert "result" not in item and "files" not in item


async def test_page_is_404_for_others_but_not_admins(client, user, other_user, admin):
    job_id = await add_upload(user)
    assert (await client.get(f"/extractions/{job_id}", headers=headers_for(other_user))).status_code == 404
    assert (await client.get(f"/extractions/{job_id}", headers=headers_for(admin))).json()["result"]


# ---------------------------------------------------------------- fixing what the AI found
async def test_fixes_are_saved_and_cleaned(client, user):
    job_id = await add_upload(user)
    body = edit(contacts=[contact(name="  Priya S  ", email="Priya@Zoho.com", phone="+91 98765-43210"),
                          contact(name="", email=None, job_title="n/a")],          # an empty row
                job={"title": "Backend Developer", "location": "", "experience": None,
                     "skills": ["Python", "SQL"], "description": None})
    r = await put(client, user, job_id, body)
    assert r.status_code == 200
    result = r.json()["result"]
    assert result["contacts"] == [{"name": "Priya S", "job_title": "HR", "email": "priya@zoho.com", "phone": "9876543210"}]
    assert result["job"] == {"title": "Backend Developer", "location": None, "experience": None,
                             "skills": ["Python", "SQL"], "description": None}
    saved = await row(job_id)
    assert saved.result == result
    assert saved.raw == AI_REPLY                       # the AI's own answer is kept


async def test_a_job_with_no_title_or_description_is_dropped(client, user):
    job_id = await add_upload(user)
    body = edit(job={"title": " ", "location": "Pune", "experience": None, "skills": [], "description": None})
    assert (await put(client, user, job_id, body)).json()["result"]["job"] is None


async def test_removing_the_job(client, user):
    job_id = await add_upload(user)
    assert (await put(client, user, job_id, edit(job=None))).json()["result"]["job"] is None


async def test_a_bad_email_is_refused(client, user):
    job_id = await add_upload(user)
    r = await put(client, user, job_id, edit(contacts=[contact(email="priya@zoho")]))
    assert r.status_code == 422
    assert r.json()["detail"] == "email 'priya@zoho' doesn't look valid."
    assert (await row(job_id)).result["contacts"][0]["email"] == "priya@zoho.com"     # nothing saved


async def test_a_bad_phone_is_refused(client, user):
    job_id = await add_upload(user)
    r = await put(client, user, job_id, edit(contacts=[contact(phone="12345")]))
    assert r.status_code == 422
    assert r.json()["detail"] == "phone '12345' is not a 10-digit number."


async def test_one_email_on_two_contacts_is_refused(client, user):
    job_id = await add_upload(user)
    body = edit(contacts=[contact("Rahul", "careers@xyz.com"), contact("Priya", "Careers@XYZ.com ")])
    r = await put(client, user, job_id, body)
    assert r.status_code == 422
    assert r.json()["detail"] == ("careers@xyz.com is on 2 contacts (Rahul, Priya): "
                                  "one email can belong to one contact only.")


async def test_one_phone_on_two_contacts_is_refused(client, user):
    job_id = await add_upload(user)
    body = edit(contacts=[contact("Rahul", None, "+91 98765 43210"), contact(None, "hr@xyz.com", "09876543210")])
    r = await put(client, user, job_id, body)
    assert r.status_code == 422
    assert r.json()["detail"] == ("9876543210 is on 2 contacts (Rahul, no name): "
                                  "one phone can belong to one contact only.")


async def test_every_problem_is_told_at_once(client, user):
    job_id = await add_upload(user)
    body = edit(contacts=[contact("A", "bad"), contact("B", "x@y.com"), contact("C", "x@y.com")])
    detail = (await put(client, user, job_id, body)).json()["detail"]
    assert detail == ("email 'bad' doesn't look valid; "
                      "x@y.com is on 2 contacts (B, C): one email can belong to one contact only.")


async def test_sizes_are_checked(client, user):
    job_id = await add_upload(user)
    assert (await put(client, user, job_id, edit(contacts=[contact(name="x" * 101)]))).status_code == 422
    assert (await put(client, user, job_id, edit(company="x" * 151))).status_code == 422
    many = [contact(f"HR {n}", f"hr{n}@zoho.com") for n in range(21)]
    assert (await put(client, user, job_id, edit(contacts=many))).status_code == 422


async def test_fixes_only_while_ready_to_check(client, user):
    for status in ("queued", "processing", "failed", "submitted", "approved", "rejected", "discarded"):
        job_id = await add_upload(user, status=status)
        r = await put(client, user, job_id, edit())
        assert r.status_code == 409, status
        assert r.json()["detail"] == f"Upload #{job_id} is {status}, so it can't be changed."


async def test_an_admin_can_fix_while_reviewing(client, user, admin):
    job_id = await add_upload(user, status="submitted")
    r = await put(client, admin, job_id, edit(company="Zoho Corp"))
    assert r.status_code == 200 and r.json()["result"]["company"] == "Zoho Corp"
    approved = await add_upload(user, status="approved")
    assert (await put(client, admin, approved, edit())).status_code == 409


async def test_nobody_else_can_fix_it(client, user, other_user):
    job_id = await add_upload(user)
    assert (await put(client, other_user, job_id, edit(company="Hacked"))).status_code == 404
    assert (await row(job_id)).result["company"] == "Zoho"


async def test_signed_in_only(client, user):
    job_id = await add_upload(user)
    assert (await client.put(f"/extractions/{job_id}/result", json=edit())).status_code == 403
    assert (await client.post(f"/extractions/{job_id}/submit")).status_code == 403
    assert (await client.post(f"/extractions/{job_id}/discard")).status_code == 403


# ---------------------------------------------------------------- sending it for review
async def test_submit_sends_it_to_an_admin(client, user):
    job_id = await add_upload(user)
    r = await post(client, user, job_id, "submit")
    assert r.status_code == 200
    assert r.json()["status"] == "submitted" and r.json()["submitted_at"]
    assert (await post(client, user, job_id, "submit")).status_code == 409         # only once
    assert (await put(client, user, job_id, edit())).status_code == 409            # and no more fixes


async def test_submit_needs_something_to_save(client, user):
    job_id = await add_upload(user)
    await put(client, user, job_id, edit(contacts=[contact(email=None, phone="9876543210")], company=None,
                                         job={"title": "Developer", "location": None, "experience": None,
                                              "skills": [], "description": None}))
    r = await post(client, user, job_id, "submit")
    assert r.status_code == 400
    assert r.json()["detail"].startswith("Nothing to save yet")
    assert (await row(job_id)).status == "done"


async def test_an_hr_needs_a_name_too(client, user):
    job_id = await add_upload(user)
    await put(client, user, job_id, edit(contacts=[contact(name=None)], job=None))
    assert (await post(client, user, job_id, "submit")).status_code == 400


async def test_submit_with_only_a_job(client, user):
    job_id = await add_upload(user)
    await put(client, user, job_id, edit(contacts=[], job={"title": "Developer", "location": None,
                                                         "experience": None, "skills": [], "description": None}))
    assert (await post(client, user, job_id, "submit")).status_code == 200


async def test_submit_with_only_an_hr(client, user):
    job_id = await add_upload(user)
    await put(client, user, job_id, edit(company=None, job=None))
    assert (await post(client, user, job_id, "submit")).status_code == 200


async def test_only_the_uploader_submits(client, user, other_user, admin):
    job_id = await add_upload(user)
    assert (await post(client, other_user, job_id, "submit")).status_code == 404
    r = await post(client, admin, job_id, "submit")
    assert r.status_code == 403
    assert (await row(job_id)).status == "done"


async def test_an_admin_submits_their_own(client, admin):
    job_id = await add_upload(admin)
    assert (await post(client, admin, job_id, "submit")).json()["status"] == "submitted"


# ---------------------------------------------------------------- discarding it
async def test_discard_then_upload_it_again(client, user):
    job_id = await add_upload(user, file_hash=extraction_service.fingerprint([POST.encode()]))
    blocked = await client.post("/extractions", headers=headers_for(user), data={"text": POST})
    assert blocked.status_code == 409                                              # a repeat, until...
    r = await post(client, user, job_id, "discard")
    assert r.status_code == 200 and r.json()["status"] == "discarded"
    assert (await post(client, user, job_id, "discard")).status_code == 409
    again = await client.post("/extractions", headers=headers_for(user), data={"text": POST})
    assert again.status_code == 201


async def test_discard_only_while_ready_to_check(client, user):
    for status in ("queued", "submitted", "approved", "failed"):
        job_id = await add_upload(user, status=status)
        r = await post(client, user, job_id, "discard")
        assert r.status_code == 409, status
        assert r.json()["detail"] == f"Upload #{job_id} is {status}, so it can't be discarded."


async def test_only_the_uploader_discards(client, user, other_user, admin):
    job_id = await add_upload(user)
    assert (await post(client, other_user, job_id, "discard")).status_code == 404
    assert (await post(client, admin, job_id, "discard")).status_code == 403
    assert (await row(job_id)).status == "done"


# ---------------------------------------------------------------- admins: preview, approve, reject
async def saved_hr(name, email, phone=None):
    async with AsyncSessionLocal() as session:
        hr, _ = await add_fresh_hr_contact(session, SimpleNamespace(name=name, email=email, phone=phone,
                                                                    title="HR", company_name="Zoho"))
        return hr.id


async def saved_job(title, status="approved", days_left=10):
    async with AsyncSessionLocal() as session:
        company_id = await get_or_create_company(session, "Zoho")
        job = Job(company_id=company_id, title=title, status=status,
                  expires_at=datetime.now(timezone.utc) + timedelta(days=days_left))
        session.add(job)
        await session.commit()
        return job.id


async def count(model):
    async with AsyncSessionLocal() as session:
        return await session.scalar(select(func.count()).select_from(model))


async def preview_of(client, admin, job_id):
    r = await client.get(f"/extractions/{job_id}/preview", headers=headers_for(admin))
    assert r.status_code == 200
    return r.json()


async def submitted(client, user, body=None):
    """An upload its uploader fixed (optional) and sent for review."""
    job_id = await add_upload(user)
    if body is not None:
        assert (await put(client, user, job_id, body)).status_code == 200
    assert (await post(client, user, job_id, "submit")).status_code == 200
    return job_id


async def test_preview_suggests_a_saved_company_with_a_similar_spelling(client, user, admin):
    r = await client.post("/jobs", headers=headers_for(admin), json={"company_name": "Zoho", "title": "QA Engineer"})
    assert r.status_code == 201                                     # saves the company "Zoho"
    p = await preview_of(client, admin, await submitted(client, user, edit(company="Zohoo")))
    assert p["company_id"] is None                                  # not the same name, so a new company
    assert [(s["name"], s["similarity"]) for s in p["did_you_mean"]] == [("Zoho", 0.571)]


async def test_preview_of_all_new(client, user, admin):
    job_id = await submitted(client, user)
    assert await preview_of(client, admin, job_id) == {
        "company": "Zoho", "company_id": None, "did_you_mean": [],
        "contacts": [{"name": "Priya Sharma", "email": "priya@zoho.com", "phone": "9876543210",
                      "will_save": True, "merges_into": None, "merges_into_name": None,
                      "merges_into_company": None}],
        "job": {"title": "Python Developer", "will_save": True, "similar_job_id": None}}


async def test_preview_finds_what_is_already_saved(client, user, admin):
    by_email = await saved_hr("Priya", "priya@zoho.com")
    by_phone = await saved_hr("Ravi", "ravi@zoho.com", "9123456789")
    similar = await saved_job("python developer")                       # any case
    job_id = await submitted(client, user, edit(contacts=[contact(), contact("Ravi K", "ravi.k@zoho.com", "9123456789")],
                                                company="Zoho Pvt Ltd",
                                                job={"title": "Python Developer", "location": None,
                                                     "experience": None, "skills": [], "description": None}))
    found = await preview_of(client, admin, job_id)
    assert found["company_id"] is not None                                 # "Zoho Pvt Ltd" is the saved "Zoho"
    assert [c["merges_into"] for c in found["contacts"]] == [by_email, by_phone]
    # Who they merge into, so the admin can see a wrong match (same phone, different person)
    assert [(c["merges_into_name"], c["merges_into_company"]) for c in found["contacts"]] == [("Priya", "Zoho"), ("Ravi", "Zoho")]
    assert found["job"]["similar_job_id"] == similar


async def test_closed_and_rejected_jobs_are_not_similar(client, user, admin):
    await saved_job("Python Developer", days_left=-1)                     # past its 30 days
    await saved_job("Python Developer", status="rejected")
    job_id = await submitted(client, user)
    assert (await preview_of(client, admin, job_id))["job"]["similar_job_id"] is None


async def test_preview_says_what_wont_be_saved(client, user, admin):
    job_id = await add_upload(user)
    await put(client, user, job_id, edit(contacts=[contact(), contact("Ravi", None, "9123456789")], company=None,
                                         job={"title": "Developer", "location": None, "experience": None,
                                              "skills": [], "description": None}))
    found = await preview_of(client, admin, job_id)
    assert [c["will_save"] for c in found["contacts"]] == [True, False]
    assert found["job"] == {"title": "Developer", "will_save": False, "similar_job_id": None}


async def test_preview_is_for_admins(client, user, admin):
    job_id = await submitted(client, user)
    assert (await client.get(f"/extractions/{job_id}/preview", headers=headers_for(user))).status_code == 403
    assert (await client.get("/extractions/999999/preview", headers=headers_for(admin))).status_code == 404
    waiting = await add_upload(user, status="queued", raw=None, result=None, warnings=None)
    assert (await client.get(f"/extractions/{waiting}/preview", headers=headers_for(admin))).status_code == 409


async def test_approve_saves_the_hr_company_and_job(client, user, admin):
    job_id = await submitted(client, user, edit(contacts=[contact(phone="+91 98765 43210")],
                                                job={"title": "Python Developer", "location": "Pune",
                                                     "experience": "2-4 years", "skills": ["Python", "SQL"],
                                                     "description": "Build APIs."}))
    r = await post(client, admin, job_id, "approve")
    assert r.status_code == 200
    body = r.json()
    assert body["new_contacts"] == 1 and body["merged_contacts"] == 0
    assert body["upload"]["status"] == "approved"
    async with AsyncSessionLocal() as session:
        hr = await session.scalar(select(HRContactsV2).where(HRContactsV2.email == "priya@zoho.com"))
        job = await session.get(Job, body["job_id"])
        links = (await session.execute(select(JobContact.contact_id).where(JobContact.job_id == job.id))).scalars().all()
        upload = await session.get(ExtractionJob, job_id)
    assert (hr.name, hr.title, hr.phone) == ("Priya Sharma", "HR", "9876543210")
    assert hr.company == "Zoho" and hr.company_id == job.company_id
    assert (job.title, job.location, job.experience) == ("Python Developer", "Pune", "2-4 years")
    assert job.description == "Build APIs.\n\nSkills: Python, SQL"
    assert job.status == "approved" and job.expires_at and job.submitted_by == user.id and job.reviewed_by == admin.id
    assert links == [hr.id]
    assert (upload.job_id, upload.reviewed_by) == (job.id, admin.id) and upload.reviewed_at


async def test_approve_merges_into_a_saved_hr(client, user, admin):
    old = await saved_hr("Ravi", "ravi@zoho.com", "9876543210")          # the same phone as the upload's HR
    job_id = await submitted(client, user)
    before = await count(HRContactsV2)
    body = (await post(client, admin, job_id, "approve")).json()
    assert body["new_contacts"] == 0 and body["merged_contacts"] == 1
    assert await count(HRContactsV2) == before
    async with AsyncSessionLocal() as session:
        emails = (await session.execute(select(HRContactEmail.email).where(HRContactEmail.contact_id == old))).scalars().all()
    assert sorted(emails) == ["priya@zoho.com", "ravi@zoho.com"]         # the new email is added to Ravi


async def test_two_hrs_merging_into_one_are_linked_once(client, user, admin):
    old = await saved_hr("Ravi", "ravi@zoho.com", "9123456789")
    job_id = await submitted(client, user, edit(contacts=[contact("Ravi", "ravi@zoho.com"),
                                                          contact("R K", "rk@zoho.com", "9123456789")],
                                                job={"title": "Developer", "location": None, "experience": None,
                                                     "skills": [], "description": None}))
    body = (await post(client, admin, job_id, "approve")).json()
    assert body["merged_contacts"] == 2
    async with AsyncSessionLocal() as session:
        links = (await session.execute(select(JobContact.contact_id).where(JobContact.job_id == body["job_id"]))).scalars().all()
    assert links == [old]


async def test_only_hrs_with_an_email_are_saved(client, user, admin):
    job_id = await submitted(client, user, edit(contacts=[contact(), contact("Ravi", None, "9123456789")], job=None))
    before = await count(HRContactsV2)
    body = (await post(client, admin, job_id, "approve")).json()
    assert body["new_contacts"] == 1 and body["job_id"] is None
    assert await count(HRContactsV2) == before + 1
    assert await count(Job) == 0


async def test_approve_is_all_or_nothing(client, user, admin):
    """The HR is saved first; when the job then fails, the HR is rolled back too."""
    job_id = await submitted(client, user, edit(company="...", job={"title": "Developer", "location": None,
                                                                    "experience": None, "skills": [], "description": None}))
    r = await post(client, admin, job_id, "approve")
    assert r.status_code == 422 and r.json()["detail"] == "Enter the company name."
    assert await count(HRContactsV2) == 0 and await count(Job) == 0
    assert (await row(job_id)).status == "submitted"


async def test_approve_only_once(client, user, admin):
    job_id = await submitted(client, user)
    assert (await post(client, admin, job_id, "approve")).status_code == 200
    r = await post(client, admin, job_id, "approve")
    assert r.status_code == 409 and r.json()["detail"] == f"Upload #{job_id} is approved, so it can't be approved."
    assert await count(Job) == 1


async def test_approve_needs_it_sent_unless_its_mine(client, user, admin):
    theirs = await add_upload(user)                                       # done, not sent
    assert (await post(client, admin, theirs, "approve")).status_code == 409
    mine = await add_upload(admin)
    assert (await post(client, admin, mine, "approve")).json()["upload"]["status"] == "approved"


async def test_approve_with_nothing_to_save(client, admin):
    job_id = await add_upload(admin, result={"company": None, "contacts": [], "job": None})
    assert (await post(client, admin, job_id, "approve")).status_code == 400


async def test_approve_and_reject_are_for_admins(client, user):
    job_id = await submitted(client, user)
    assert (await post(client, user, job_id, "approve")).status_code == 403
    r = await client.post(f"/extractions/{job_id}/reject", headers=headers_for(user), json={"reason": "no"})
    assert r.status_code == 403
    assert (await row(job_id)).status == "submitted"


async def test_reject_with_a_reason(client, user, admin):
    job_id = await submitted(client, user)
    reject = f"/extractions/{job_id}/reject"
    assert (await client.post(reject, headers=headers_for(admin), json={"reason": "x"})).status_code == 422
    r = await client.post(reject, headers=headers_for(admin), json={"reason": "Not a job post"})
    assert r.status_code == 200
    assert r.json()["status"] == "rejected" and r.json()["reject_reason"] == "Not a job post"
    saved = await row(job_id)
    assert saved.reviewed_by == admin.id and saved.reviewed_at
    again = await client.post(reject, headers=headers_for(admin), json={"reason": "Not a job post"})
    assert again.status_code == 409                                       # final
    assert await count(HRContactsV2) == 0


async def test_reject_only_what_was_sent(client, user, admin):
    job_id = await add_upload(user)
    r = await client.post(f"/extractions/{job_id}/reject", headers=headers_for(admin), json={"reason": "Not a job"})
    assert r.status_code == 409
