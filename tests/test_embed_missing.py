"""
Vectors on the server (Step 20 t8, C6): embed_missing makes what's missing with
Voyage, and adding a job, editing it, uploading a resume or approving an upload
starts it in the background. Voyage is faked: no network. The fake records
exactly what would have been sent.
"""
import httpx
import pytest
from sqlalchemy import select

from app.ai.embeddings import DIMENSIONS, MODEL_TAG
from app.database.database import AsyncSessionLocal
from app.models.models import Job, TextChunk
from app.services import embedding_service
from app.services.embedding_service import embed_missing, embed_missing_quietly
from tests.helpers import create_user, headers_for
from tests.test_chunks import LONG_JD, tiny_pdf, upload_resume
from tests.test_jobs import JOB, add_job


@pytest.fixture
def voyage(monkeypatch):
    """A fake embed(): records every batch of texts; .down = True makes it fail like a busy Voyage."""
    class Fake:
        sent: list[list[str]] = []
        down = False

    fake = Fake()
    fake.sent = []

    def fake_embed(texts, names=()):
        if fake.down:
            raise httpx.HTTPStatusError("429 Too Many Requests", request=httpx.Request("POST", "https://x"),
                                        response=httpx.Response(429))
        fake.sent.append(list(texts))
        return [[0.5] * DIMENSIONS for _ in texts]

    monkeypatch.setattr(embedding_service, "embed", fake_embed)
    return fake


async def vectors() -> dict:
    """How many jobs and chunks have a current vector."""
    async with AsyncSessionLocal() as db:
        jobs = (await db.scalars(select(Job).where(Job.embedding_model == MODEL_TAG))).all()
        chunks = (await db.scalars(select(TextChunk).where(TextChunk.embedding_model == MODEL_TAG))).all()
    return {"jobs": len(jobs), "chunks": len(chunks)}


# ---------------------------------------------------------------- embed_missing itself

async def test_makes_the_missing_job_and_chunk_vectors(client, admin, voyage):
    voyage.down = True                                 # so the background run after adding leaves them missing
    await add_job(client, admin, description=LONG_JD)
    voyage.down = False
    async with AsyncSessionLocal() as db:
        saved = await embed_missing(db)
    assert saved["jobs"] == 1 and saved["chunks"] >= 1
    assert await vectors() == saved


async def test_a_second_run_has_nothing_left_to_do(client, admin, voyage):
    await add_job(client, admin, description=LONG_JD)  # the background run makes them
    voyage.sent.clear()
    async with AsyncSessionLocal() as db:
        assert await embed_missing(db) == {"jobs": 0, "chunks": 0}
    assert voyage.sent == []                           # nothing sent when nothing is missing


async def test_my_name_and_contact_details_never_reach_voyage(client, voyage):
    me = await create_user("priya@example.com", name="Priya Test")
    pdf = tiny_pdf(["Priya Test", "priya.test@example.com", "+91 98765 43210", "SKILLS", "Python, FastAPI"])
    await upload_resume(client, me, pdf=pdf)           # the background run sends the chunks
    sent = " ".join(t for batch in voyage.sent for t in batch)
    assert "Python, FastAPI" in sent
    for secret in ["Priya", "priya.test@example.com", "98765"]:
        assert secret not in sent


async def test_a_busy_voyage_raises_and_saves_nothing(client, admin, voyage):
    voyage.down = True
    await add_job(client, admin, description=LONG_JD)
    async with AsyncSessionLocal() as db:
        with pytest.raises(httpx.HTTPStatusError):
            await embed_missing(db)
    assert await vectors() == {"jobs": 0, "chunks": 0}


async def test_the_quiet_version_logs_and_the_next_run_catches_up(client, admin, voyage):
    voyage.down = True
    await add_job(client, admin, description=LONG_JD)  # the request still succeeds (201)
    await embed_missing_quietly()                      # no exception either
    assert await vectors() == {"jobs": 0, "chunks": 0}

    voyage.down = False
    await embed_missing_quietly()
    assert (await vectors())["jobs"] == 1


# ---------------------------------------------------------------- what starts it

async def test_adding_a_job_makes_its_vectors_after_the_response(client, admin, voyage):
    await add_job(client, admin, description=LONG_JD)
    counts = await vectors()
    assert counts["jobs"] == 1 and counts["chunks"] >= 1


async def test_editing_the_jd_makes_new_vectors(client, admin, voyage):
    job = await add_job(client, admin, description=LONG_JD)
    voyage.sent.clear()
    r = await client.put(f"/jobs/{job['id']}", headers=headers_for(admin),
                         json={**JOB, "description": LONG_JD + "\nNice to have: Docker."})
    assert r.status_code == 200, r.text
    assert voyage.sent                                 # the new text went out again
    assert (await vectors())["jobs"] == 1


async def test_uploading_a_resume_makes_its_chunk_vectors(client, user, voyage):
    await upload_resume(client, user)
    assert (await vectors())["chunks"] >= 1


async def test_with_voyage_off_everything_still_works_and_vectors_stay_empty(client, admin):
    # no voyage fixture: the conftest fake is "off", like a server with no key
    await add_job(client, admin, description=LONG_JD)
    assert await vectors() == {"jobs": 0, "chunks": 0}


# ---------------------------------------------------------------- the backfill CLI (C6c)

async def test_the_backfill_runs_rounds_until_nothing_is_left(client, admin, voyage, monkeypatch, capsys):
    from app.cli import vectors as cli
    voyage.down = True                                 # the job and its chunks are saved without vectors
    await add_job(client, admin, description=LONG_JD)
    voyage.down = False
    monkeypatch.setattr(cli, "ROUND", 1)               # one item of each kind per round, so it takes several
    total = await cli.backfill(pause=0)
    assert total["jobs"] == 1 and total["chunks"] >= 2
    assert await vectors() == total
    assert len(voyage.sent) > 2                        # several rounds, not one big batch
    assert "Done: 1 job vector(s)" in capsys.readouterr().out


async def test_the_backfill_is_safe_to_run_again(client, admin, voyage):
    from app.cli import vectors as cli
    await add_job(client, admin, description=LONG_JD)  # the background run already made them
    voyage.sent.clear()
    assert await cli.backfill(pause=0) == {"jobs": 0, "chunks": 0}
    assert voyage.sent == []


async def test_the_backfill_stops_politely_when_voyage_says_no(client, admin, voyage, capsys):
    from app.cli import vectors as cli
    voyage.down = True
    await add_job(client, admin, description=LONG_JD)
    assert await cli.backfill(pause=0) == {"jobs": 0, "chunks": 0}   # no crash, nothing saved
    assert "Run it again later" in capsys.readouterr().out
    assert await vectors() == {"jobs": 0, "chunks": 0}
