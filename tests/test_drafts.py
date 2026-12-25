"""
AI email drafts (Step 20 t4): asking for a draft and reading it back, and the server
writing it in the background (t8). Vectors are set by hand (tests/test_retrieval.py);
the AI (drafting.write) is faked, so no Gemini or Voyage is called.
"""
from app.database.database import AsyncSessionLocal
from app.models.models import EmailDraft
from app.services import draft_service
from app.services.draft_service import write_in_background     # the real one (conftest turns it off for POST /drafts)
from tests.helpers import headers_for
from tests.test_jobs import add_job
from app.ai.embeddings import MODEL_TAG
from app.models.models import Job
from tests.test_retrieval import JOB_VECTOR, set_job_vector, setup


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


async def test_a_job_without_vectors_is_accepted_now(client, admin, user):
    job_id, _, _ = await setup(client, admin, user)
    await set_job_vector(job_id, numbers=None, model=None)       # no 409 any more: the writer makes the vectors
    r = await ask(client, user, job_id)
    assert r.status_code == 202 and r.json()["status"] == "queued"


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
    assert (await client.get("/drafts/latest?job_id=1")).status_code == 403


# ------------------------------------------------------------------ helpers for the writer tests
from datetime import datetime, timedelta, timezone

POLITE = "I would be glad to talk about how I could help your team build reliable services for its users."


def result(extra_fact=None, sources=None):
    """What drafting.write returns: two cited facts, polite lines to pass 80 words."""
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


# ------------------------------------------------------------------ the server writes it (Step 20 t8)
import httpx  # noqa: E402
import pytest  # noqa: E402


@pytest.fixture
def ai(monkeypatch):
    """A fake drafting.write: records what it was given; .error makes it fail like Gemini would."""
    class Fake:
        calls: list = []
        error = None
        extra_fact = None                                       # a third fact sentence, e.g. with a made-up number

    fake = Fake()
    fake.calls = []

    def fake_write(title, company, jd, pieces, provider=None, names=()):
        fake.calls.append({"title": title, "company": company, "pieces": pieces, "names": list(names)})
        if fake.error:
            raise fake.error
        return result(extra_fact=fake.extra_fact)
    monkeypatch.setattr(draft_service, "write", fake_write)
    return fake


async def stored(draft_id) -> EmailDraft:
    async with AsyncSessionLocal() as session:
        return await session.get(EmailDraft, draft_id)


async def test_the_server_writes_checks_and_saves_the_draft(client, admin, user, ai):
    _, draft_id = await queued_draft(client, admin, user)
    await write_in_background(draft_id)
    draft = await stored(draft_id)
    assert draft.status == "done" and draft.finished_at is not None and draft.locked_at is None
    assert draft.body.startswith("I work with Python, FastAPI and PostgreSQL [c1].")   # built by the server
    assert draft.problems == [] and len(draft.pieces) == 3 and draft.attempts == 1
    [call] = ai.calls
    assert call["names"] == ["Asha User"]                       # so writing can scrub the name out
    assert call["company"] == "Zoho Pvt Ltd" and call["pieces"][0]["heading"] == "Skills"   # closest piece first


async def test_a_made_up_number_is_caught_by_the_servers_checks(client, admin, user, ai):
    _, draft_id = await queued_draft(client, admin, user)
    ai.extra_fact = "I have 9 years of Python."
    await write_in_background(draft_id)
    mine = (await client.get(f"/drafts/{draft_id}", headers=headers_for(user))).json()
    assert mine["status"] == "done"
    assert mine["email"].startswith("I work with Python, FastAPI and PostgreSQL. I built ColdReach")   # no [cN] for HR
    assert mine["problems"] == ["'9' isn't in the pieces this sentence cites"]


async def test_missing_vectors_are_made_first_then_it_writes(client, admin, user, ai, monkeypatch):
    job_id, draft_id = await queued_draft(client, admin, user)
    await set_job_vector(job_id, numbers=None, model=None)
    made = []

    async def fake_embed_missing(db):
        made.append(True)
        job = await db.get(Job, job_id)                         # what Voyage would do, in the writer's own session
        job.embedding, job.embedding_model = JOB_VECTOR, MODEL_TAG
        await db.commit()
    monkeypatch.setattr(draft_service, "embed_missing", fake_embed_missing)
    await write_in_background(draft_id)
    assert made == [True] and (await stored(draft_id)).status == "done"


async def test_if_vectors_still_cant_be_made_it_fails_with_a_reason(client, admin, user, ai):
    job_id, draft_id = await queued_draft(client, admin, user)
    await set_job_vector(job_id, numbers=None, model=None)      # and Voyage is off in tests
    await write_in_background(draft_id)
    draft = await stored(draft_id)
    assert draft.status == "failed" and draft.error.startswith("The AI couldn't write this draft")
    assert ai.calls == []                                       # Gemini was never asked


async def test_a_busy_gemini_fails_it_with_a_try_later_message(client, admin, user, ai):
    _, draft_id = await queued_draft(client, admin, user)
    ai.error = httpx.HTTPStatusError("429", request=httpx.Request("POST", "https://x"), response=httpx.Response(429))
    await write_in_background(draft_id)
    draft = await stored(draft_id)
    assert draft.status == "failed" and "Try again in a few minutes" in draft.error
    assert draft.body is None                                   # nothing half-saved


@pytest.mark.parametrize("error, shown", [
    (httpx.HTTPStatusError("503 for url https://generativelanguage.googleapis.com/x",
                           request=httpx.Request("POST", "https://x"), response=httpx.Response(503)),
     "The AI is busy right now. Try again in a few minutes."),
    (httpx.ReadTimeout("timed out"), "The AI took too long to answer. Try again in a few minutes."),
])
async def test_google_down_or_slow_shows_a_plain_message_not_its_url(client, admin, user, ai, error, shown):
    _, draft_id = await queued_draft(client, admin, user)
    ai.error = error
    await write_in_background(draft_id)
    draft = await stored(draft_id)
    assert draft.status == "failed" and draft.error == shown
    assert "googleapis" not in draft.error


async def test_a_finished_draft_is_never_written_again(client, admin, user, ai):
    _, draft_id = await queued_draft(client, admin, user)
    await write_in_background(draft_id)
    await write_in_background(draft_id)
    assert len(ai.calls) == 1


async def test_after_three_tries_it_gives_up(client, admin, user, ai):
    _, draft_id = await queued_draft(client, admin, user)
    async with AsyncSessionLocal() as session:
        draft = await session.get(EmailDraft, draft_id)
        draft.attempts = 3
        await session.commit()
    await write_in_background(draft_id)
    draft = await stored(draft_id)
    assert draft.status == "failed" and "3 times" in draft.error and ai.calls == []


@pytest.fixture
def started(monkeypatch):
    """Records which drafts POST /drafts starts writing."""
    ids = []

    async def record(draft_id):
        ids.append(draft_id)
    monkeypatch.setattr(draft_service, "write_in_background", record)
    return ids


async def test_asking_starts_writing_in_the_background(client, admin, user, started):
    _, draft_id = await queued_draft(client, admin, user)
    assert started == [draft_id]


async def test_asking_again_restarts_a_stuck_draft_but_not_a_fresh_one(client, admin, user, started):
    job_id, draft_id = await queued_draft(client, admin, user)
    await ask(client, user, job_id)
    assert started == [draft_id]                                # fresh: still being written, not started twice

    async with AsyncSessionLocal() as session:                  # the server restarted 5 minutes ago, mid-way
        draft = await session.get(EmailDraft, draft_id)
        draft.status, draft.locked_at = "processing", datetime.now(timezone.utc) - timedelta(minutes=5)
        await session.commit()
    assert (await ask(client, user, job_id)).json()["id"] == draft_id
    assert started == [draft_id, draft_id]                      # started again


# ------------------------------------------------------------------ GET /drafts/latest (C9b)
from sqlalchemy import func, select, update  # noqa: E402

from app.models.models import UserResume  # noqa: E402


async def latest(client, who, job_id):
    return await client.get(f"/drafts/latest?job_id={job_id}", headers=headers_for(who))


async def set_draft(draft_id, **fields):
    async with AsyncSessionLocal() as session:
        await session.execute(update(EmailDraft).where(EmailDraft.id == draft_id).values(**fields))
        await session.commit()


async def drafts_made() -> int:
    async with AsyncSessionLocal() as session:
        return await session.scalar(select(func.count()).select_from(EmailDraft))


async def test_latest_is_null_before_any_draft(client, admin, user):
    job_id, _, _ = await setup(client, admin, user)
    r = await latest(client, user, job_id)
    assert r.status_code == 200, r.text                         # not 422: /latest is matched before /{draft_id}
    assert r.json() is None


async def test_coming_back_shows_the_newest_draft_without_making_one(client, admin, user):
    job_id, _, _ = await setup(client, admin, user)
    first = (await ask(client, user, job_id)).json()
    await set_draft(first["id"], status="done")
    second = (await ask(client, user, job_id)).json()           # "Write another"
    await set_draft(second["id"], status="done")
    before = await drafts_made()

    r = await latest(client, user, job_id)
    assert r.json()["id"] == second["id"] and r.json()["status"] == "done"
    assert await drafts_made() == before                        # reading it back asks the AI for nothing


async def test_latest_shows_only_my_own_drafts(client, admin, user, other_user):
    job_id, _, _ = await setup(client, admin, user)
    await ask(client, user, job_id)
    assert (await latest(client, other_user, job_id)).json() is None

    pending = await add_job(client, other_user, title="Data Engineer")   # a job they can't see: 404
    assert (await latest(client, user, pending["id"])).status_code == 404


async def test_a_stuck_draft_is_left_out(client, admin, user):
    job_id, _, _ = await setup(client, admin, user)
    draft = (await ask(client, user, job_id)).json()
    assert (await latest(client, user, job_id)).json()["id"] == draft["id"]     # fresh: shown, the page keeps polling

    await set_draft(draft["id"], status="processing", locked_at=datetime.now(timezone.utc) - timedelta(minutes=5))
    assert (await latest(client, user, job_id)).json() is None                  # stuck: the button restarts it


async def test_a_draft_from_an_old_resume_is_left_out(client, admin, user):
    job_id, _, _ = await setup(client, admin, user)
    draft = (await ask(client, user, job_id)).json()
    await set_draft(draft["id"], status="done")
    async with AsyncSessionLocal() as session:                  # the user made another resume active
        await session.execute(update(UserResume).where(UserResume.user_id == user.id).values(is_active=False))
        await session.commit()
    assert (await latest(client, user, job_id)).json() is None
