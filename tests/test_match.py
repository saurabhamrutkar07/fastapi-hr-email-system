"""
GET /jobs/{id}/match (Step 20 t5): how well my active resume fits a job, from skills.
No vectors and no worker needed: the resume's text comes from its chunks.
Resumes are made-up PDFs (example.com data only).
"""
from tests.helpers import headers_for
from tests.test_chunks import tiny_pdf, upload_resume
from tests.test_jobs import add_job

BACKEND_JD = "Requirements\nPython, FastAPI, PostgreSQL and Docker.\n\nNice to have\nRedis and RAG."
ANDROID_JD = "Requirements\nKotlin, Android and Jetpack Compose."
ANDROID_RESUME = tiny_pdf(["Ravi Test", "ravi.test@example.com", "SKILLS", "Kotlin, Android, Jetpack Compose"])


async def match(client, who, job_id):
    return await client.get(f"/jobs/{job_id}/match", headers=headers_for(who))


async def test_my_resume_is_matched_against_the_jds_skills(client, admin, user):
    await upload_resume(client, user)                            # SKILLS: Python, FastAPI, PostgreSQL
    job = await add_job(client, admin, description=BACKEND_JD)
    r = await match(client, user, job["id"])
    assert r.status_code == 200, r.text
    assert r.json() == {"level": "strong", "matched": ["FastAPI", "PostgreSQL", "Python"], "missing": ["Docker"],
                        "wanted": 4, "bonus_matched": [], "bonus_missing": ["RAG", "Redis"]}


async def test_each_person_is_matched_with_their_own_resume(client, admin, user, other_user):
    await upload_resume(client, user)
    await upload_resume(client, other_user, pdf=ANDROID_RESUME)
    job = await add_job(client, admin, title="Android Developer", description=ANDROID_JD)
    assert (await match(client, user, job["id"])).json()["level"] == "weak"
    assert (await match(client, other_user, job["id"])).json()["level"] == "strong"


async def test_without_a_resume_i_am_told_to_upload_one_never_shown_someone_elses(client, admin, user, other_user):
    await upload_resume(client, other_user, pdf=ANDROID_RESUME)  # someone else has a resume; I don't
    job = await add_job(client, admin, title="Android Developer", description=ANDROID_JD)
    r = await match(client, user, job["id"])
    assert r.status_code == 400
    assert "Upload a resume first" in r.json()["detail"]


async def test_a_jd_with_too_few_skills_has_no_level(client, admin, user):
    await upload_resume(client, user)
    job = await add_job(client, admin, title="Backend Developer", description="Python")
    assert (await match(client, user, job["id"])).json()["level"] == "unknown"


async def test_someone_elses_pending_job_is_not_found(client, user, other_user):
    await upload_resume(client, user)
    pending = await add_job(client, other_user, title="Data Engineer")   # waits for an admin
    assert (await match(client, user, pending["id"])).status_code == 404


async def test_signed_out_people_get_nothing(client):
    assert (await client.get("/jobs/1/match")).status_code == 403
