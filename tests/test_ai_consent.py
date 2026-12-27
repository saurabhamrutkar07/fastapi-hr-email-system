"""
AI consent (Step 21 t6): a log of each user's yes/no to the AI terms, and the AI features
that need a yes (drafts, AI Upload, resume vectors). The match score stays open.
Test users from create_user() have said yes already; `stranger` here has not.
"""
import pytest
from sqlalchemy import select

from app.database.database import AsyncSessionLocal
from app.models.models import AiConsent, EmailDraft, TextChunk
from app.services import consent_service
from app.services.consent_service import CONSENT_NEEDED, WITHDRAWN
from app.services.draft_service import write_in_background
from app.services.embedding_service import chunks_to_embed
from tests.helpers import create_user, headers_for
from tests.test_chunks import upload_resume
from tests.test_drafts import ask, queued_draft, set_draft
from tests.test_extraction_uploads import upload
from tests.test_jobs import add_job
from tests.test_match import BACKEND_JD


@pytest.fixture
async def stranger():
    """Someone who never answered the AI terms."""
    return await create_user("stranger@example.com", name="Neha Stranger", ai_consent=False)


async def consent(client, who, method="get"):
    return await getattr(client, method)("/ai/consent", headers=headers_for(who))


async def log(user_id) -> list[tuple[str, str]]:
    async with AsyncSessionLocal() as session:
        rows = (await session.scalars(
            select(AiConsent).where(AiConsent.user_id == user_id).order_by(AiConsent.id))).all()
        return [(r.action, r.terms_version) for r in rows]


async def resume_vectors(resume_id) -> list:
    async with AsyncSessionLocal() as session:
        return list((await session.scalars(
            select(TextChunk.embedding_model).where(TextChunk.resume_id == resume_id))).all())


async def chunk_ids_to_embed() -> set[int]:
    async with AsyncSessionLocal() as session:
        return {c["chunk_id"] for c in await chunks_to_embed(session, limit=100)}


# ------------------------------------------------------------------ the answer and its log

async def test_someone_who_never_answered_has_no_consent(client, stranger):
    r = await consent(client, stranger)
    assert r.status_code == 200, r.text
    assert r.json() == {"granted": False, "terms_version": "v1", "answered_at": None}


async def test_yes_is_logged_once_even_if_clicked_twice(client, stranger):
    first = (await consent(client, stranger, "post")).json()
    await consent(client, stranger, "post")
    assert first["granted"] is True and first["answered_at"] is not None
    assert await log(stranger.id) == [("granted", "v1")]


async def test_yes_no_yes_keeps_every_answer_in_order(client, stranger):
    await consent(client, stranger, "post")
    assert (await consent(client, stranger, "delete")).json()["granted"] is False
    await consent(client, stranger, "delete")                       # no twice: nothing new to log
    assert (await consent(client, stranger, "post")).json()["granted"] is True
    assert await log(stranger.id) == [("granted", "v1"), ("withdrawn", "v1"), ("granted", "v1")]


async def test_new_terms_need_a_new_yes(client, user, monkeypatch):
    monkeypatch.setattr(consent_service, "TERMS_VERSION", "v2")       # the terms changed after the user's yes to v1
    r = (await consent(client, user)).json()
    assert (r["granted"], r["terms_version"]) == (False, "v2")
    await consent(client, user, "post")
    assert await log(user.id) == [("granted", "v1"), ("granted", "v2")]


async def test_signed_out_people_get_nothing(client):
    for method in ("get", "post", "delete"):
        assert (await getattr(client, method)("/ai/consent")).status_code == 403


# ------------------------------------------------------------------ what needs a yes

async def test_without_a_yes_drafts_and_ai_upload_are_refused(client, admin, stranger):
    job = await add_job(client, admin)
    for r in (await ask(client, stranger, job["id"]), await upload(client, stranger, text="Hiring a Python dev")):
        assert r.status_code == 403, r.text
        assert r.json()["detail"] == CONSENT_NEEDED


async def test_the_match_score_works_without_a_yes(client, admin, stranger):
    await upload_resume(client, stranger)
    job = await add_job(client, admin, description=BACKEND_JD)
    r = await client.get(f"/jobs/{job['id']}/match", headers=headers_for(stranger))
    assert r.status_code == 200 and r.json()["level"] == "strong"


async def test_resume_text_goes_for_vectors_only_with_a_yes(client, admin, user, stranger):
    mine = await upload_resume(client, user)
    theirs = await upload_resume(client, stranger)
    await add_job(client, admin, description=BACKEND_JD)                # its JD chunks need no consent
    async with AsyncSessionLocal() as session:
        chunks = (await session.execute(select(TextChunk.id, TextChunk.resume_id))).all()
    todo = await chunk_ids_to_embed()
    assert {c.id for c in chunks if c.resume_id == mine} <= todo
    assert {c.id for c in chunks if c.resume_id is None} <= todo
    assert not {c.id for c in chunks if c.resume_id == theirs} & todo  # never sent to Voyage


# ------------------------------------------------------------------ taking it back

async def test_taking_it_back_stops_waiting_drafts_and_deletes_resume_vectors(client, admin, user):
    job_id, waiting_id = await queued_draft(client, admin, user)     # setup() gave the resume vectors
    async with AsyncSessionLocal() as session:
        resume_id = (await session.get(EmailDraft, waiting_id)).resume_id
    await set_draft(waiting_id, status="done")                        # the first one is finished...
    other = (await ask(client, user, job_id)).json()                 # ...and a second one still waits
    assert any(await resume_vectors(resume_id))

    r = await consent(client, user, "delete")
    assert r.status_code == 200 and r.json()["granted"] is False
    async with AsyncSessionLocal() as session:
        stopped, finished = await session.get(EmailDraft, other["id"]), await session.get(EmailDraft, waiting_id)
    assert (stopped.status, stopped.error) == ("failed", WITHDRAWN)
    assert finished.status == "done"                                  # finished drafts stay
    assert not any(await resume_vectors(resume_id))                   # every resume vector gone

    await consent(client, user, "post")                               # yes again: the resume can be embedded again
    async with AsyncSessionLocal() as session:
        ids = set((await session.scalars(select(TextChunk.id).where(TextChunk.resume_id == resume_id))).all())
    assert ids <= await chunk_ids_to_embed()


async def test_the_writer_stops_if_consent_was_taken_back_after_asking(client, admin, user, monkeypatch):
    _, draft_id = await queued_draft(client, admin, user)
    calls = []
    monkeypatch.setattr("app.services.draft_service.write", lambda *a, **k: calls.append(1))
    async with AsyncSessionLocal() as session:                        # a no row lands, the draft still waits
        session.add(AiConsent(user_id=user.id, action="withdrawn", terms_version="v1"))
        await session.commit()
    await write_in_background(draft_id)
    async with AsyncSessionLocal() as session:
        draft = await session.get(EmailDraft, draft_id)
    assert (draft.status, draft.error) == ("failed", CONSENT_NEEDED) and calls == []
