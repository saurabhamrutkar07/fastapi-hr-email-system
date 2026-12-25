"""
The daily AI draft limit (Step 20 t8, C7e): each user may ask for DAILY_DRAFT_LIMIT new
drafts per day, India time. The limit is set to 2 here so the tests stay short.
"""
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.database.database import AsyncSessionLocal
from app.models.models import EmailDraft
from app.services import draft_service
from app.services.draft_service import IST, start_of_today
from tests.test_drafts import ask
from tests.test_retrieval import set_chunk_vectors, setup


@pytest.fixture(autouse=True)
def limit_of_two(monkeypatch):
    monkeypatch.setattr(draft_service, "DAILY_DRAFT_LIMIT", 2)


async def finish_all():
    """Marks every draft done, so the next ask makes a new one instead of returning the waiting one."""
    async with AsyncSessionLocal() as session:
        for draft in (await session.scalars(select(EmailDraft))).all():
            draft.status = "done"
        await session.commit()


async def test_today_starts_at_midnight_in_india():
    start = start_of_today()
    assert start.utcoffset() == timedelta(hours=5, minutes=30) and start.tzinfo == IST
    assert (start.hour, start.minute, start.second, start.microsecond) == (0, 0, 0, 0)


async def test_after_the_limit_a_new_draft_is_refused_until_tomorrow(client, admin, user):
    job_id, _, _ = await setup(client, admin, user)
    for _ in range(2):
        assert (await ask(client, user, job_id)).status_code == 202
        await finish_all()
    r = await ask(client, user, job_id)
    assert r.status_code == 429
    assert "today's 2 AI drafts" in r.json()["detail"]


async def test_asking_again_for_the_draft_that_waits_is_not_counted(client, admin, user):
    job_id, _, _ = await setup(client, admin, user)
    await ask(client, user, job_id)
    await finish_all()
    first = (await ask(client, user, job_id)).json()            # the 2nd new draft: limit reached
    again = await ask(client, user, job_id)                     # still waiting: the same one comes back
    assert again.status_code == 202 and again.json()["id"] == first["id"]


async def test_drafts_from_yesterday_dont_count(client, admin, user):
    job_id, _, _ = await setup(client, admin, user)
    for _ in range(2):
        await ask(client, user, job_id)
        await finish_all()
    async with AsyncSessionLocal() as session:                  # move them to 1 minute before midnight
        for draft in (await session.scalars(select(EmailDraft))).all():
            draft.created_at = start_of_today() - timedelta(minutes=1)
        await session.commit()
    assert (await ask(client, user, job_id)).status_code == 202


async def test_each_user_has_their_own_limit(client, admin, user, other_user):
    job_id, _, _ = await setup(client, admin, user)
    for _ in range(2):
        await ask(client, user, job_id)
        await finish_all()
    from tests.test_chunks import upload_resume
    resume_id = await upload_resume(client, other_user)
    await set_chunk_vectors(resume_id, (0.3, 0.9, 0.6))
    assert (await ask(client, other_user, job_id)).status_code == 202   # someone else's drafts don't use up mine
