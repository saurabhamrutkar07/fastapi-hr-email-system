"""
Retrieval for RAG (Step 20 t3): match_chunks picks the chunks of one resume
closest to a job's vector. Vectors are set by hand here (no Ollama in tests):
unit vectors whose cosine with the job is known exactly.
"""
import math

from sqlalchemy import select

from app.ai.embeddings import DIMENSIONS, MODEL_TAG
from app.database.database import AsyncSessionLocal
from app.models.models import Job, TextChunk
from app.services.retrieval_service import match_chunks
from tests.test_chunks import upload_resume
from tests.test_jobs import add_job


def at_cosine(c: float) -> list[float]:
    """A length-1 vector whose cosine with the job's vector [1, 0, 0, ...] is exactly c."""
    return [c, math.sqrt(1 - c * c)] + [0.0] * (DIMENSIONS - 2)


JOB_VECTOR = at_cosine(1.0)


async def set_job_vector(job_id, numbers=JOB_VECTOR, model=MODEL_TAG):
    async with AsyncSessionLocal() as session:
        job = await session.get(Job, job_id)
        job.embedding, job.embedding_model = numbers, model
        await session.commit()


async def set_chunk_vectors(resume_id, cosines, model=MODEL_TAG) -> list[int]:
    """Gives the resume's chunks (in position order) vectors at these cosines; returns their ids."""
    async with AsyncSessionLocal() as session:
        chunks = (await session.scalars(
            select(TextChunk).where(TextChunk.resume_id == resume_id).order_by(TextChunk.position))).all()
        for chunk, c in zip(chunks, cosines):
            chunk.embedding, chunk.embedding_model = at_cosine(c), model
        await session.commit()
        return [c.id for c in chunks]


async def match(job_id, resume_id, **kwargs):
    async with AsyncSessionLocal() as session:
        return await match_chunks(session, job_id, resume_id, **kwargs)


async def setup(client, admin, user, cosines=(0.3, 0.9, 0.6)):
    """A job with a vector, and the user's resume (3 chunks) with vectors at these cosines."""
    job_id = (await add_job(client, admin))["id"]
    await set_job_vector(job_id)
    resume_id = await upload_resume(client, user)
    ids = await set_chunk_vectors(resume_id, cosines)
    return job_id, resume_id, ids


# ------------------------------------------------------------------- the tests

async def test_chunks_come_closest_first_with_their_similarity(client, admin, user):
    job_id, resume_id, ids = await setup(client, admin, user)
    found = await match(job_id, resume_id)
    assert [(m["chunk_id"], m["heading"], m["similarity"]) for m in found] == [
        (ids[1], "Skills", 0.9),
        (ids[2], "Projects", 0.6),
        (ids[0], None, 0.3),
    ]
    assert found[0]["text"] == "Python, FastAPI, PostgreSQL"     # the text goes to the LLM in t4


async def test_only_k_chunks_come_back(client, admin, user):
    job_id, resume_id, ids = await setup(client, admin, user)
    found = await match(job_id, resume_id, k=2)
    assert [m["chunk_id"] for m in found] == [ids[1], ids[2]]


async def test_another_users_resume_chunks_never_come_back(client, admin, user, other_user):
    job_id, resume_id, ids = await setup(client, admin, user, cosines=(0.1, 0.2, 0.3))
    other_resume = await upload_resume(client, other_user)
    await set_chunk_vectors(other_resume, (0.99, 0.99, 0.99))   # closer than all of the user's chunks
    found = await match(job_id, resume_id)
    assert sorted(m["chunk_id"] for m in found) == sorted(ids)


async def test_nothing_comes_back_while_the_job_has_no_current_vector(client, admin, user):
    job_id, resume_id, _ = await setup(client, admin, user)
    await set_job_vector(job_id, numbers=None, model=None)
    assert await match(job_id, resume_id) == []                  # the worker hasn't run yet
    await set_job_vector(job_id, model="old-model/search_document")
    assert await match(job_id, resume_id) == []                  # made by another model: can't compare
    assert await match(999999, resume_id) == []                  # no such job


async def test_chunks_without_a_current_vector_are_skipped(client, admin, user):
    job_id, resume_id, ids = await setup(client, admin, user)
    async with AsyncSessionLocal() as session:
        first, second = await session.get(TextChunk, ids[1]), await session.get(TextChunk, ids[2])
        first.embedding_model = "old-model/search_document"     # another model's vector
        second.embedding, second.embedding_model = None, None    # no vector yet
        await session.commit()
    assert [m["chunk_id"] for m in await match(job_id, resume_id)] == [ids[0]]
