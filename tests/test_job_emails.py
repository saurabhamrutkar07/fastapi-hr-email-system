"""
Emailing a job's company HRs (15.5): HR counts on jobs, job_id on sent
emails, the job_* template variables and "Emailed 2 of 3 HRs".

The rules checked here:
- hr_count is the number of contacts at the job's company (same company
  however it is spelled); everyone may see the number, never the emails.
- A send or preview with job_id needs a job the sender can see that is still
  open; otherwise nothing is sent (404 if they can't see it, 409 if closed).
- Each email sent for a job remembers its job_id; deleting the job later
  keeps the emails.
- emailed_count counts the viewer's own successful emails for that job,
  each HR once.
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from app.database.database import engine
from tests.helpers import headers_for
from tests.test_send import send_body, set_up_sender


# ---------------------------------------------------------------- helpers
async def add_contact(client, who, name, email, company):
    r = await client.post("/hr-contacts/v2/add", headers=headers_for(who),
                          json={"name": name, "email": email, "company_name": company})
    assert r.status_code == 201, r.text
    return r.json()["contact_id"]


async def add_job(client, who, company="Acme", title="Python Developer", **extra):
    r = await client.post("/jobs", headers=headers_for(who), json={"company_name": company, "title": title, **extra})
    assert r.status_code == 201, r.text
    return r.json()


async def get_job(client, who, job_id):
    r = await client.get(f"/jobs/{job_id}", headers=headers_for(who))
    assert r.status_code == 200, r.text
    return r.json()


async def sql(query, **params):
    async with engine.begin() as conn:
        result = await conn.execute(text(query), params)
        return result.all() if result.returns_rows else None


async def job_template(client, ready):
    """A template that uses every job variable."""
    r = await client.post("/email-template/", headers=ready["h"], json={
        "name": "For a job", "subject": "{{ job_title }} at {{ company_name }}",
        "content": "Hi {{ hr_name }}, the {{ job_title }} role in [{{ job_location }}] for [{{ job_experience }}]."
                   "{% if job_title %} JOB{% else %} NOJOB{% endif %}"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def preview_body(ready, template_id, key="ok1", **extra):
    return {"contact_id": ready["contacts"][key], "template_id": template_id,
            "sender_profile_id": ready["profile_id"], **extra}


# ---------------------------------------------------------------- hr_count
async def test_hr_count_counts_one_company_however_it_is_spelled(client, user, admin):
    await add_contact(client, admin, "Priya Sharma", "priya@zoho.com", "Zoho")
    await add_contact(client, admin, "Rahul Verma", "rahul@zoho.com", "ZOHO Pvt. Ltd.")
    await add_contact(client, admin, "Amit Shah", "amit@tcs.com", "TCS")
    await add_contact(client, admin, "No Company", "nobody@example.com", None)

    zoho = await add_job(client, admin, "zoho")
    infosys = await add_job(client, admin, "Infosys", "QA Engineer")
    assert zoho["hr_count"] == 2 and infosys["hr_count"] == 0

    # The same numbers in the list and the single job, for a normal user too
    listed = {j["title"]: j["hr_count"] for j in (await client.get("/jobs", headers=headers_for(user))).json()}
    assert listed == {"Python Developer": 2, "QA Engineer": 0}
    assert (await get_job(client, user, zoho["id"]))["hr_count"] == 2


async def test_hr_count_follows_contacts_that_move_or_are_deleted(client, user, admin):
    priya = await add_contact(client, admin, "Priya Sharma", "priya@zoho.com", "Zoho")
    rahul = await add_contact(client, admin, "Rahul Verma", "rahul@zoho.com", "Zoho")
    job = await add_job(client, admin, "Zoho")
    assert job["hr_count"] == 2

    await client.put(f"/hr-contacts/v2/{priya}", headers=headers_for(admin),
                     json={"name": "Priya Sharma", "email": "priya@zoho.com", "company_name": "TCS"})
    assert (await get_job(client, user, job["id"]))["hr_count"] == 1          # she moved to TCS

    await client.delete(f"/hr-contacts/v2/{rahul}", headers=headers_for(admin))
    assert (await get_job(client, user, job["id"]))["hr_count"] == 0          # he was deleted


async def test_job_replies_never_carry_hr_emails_or_phones(client, user, admin):
    await client.post("/hr-contacts/v2/add", headers=headers_for(admin), json={
        "name": "Priya Sharma", "email": "priya@zoho.com", "company_name": "Zoho", "contact_number": "9876500077"})
    job = await add_job(client, admin, "Zoho")
    replies = [(await client.get("/jobs", headers=headers_for(user))).text,
               (await client.get(f"/jobs/{job['id']}", headers=headers_for(user))).text]
    for reply in replies:
        assert "priya@zoho.com" not in reply and "9876500077" not in reply
        assert '"hr_count":1' in reply.replace(" ", "")


# ---------------------------------------------------------------- send with job_id
async def test_each_email_sent_for_a_job_remembers_it(client, user, admin):
    ready = await set_up_sender(client, user)
    job = await add_job(client, admin)
    r = await client.post("/email/send", headers=ready["h"], json={**send_body(ready, "ok1", "ok2"), "job_id": job["id"]})
    assert r.status_code == 202, r.text
    assert "priya@zoho.com" not in r.text                                     # still masked
    await client.post("/email/send", headers=ready["h"], json=send_body(ready, "ok1"))   # no job

    rows = await sql("SELECT recipient_email, job_id FROM email_transactions ORDER BY id")
    assert rows == [("priya@zoho.com", job["id"]), ("rahul@tcs.com", job["id"]), ("priya@zoho.com", None)]


async def test_a_job_can_be_emailed_to_hrs_at_other_companies(client, user, admin):
    ready = await set_up_sender(client, user)                                  # contacts are at "Acme"
    job = await add_job(client, admin, "Zoho")                                 # a recruiter may hire for Zoho
    r = await client.post("/email/send", headers=ready["h"], json={**send_body(ready, "ok1"), "job_id": job["id"]})
    assert r.status_code == 202


async def test_no_email_goes_out_for_a_job_that_is_not_open(client, user, other_user, admin, fakes):
    ready = await set_up_sender(client, user)
    closed = await add_job(client, admin, title="Closed")
    await client.post(f"/jobs/{closed['id']}/close", headers=headers_for(admin))
    expired = await add_job(client, admin, title="Expired")
    await sql("UPDATE jobs SET expires_at = :t WHERE id = :id",
              t=datetime.now(timezone.utc) - timedelta(minutes=1), id=expired["id"])
    my_pending = await add_job(client, user, title="Mine, pending")
    my_rejected = await add_job(client, user, title="Mine, rejected")
    await client.post(f"/jobs/{my_rejected['id']}/reject", headers=headers_for(admin), json={"reason": "Not a real job"})
    their_pending = await add_job(client, other_user, title="Theirs, pending")

    cases = [(closed, 409), (expired, 409), (my_pending, 409), (my_rejected, 409),
             (their_pending, 404), ({"id": 999999}, 404)]
    for job, expected in cases:
        r = await client.post("/email/send", headers=ready["h"], json={**send_body(ready, "ok1", "ok2"), "job_id": job["id"]})
        assert r.status_code == expected, (job.get("title"), r.status_code, r.text)

    # Every refusal happened before anything was sent or saved
    assert fakes.sent == []
    assert await sql("SELECT count(*) FROM email_transactions") == [(0,)]


async def test_a_bad_job_id_is_refused(client, user):
    ready = await set_up_sender(client, user)
    r = await client.post("/email/send", headers=ready["h"], json={**send_body(ready, "ok1"), "job_id": "abc"})
    assert r.status_code == 422


async def test_deleting_a_job_keeps_the_emails_sent_for_it(client, user, admin):
    ready = await set_up_sender(client, user)
    job = await add_job(client, admin)
    await client.post("/email/send", headers=ready["h"], json={**send_body(ready, "ok1"), "job_id": job["id"]})
    assert (await client.delete(f"/jobs/{job['id']}", headers=headers_for(admin))).status_code == 204

    assert await sql("SELECT job_id FROM email_transactions") == [(None,)]     # SET NULL, not deleted
    history = (await client.get("/email/history", headers=ready["h"])).json()
    assert history["total"] == 1


# ---------------------------------------------------------------- template variables
async def test_preview_and_send_fill_in_the_job(client, user, admin, fakes):
    ready = await set_up_sender(client, user)
    template_id = await job_template(client, ready)
    job = await add_job(client, admin, "Zoho", location="Chennai", experience="2-4 years")

    p = (await client.post("/email/preview", headers=ready["h"],
                           json=preview_body(ready, template_id, job_id=job["id"]))).json()
    assert p["subject"] == "Python Developer at Acme"                          # company_name is the HR's company
    assert "the Python Developer role in [Chennai] for [2-4 years]. JOB" in p["body"]

    r = await client.post("/email/send", headers=ready["h"], json={
        "contact_ids": [ready["contacts"]["ok1"], ready["contacts"]["ok2"]], "template_id": template_id,
        "sender_profile_id": ready["profile_id"], "job_id": job["id"]})
    assert r.status_code == 202
    assert [m["subject"] for m in fakes.sent] == ["Python Developer at Acme"] * 2
    assert all("role in [Chennai]" in m["body"] for m in fakes.sent)


async def test_without_a_job_the_job_variables_are_empty(client, user):
    ready = await set_up_sender(client, user)
    template_id = await job_template(client, ready)
    p = (await client.post("/email/preview", headers=ready["h"], json=preview_body(ready, template_id))).json()
    assert p["subject"] == " at Acme"
    assert "the  role in [] for []. NOJOB" in p["body"]


async def test_a_job_without_location_or_experience_leaves_them_empty(client, user, admin):
    ready = await set_up_sender(client, user)
    template_id = await job_template(client, ready)
    job = await add_job(client, admin)                                         # only company + title
    p = (await client.post("/email/preview", headers=ready["h"],
                           json=preview_body(ready, template_id, job_id=job["id"]))).json()
    assert "role in [] for []" in p["body"] and "None" not in p["body"]


async def test_preview_refuses_a_job_that_is_closed_or_not_visible(client, user, other_user, admin):
    ready = await set_up_sender(client, user)
    template_id = await job_template(client, ready)
    closed = await add_job(client, admin)
    await client.post(f"/jobs/{closed['id']}/close", headers=headers_for(admin))
    theirs = await add_job(client, other_user)

    r = await client.post("/email/preview", headers=ready["h"], json=preview_body(ready, template_id, job_id=closed["id"]))
    assert r.status_code == 409
    r = await client.post("/email/preview", headers=ready["h"], json=preview_body(ready, template_id, job_id=theirs["id"]))
    assert r.status_code == 404


async def test_the_template_editor_preview_shows_sample_job_values(client, user):
    r = await client.post("/email-template/preview", headers=headers_for(user), json={
        "subject": "{{ job_title }}", "content": "{{ job_location }} / {{ job_experience }}"})
    assert r.status_code == 200
    assert r.json()["subject"] == "Python Developer"
    assert "Chennai / 2-4 years" in r.json()["body"]


# ---------------------------------------------------------------- emailed_count
async def test_emailed_count_counts_each_hr_once_and_only_delivered_emails(client, user, admin):
    ready = await set_up_sender(client, user)
    job = await add_job(client, admin)
    other_job = await add_job(client, admin, title="Another job")
    assert job["emailed_count"] == 0

    await client.post("/email/send", headers=ready["h"], json={**send_body(ready, "ok1", "ok2", "bad"), "job_id": job["id"]})
    await client.post("/email/send", headers=ready["h"], json={**send_body(ready, "ok1"), "job_id": job["id"]})        # again
    await client.post("/email/send", headers=ready["h"], json=send_body(ready, "ok2"))                              # no job
    await client.post("/email/send", headers=ready["h"], json={**send_body(ready, "ok1"), "job_id": other_job["id"]})

    # ok1 + ok2: the failed one is not counted, the repeat is counted once
    assert (await get_job(client, user, job["id"]))["emailed_count"] == 2
    assert (await get_job(client, user, other_job["id"]))["emailed_count"] == 1
    listed = {j["title"]: j["emailed_count"] for j in (await client.get("/jobs", headers=ready["h"])).json()}
    assert listed == {"Python Developer": 2, "Another job": 1}


async def test_emailed_count_is_each_persons_own(client, user, other_user, admin):
    ready = await set_up_sender(client, user)
    job = await add_job(client, admin)
    await client.post("/email/send", headers=ready["h"], json={**send_body(ready, "ok1", "ok2"), "job_id": job["id"]})

    assert (await get_job(client, user, job["id"]))["emailed_count"] == 2
    assert (await get_job(client, other_user, job["id"]))["emailed_count"] == 0
    assert (await get_job(client, admin, job["id"]))["emailed_count"] == 0     # admins see their own too


async def test_emailed_count_ignores_capital_letters_in_addresses(client, user, admin):
    job = await add_job(client, admin)
    for request_id, address in [("r1", "Priya@Zoho.com"), ("r2", "priya@zoho.com"), ("r3", "rahul@tcs.com")]:
        await sql("INSERT INTO email_transactions (request_id, recipient_email, status, user_id, job_id) "
                  "VALUES (:r, :a, 'SUCCESS', :u, :j)", r=request_id, a=address, u=user.id, j=job["id"])
    assert (await get_job(client, user, job["id"]))["emailed_count"] == 2


async def test_a_closed_job_still_shows_who_i_emailed(client, user, admin):
    ready = await set_up_sender(client, user)
    job = await add_job(client, admin)
    await client.post("/email/send", headers=ready["h"], json={**send_body(ready, "ok1"), "job_id": job["id"]})
    await client.post(f"/jobs/{job['id']}/close", headers=headers_for(admin))

    [closed] = (await client.get("/jobs", headers=ready["h"], params={"status": "closed"})).json()
    assert closed["emailed_count"] == 1 and closed["hr_count"] == 3


# ---------------------------------------------------------------- the Send page's contact list
async def test_contact_list_gives_each_hr_its_company_id(client, user, admin):
    # The Send page ticks a job's HRs by company_id, so spellings of one company must share it
    await add_contact(client, admin, "Priya Sharma", "priya@zoho.com", "Zoho")
    await add_contact(client, admin, "Rahul Verma", "rahul@zoho.com", "ZOHO Pvt. Ltd.")
    await add_contact(client, admin, "Amit Shah", "amit@tcs.com", "TCS")
    await add_contact(client, admin, "No Company", "nobody@example.com", None)
    job = await add_job(client, admin, "zoho")

    r = await client.get("/hr-contacts/v2/list", headers=headers_for(user))
    assert r.status_code == 200, r.text
    ids = {c["name"]: c["company_id"] for c in r.json()}
    assert ids["Priya Sharma"] == ids["Rahul Verma"] == job["company_id"]
    assert ids["Amit Shah"] not in (None, job["company_id"])
    assert ids["No Company"] is None


# ---------------------------------------------------------------- History names the job
async def test_history_names_the_job_each_email_was_sent_for(client, user, admin):
    ready = await set_up_sender(client, user)
    job = await add_job(client, admin, "Zoho", "Kotlin Wizard")
    await client.post("/email/send", headers=ready["h"], json={**send_body(ready, "ok1"), "job_id": job["id"]})
    await client.post("/email/send", headers=ready["h"], json=send_body(ready, "ok2"))      # no job

    items = (await client.get("/email/history", headers=ready["h"])).json()["items"]
    without, with_job = items                                                              # newest first
    assert (with_job["job_id"], with_job["job_title"], with_job["job_company"]) == (job["id"], "Kotlin Wizard", "Zoho")
    assert (without["job_id"], without["job_title"], without["job_company"]) == (None, None, None)

    # The full email says it too, and so does the admin's view of everyone's emails
    one = (await client.get(f"/email/history/{with_job['request_id']}", headers=ready["h"])).json()
    assert (one["job_title"], one["job_company"]) == ("Kotlin Wizard", "Zoho")
    everyone = (await client.get("/email/history", headers=headers_for(admin))).json()["items"]
    assert [i["job_title"] for i in everyone] == [None, "Kotlin Wizard"]


async def test_history_search_finds_emails_by_job_title(client, user, admin):
    ready = await set_up_sender(client, user)
    job = await add_job(client, admin, "Zoho", "Kotlin Wizard")
    await client.post("/email/send", headers=ready["h"], json={**send_body(ready, "ok1"), "job_id": job["id"]})
    await client.post("/email/send", headers=ready["h"], json=send_body(ready, "ok2"))

    found = (await client.get("/email/history", headers=ready["h"], params={"q": "kotlin"})).json()
    assert found["total"] == 1 and found["items"][0]["job_title"] == "Kotlin Wizard"
    everything = (await client.get("/email/history", headers=ready["h"])).json()
    assert everything["total"] == 2                                                        # outer join: no-job email stays


async def test_history_keeps_a_closed_job_and_forgets_a_deleted_one(client, user, admin):
    ready = await set_up_sender(client, user)
    closed = await add_job(client, admin, "Zoho", "Closed later")
    deleted = await add_job(client, admin, "TCS", "Deleted later")
    for job in (closed, deleted):
        await client.post("/email/send", headers=ready["h"], json={**send_body(ready, "ok1"), "job_id": job["id"]})
    await client.post(f"/jobs/{closed['id']}/close", headers=headers_for(admin))
    await client.delete(f"/jobs/{deleted['id']}", headers=headers_for(admin))

    items = (await client.get("/email/history", headers=ready["h"])).json()["items"]
    assert [(i["job_title"], i["job_company"]) for i in items] == [(None, None), ("Closed later", "Zoho")]


async def test_history_search_by_job_never_shows_someone_elses_emails(client, user, other_user, admin):
    ready = await set_up_sender(client, user)
    job = await add_job(client, admin, "Zoho", "Kotlin Wizard")
    await client.post("/email/send", headers=ready["h"], json={**send_body(ready, "ok1"), "job_id": job["id"]})
    # Someone else's email for the same job
    await sql("INSERT INTO email_transactions (request_id, user_id, recipient_email, status, job_id, created_at) "
              "VALUES ('other-1', :u, 'hr@zoho.com', 'SUCCESS', :j, now())", u=other_user.id, j=job["id"])

    mine = (await client.get("/email/history", headers=ready["h"], params={"q": "kotlin"})).json()
    assert mine["total"] == 1 and mine["items"][0]["request_id"] != "other-1"
    theirs = (await client.get("/email/history", headers=headers_for(other_user), params={"q": "kotlin"})).json()
    assert [i["request_id"] for i in theirs["items"]] == ["other-1"]
    assert (await client.get("/email/history/other-1", headers=ready["h"])).status_code == 404
    everyone = (await client.get("/email/history", headers=headers_for(admin), params={"q": "kotlin"})).json()
    assert everyone["total"] == 2                                                          # admins see both
