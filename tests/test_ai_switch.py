"""
The AI switch (Step 20 t8, C7d): an admin turns cloud AI off and on for everyone.
Off = POST /drafts says 503, a queued draft fails with a reason, and no vectors
are made in the background. No row in app_settings = on.
"""
from sqlalchemy import select

from app.database.database import AsyncSessionLocal
from app.models.models import AppSetting, EmailDraft
from app.services import embedding_service
from app.services.draft_service import write_in_background
from app.services.settings_service import AI_OFF_MESSAGE
from tests.helpers import headers_for
from tests.test_drafts import ai, ask, queued_draft  # noqa: F401  (ai is a fixture)

URL = "/ai/status"


async def switch(client, admin, enabled: bool):
    r = await client.put(URL, headers=headers_for(admin), json={"enabled": enabled})
    assert r.status_code == 200 and r.json() == {"enabled": enabled}


async def test_ai_is_on_until_an_admin_turns_it_off(client, user):
    r = await client.get(URL, headers=headers_for(user))
    assert r.status_code == 200 and r.json() == {"enabled": True}


async def test_an_admin_turns_it_off_and_on_and_everyone_sees_it(client, admin, user):
    await switch(client, admin, False)
    assert (await client.get(URL, headers=headers_for(user))).json() == {"enabled": False}
    async with AsyncSessionLocal() as session:
        row = await session.get(AppSetting, "ai_enabled")
        assert row.value is False and row.updated_by is not None     # remembers which admin
    await switch(client, admin, True)
    assert (await client.get(URL, headers=headers_for(user))).json() == {"enabled": True}


async def test_only_an_admin_can_flip_it(client, user):
    r = await client.put(URL, headers=headers_for(user), json={"enabled": False})
    assert r.status_code == 403
    assert (await client.get(URL)).status_code == 403                 # signed out: nothing


async def test_while_off_asking_for_a_draft_is_refused(client, admin, user):
    from tests.test_retrieval import setup
    job_id, _, _ = await setup(client, admin, user)
    await switch(client, admin, False)
    r = await ask(client, user, job_id)
    assert r.status_code == 503 and r.json()["detail"] == AI_OFF_MESSAGE
    async with AsyncSessionLocal() as session:
        assert (await session.scalars(select(EmailDraft))).all() == []   # nothing queued


async def test_a_draft_queued_before_switching_off_fails_with_the_reason(client, admin, user, ai):  # noqa: F811
    _, draft_id = await queued_draft(client, admin, user)
    await switch(client, admin, False)
    await write_in_background(draft_id)
    async with AsyncSessionLocal() as session:
        draft = await session.get(EmailDraft, draft_id)
    assert draft.status == "failed" and draft.error == AI_OFF_MESSAGE
    assert ai.calls == []                                             # Gemini never asked


async def test_while_off_no_vectors_are_made_in_the_background(client, admin, monkeypatch):
    sent = []
    monkeypatch.setattr(embedding_service, "embed", lambda texts, names=(): sent.append(texts) or [])
    await switch(client, admin, False)
    from tests.test_chunks import LONG_JD
    from tests.test_jobs import add_job
    await add_job(client, admin, description=LONG_JD)                 # would start a background run
    assert sent == []                                                 # Voyage never asked
