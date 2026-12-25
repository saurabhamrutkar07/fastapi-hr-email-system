"""
JD vectors (Step 19; made on the server with Voyage since Step 20 t8): editing a job
clears its vector only when the embedded text changes, and which saved jobs count as similar.
"""
from app.ai.embeddings import DIMENSIONS, MODEL_TAG
from app.database.database import AsyncSessionLocal
from app.models.models import Job
from app.services.embedding_service import similar_jobs
from tests.helpers import headers_for
from tests.test_jobs import JOB, add_job

VECTOR = [0.5] * DIMENSIONS


async def saved(job_id):
    """The job's vector and model tag, as stored in the database."""
    async with AsyncSessionLocal() as session:
        job = await session.get(Job, job_id)
        return job.embedding, job.embedding_model


def vector(*start):
    """A DIMENSIONS-number vector that starts with the given numbers, the rest zeros."""
    return list(start) + [0.0] * (DIMENSIONS - len(start))


async def set_vector(job_id, numbers):
    async with AsyncSessionLocal() as session:
        job = await session.get(Job, job_id)
        job.embedding, job.embedding_model = numbers, MODEL_TAG
        await session.commit()


async def test_editing_the_title_or_jd_clears_the_vector_but_other_edits_keep_it(client, admin):
    job = await add_job(client, admin)
    await set_vector(job["id"], VECTOR)
    url = f"/jobs/{job['id']}"
    await client.put(url, headers=headers_for(admin), json={**JOB, "location": "Pune"})
    assert (await saved(job["id"]))[1] == MODEL_TAG          # location isn't in the embedded text
    await client.put(url, headers=headers_for(admin), json={**JOB, "location": "Pune", "title": "Senior Python Developer"})
    assert await saved(job["id"]) == (None, None)            # embed_missing makes a new one


async def test_similar_jobs_are_at_the_same_company_closest_first(client, user, admin):
    base = await add_job(client, admin)
    near = await add_job(client, admin, title="Python Backend Developer")
    far = await add_job(client, admin, title="Office Manager")
    rejected = await add_job(client, user, title="Python Developer (again)")
    await client.post(f"/jobs/{rejected['id']}/reject", headers=headers_for(admin), json={"reason": "Duplicate post"})
    elsewhere = await add_job(client, admin, company_name="Infosys")
    for job, numbers in [(base, vector(1)), (near, vector(0.9, 0.1)), (far, vector(0, 1)),
                         (rejected, vector(1)), (elsewhere, vector(1))]:
        await set_vector(job["id"], numbers)

    async with AsyncSessionLocal() as session:
        found = await similar_jobs(session, base["id"])
    assert [(f["job_id"], f["similarity"]) for f in found] == [(near["id"], 0.994), (far["id"], 0.0)]


async def test_a_job_without_a_vector_has_no_similar_jobs_yet(client, admin):
    job = await add_job(client, admin)
    async with AsyncSessionLocal() as session:
        assert await similar_jobs(session, job["id"]) == []


async def test_the_similar_route_is_for_admins_only(client, user, admin):
    # do jobs, same company (JOB = Zoho), dono ko ek vector do
    base = await add_job(client, admin)
    near = await add_job(client, admin, title="Python Backend Developer")
    await set_vector(base["id"], vector(1))
    await set_vector(near["id"], vector(0.9, 0.1))

    url = f"/jobs/{base['id']}/similar"

    # admin: 200, aur list mein `near` hai, score ke saath
    r = await client.get(url, headers=headers_for(admin))
    assert r.status_code == 200
    assert [(s["job_id"], s["title"], s["similarity"]) for s in r.json()] == [(near["id"], "Python Backend Developer", 0.994)]

    # user: login sahi hai, par admin nahi
    r = await client.get(url, headers=headers_for(user))
    assert r.status_code == 403