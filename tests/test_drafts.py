"""
AI email drafts (Step 20 t4): asking for a draft and reading it back.
Vectors are set by hand (tests/test_retrieval.py), so no Ollama is needed.
"""
from app.database.database import AsyncSessionLocal
from app.models.models import EmailDraft
from tests.helpers import headers_for
from tests.test_jobs import add_job
from tests.test_retrieval import set_job_vector, setup


async def ask(client, who, job_id):
    return await client.post("/drafts", headers=headers_for(who), json={"job_id": job_id})


async def test_asking_queues_a_draft_that_its_owner_can_read(client, admin, user):
    job_id, _, _ = await setup(client, admin, user)
    r = await ask(client, user, job_id)
    assert r.status_code == 202, r.text
    draft = r.json()
    assert (draft["job_id"], draft["status"], draft["body"], draft["problems"]) == (job_id, "queued", None, [])

    r = await client.get(f"/drafts/{draft['id']}", headers=headers_for(user))
    assert r.status_code == 200 and r.json()["id"] == draft["id"]


async def test_asking_twice_while_it_waits_returns_the_same_draft(client, admin, user):
    job_id, _, _ = await setup(client, admin, user)
    first = (await ask(client, user, job_id)).json()
    second = (await ask(client, user, job_id)).json()
    assert second["id"] == first["id"]

    async with AsyncSessionLocal() as session:                   # once it's done, asking again makes a new one
        draft = await session.get(EmailDraft, first["id"])
        draft.status = "done"
        await session.commit()
    third = (await ask(client, user, job_id)).json()
    assert third["id"] != first["id"] and third["status"] == "queued"


async def test_a_user_without_a_resume_is_told_to_upload_one(client, admin, other_user):
    job = await add_job(client, admin)
    r = await ask(client, other_user, job["id"])
    assert r.status_code == 400
    assert "Upload a resume first" in r.json()["detail"]


async def test_a_job_the_ai_has_not_read_yet_is_refused_for_now(client, admin, user):
    job_id, _, _ = await setup(client, admin, user)
    await set_job_vector(job_id, numbers=None, model=None)       # the worker hasn't made its vector yet
    r = await ask(client, user, job_id)
    assert r.status_code == 409
    assert "Try again in a few minutes" in r.json()["detail"]


async def test_someone_elses_pending_job_or_draft_is_not_found(client, admin, user, other_user):
    job_id, _, _ = await setup(client, admin, user)
    draft_id = (await ask(client, user, job_id)).json()["id"]
    r = await client.get(f"/drafts/{draft_id}", headers=headers_for(other_user))
    assert r.status_code == 404                                  # not 403: nobody learns which ids exist

    pending = await add_job(client, other_user, title="Data Engineer")   # a user's job waits for an admin
    assert (await ask(client, user, pending["id"])).status_code == 404


async def test_signed_out_people_get_nothing(client):
    assert (await client.post("/drafts", json={"job_id": 1})).status_code == 403    # no token: 403, like the other routes
    assert (await client.get("/drafts/1")).status_code == 403


# ------------------------------------------------------------------ the laptop worker's side
from datetime import datetime, timedelta, timezone

from tests.test_worker import as_worker, make_worker

POLITE = "I would be glad to talk about how I could help your team build reliable services for its users."


def result(extra_fact=None, sources=None):
    """A written draft as the worker sends it: two cited facts, polite lines to pass 80 words."""
    sentences = [{"text": "I work with Python, FastAPI and PostgreSQL.", "states_fact": True},
                 {"text": "I built ColdReach, which writes cold emails to HRs.", "states_fact": True}]
    if extra_fact:
        sentences.append({"text": extra_fact, "states_fact": True})
    sentences += [{"text": POLITE, "states_fact": False}] * 4
    default = [[1], [2]] + ([[1]] if extra_fact else []) + [[]] * 4
    return {"subject": "Python Developer at Zoho", "sentences": sentences, "sources": sources or default,
            "weak": [], "model": "qwen2.5vl:7b", "seconds": 150.0}


async def queued_draft(client, admin, user):
    job_id, _, _ = await setup(client, admin, user)
    return job_id, (await ask(client, user, job_id)).json()["id"]


async def test_the_worker_claims_a_draft_with_the_job_and_the_pieces_closest_first(client, admin, user):
    token = await make_worker()
    assert (await client.post("/worker/drafts/claim", headers=as_worker(token))).status_code == 204   # nothing yet
    job_id, draft_id = await queued_draft(client, admin, user)

    r = await client.post("/worker/drafts/claim", headers=as_worker(token))
    assert r.status_code == 200, r.text
    claimed = r.json()
    assert (claimed["id"], claimed["title"], claimed["company"], claimed["jd"]) == \
        (draft_id, "Python Developer", "Zoho Pvt Ltd", "FastAPI, PostgreSQL")
    assert [p["heading"] for p in claimed["pieces"]] == ["Skills", "Projects", None]   # closest first (0.9, 0.6, 0.3)
    mine = (await client.get(f"/drafts/{draft_id}", headers=headers_for(user))).json()
    assert mine["status"] == "processing" and len(mine["pieces"]) == 3                  # the pieces are kept with the draft
    assert (await client.post("/worker/drafts/claim", headers=as_worker(token))).status_code == 204   # not handed out twice


async def test_the_server_builds_and_checks_the_body_itself(client, admin, user):
    token = await make_worker()
    _, draft_id = await queued_draft(client, admin, user)
    await client.post("/worker/drafts/claim", headers=as_worker(token))

    r = await client.post(f"/worker/drafts/{draft_id}/result", headers=as_worker(token),
                          json=result(extra_fact="I have 9 years of Python."))
    assert r.status_code == 200 and r.json() == {"status": "done"}, r.text
    mine = (await client.get(f"/drafts/{draft_id}", headers=headers_for(user))).json()
    assert mine["body"].startswith("I work with Python, FastAPI and PostgreSQL [c1]. "
                                   "I built ColdReach, which writes cold emails to HRs [c2]. I have 9 years")
    assert mine["email"].startswith("I work with Python, FastAPI and PostgreSQL. I built ColdReach")
    assert mine["problems"] == ["'9' isn't in the pieces this sentence cites"]     # a made-up number, caught here
    assert mine["finished_at"] is not None


async def test_citations_that_dont_match_the_sentences_send_it_back_to_the_queue(client, admin, user):
    token = await make_worker()
    _, draft_id = await queued_draft(client, admin, user)
    await client.post("/worker/drafts/claim", headers=as_worker(token))
    r = await client.post(f"/worker/drafts/{draft_id}/result", headers=as_worker(token), json=result(sources=[[1]]))
    assert r.json() == {"status": "queued"}
    mine = (await client.get(f"/drafts/{draft_id}", headers=headers_for(user))).json()
    assert "don't match the sentences" in mine["error"]


async def test_only_the_worker_holding_a_draft_can_finish_it(client, admin, user):
    token, other = await make_worker(), await make_worker(name="second-laptop")
    _, draft_id = await queued_draft(client, admin, user)
    await client.post("/worker/drafts/claim", headers=as_worker(token))
    r = await client.post(f"/worker/drafts/{draft_id}/result", headers=as_worker(other), json=result())
    assert r.status_code == 409


async def test_a_draft_fails_for_good_after_three_tries(client, admin, user):
    token = await make_worker()
    _, draft_id = await queued_draft(client, admin, user)
    for expected in ("queued", "queued", "failed"):
        await client.post("/worker/drafts/claim", headers=as_worker(token))
        r = await client.post(f"/worker/drafts/{draft_id}/fail", headers=as_worker(token), json={"error": "Ollama is off"})
        assert r.json() == {"status": expected}
    mine = (await client.get(f"/drafts/{draft_id}", headers=headers_for(user))).json()
    assert (mine["status"], mine["error"]) == ("failed", "Ollama is off")


async def test_a_draft_whose_worker_stopped_is_claimed_again(client, admin, user):
    token = await make_worker()
    _, draft_id = await queued_draft(client, admin, user)
    await client.post("/worker/drafts/claim", headers=as_worker(token))
    async with AsyncSessionLocal() as session:                   # the laptop was closed 11 minutes ago
        draft = await session.get(EmailDraft, draft_id)
        draft.locked_at = datetime.now(timezone.utc) - timedelta(minutes=11)
        await session.commit()
    r = await client.post("/worker/drafts/claim", headers=as_worker(token))
    assert r.status_code == 200 and r.json()["id"] == draft_id


async def test_a_users_login_does_not_open_the_worker_draft_routes(client, user):
    assert (await client.post("/worker/drafts/claim", headers=headers_for(user))).status_code == 401
