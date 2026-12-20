"""
JD vectors for the laptop worker (Step 19): which jobs need one, and when a
vector the worker sends back is saved, and which saved jobs count as similar.
"""
from app.ai.embeddings import DIMENSIONS, MODEL_TAG, job_text
from app.database.database import AsyncSessionLocal
from app.models.models import Job
from app.services.embedding_service import similar_jobs
from tests.helpers import headers_for
from tests.test_jobs import JOB, add_job
from tests.test_worker import as_worker, make_worker

VECTOR = [0.5] * DIMENSIONS
TEXT = job_text(JOB["title"], JOB["description"])     # what the server embeds for a JOB


async def saved(job_id):
    """The job's vector and model tag, as stored in the database."""
    async with AsyncSessionLocal() as session:
        job = await session.get(Job, job_id)
        return job.embedding, job.embedding_model


async def send(client, token, job_id, text=TEXT, model=MODEL_TAG, vector=VECTOR):
    """The worker sends back one vector."""
    return await client.post("/worker/embeddings", headers=as_worker(token), json={
        "items": [{"job_id": job_id, "text": text, "model": model, "embedding": vector}]})


async def test_the_todo_lists_jobs_without_a_vector_with_the_text_to_embed(client, admin):
    token = await make_worker()
    job = await add_job(client, admin)
    r = await client.get("/worker/embeddings/todo", headers=as_worker(token))
    assert r.status_code == 200 and r.json() == [{"job_id": job["id"], "text": TEXT}]


async def test_a_vector_for_the_current_text_is_saved_and_leaves_the_todo(client, admin):
    token = await make_worker()
    job = await add_job(client, admin)
    assert (await send(client, token, job["id"])).json() == {"saved": 1}
    vector, model = await saved(job["id"])
    assert list(vector) == VECTOR and model == MODEL_TAG
    assert (await client.get("/worker/embeddings/todo", headers=as_worker(token))).json() == []


async def test_a_vector_for_old_text_or_another_model_is_not_saved(client, admin):
    token = await make_worker()
    job = await add_job(client, admin)
    assert (await send(client, token, job["id"], text="Python Developer (before an edit)")).json() == {"saved": 0}
    assert (await send(client, token, job["id"], model="some-other-model/search_query")).json() == {"saved": 0}
    assert await saved(job["id"]) == (None, None)


async def test_a_vector_must_have_exactly_768_numbers(client, admin):
    token = await make_worker()
    job = await add_job(client, admin)
    assert (await send(client, token, job["id"], vector=[0.5] * 767)).status_code == 422
    assert await saved(job["id"]) == (None, None)


async def test_a_users_login_does_not_open_the_vector_routes(client, user, admin):
    for who in (user, admin):
        r = await client.get("/worker/embeddings/todo", headers=headers_for(who))
        assert r.status_code == 401 and r.json()["detail"] == "Not a valid worker token."


async def test_editing_the_title_or_jd_clears_the_vector_but_other_edits_keep_it(client, admin):
    token = await make_worker()
    job = await add_job(client, admin)
    await send(client, token, job["id"])
    url = f"/jobs/{job['id']}"
    await client.put(url, headers=headers_for(admin), json={**JOB, "location": "Pune"})
    assert (await saved(job["id"]))[1] == MODEL_TAG          # location isn't in the embedded text
    await client.put(url, headers=headers_for(admin), json={**JOB, "location": "Pune", "title": "Senior Python Developer"})
    assert await saved(job["id"]) == (None, None)            # the next todo round makes a new one


def vector(*start):
    """A 768-number vector that starts with the given numbers, the rest zeros."""
    return list(start) + [0.0] * (DIMENSIONS - len(start))


async def set_vector(job_id, numbers):
    async with AsyncSessionLocal() as session:
        job = await session.get(Job, job_id)
        job.embedding, job.embedding_model = numbers, MODEL_TAG
        await session.commit()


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