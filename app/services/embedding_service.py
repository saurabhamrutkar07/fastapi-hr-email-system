"""
Vectors for jobs and resume/JD chunks (Step 19, Step 20; on the server since t8).

Until t8 the laptop worker made them with Ollama. Now the server makes them with
Voyage (embed_missing), so they get made with the laptop off. The same checks
decide what is saved, whoever made the vector.

jobs_to_embed:    jobs with no vector, or one made by an older model,
                  as {job_id, text}
save_embeddings:  saves a vector only if it was made with MODEL_TAG and the
                  job's text hasn't changed since it was read
chunks_to_embed:  chunks with no vector, with the resume owner's name to scrub
embed_missing:    makes and saves what's missing, with Voyage (t8)
embed_missing_quietly: the same for BackgroundTasks; a failure is logged, the next run retries
similar_jobs:     the 5 jobs at the same company with the closest JD (cosine, the
                  HNSW index), with a score; the admin decides, nothing is merged
"""

import asyncio

import httpx
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embeddings import MODEL_TAG, embed, job_text
from app.ai.scrub import scrub
from app.database.database import AsyncSessionLocal
from app.models.models import AiConsent, Job, TextChunk, User, UserResume
from common.Logger import Logger
from app.services.consent_service import TERMS_VERSION
from app.services.job_service import now, shown_status
from app.services.settings_service import ai_enabled

logger = Logger.get_logger()


async def jobs_to_embed(db: AsyncSession, limit: int =20) -> list[dict]:
    """Up to `limit` jobs that need a vecror, oldest first, as {job_id, text}.""" 
    rows = (await db.execute(
        select(Job.id, Job.title, Job.description)                  # only the columns we need
        .where (Job.status != "rejected",                           # rejected jobs are never compared
            or_(Job.embedding.is_(None),                            # no vector yet, or                      
            Job.embedding_model != MODEL_TAG))                      # one from an older model/prefix                 
        .order_by(Job.id)
        .limit(limit)
    )).all()

    return [{"job_id": r.id, "text": job_text(r.title, r.description)} for r in rows]


async def save_embeddings(db: AsyncSession,items: list[dict]) -> int:
    """Saves each vector that passes the checks; returns how many were saved."""
    if not items:
        return 0 
    # One query for all the jobs (not one per item)
    ids = [item["job_id"] for item in items]
    jobs = {job.id: job for job in (await db.scalars(select(Job).where(Job.id.in_(ids)))).all()}

    saved = 0 
    for item in items:
        job = jobs.get(item["job_id"])
        if job is None or item["model"] != MODEL_TAG:
            continue                                                   # deleted since, or made by another model/prefix
        if job_text(job.title, job.description) != item["text"]:
            continue                                                   # edited since the worker read it; the next round gets the new text
        job.embedding = item["embedding"]
        job.embedding_model = MODEL_TAG
        saved += 1 
    await db.commit()
    return saved


def consented_users():
    """
    Ids of users whose newest ai_consents row is a yes to the current terms (Step 21 t6),
    as a subquery: one pass over the log, newest row per user (DISTINCT ON).
    """
    newest = (select(AiConsent.user_id, AiConsent.action, AiConsent.terms_version)
              .distinct(AiConsent.user_id)
              .order_by(AiConsent.user_id, AiConsent.id.desc())
              .subquery())
    return select(newest.c.user_id).where(newest.c.action == "granted", newest.c.terms_version == TERMS_VERSION)


async def chunks_to_embed(db: AsyncSession, limit:int = 20) -> list[dict]:
    """
    Up to `limit` resume/JD chunks that need a vector, oldest first, as
    {chunk_id, text, names}. names = the resume owner's name (to scrub), [] for a JD chunk.
    """
    rows = (await db.execute(
        select(TextChunk.id, TextChunk.text, User.name)
        .outerjoin(UserResume, UserResume.id == TextChunk.resume_id)      # JD chunks have no resume:
        .outerjoin(User, User.id == UserResume.user_id)                   # outer joins keep them, with name None
        .where(or_(TextChunk.embedding.is_(None), TextChunk.embedding_model != MODEL_TAG))
        .where(or_(TextChunk.resume_id.is_(None), User.id.in_(consented_users())))   # Step 21 t6: resume text only with consent
        .order_by(TextChunk.id)
        .limit(limit)
    )).all()
    return [{"chunk_id": r.id, "text": r.text, "names": [r.name] if r.name else []} for r in rows]


async def save_chunk_embeddings(db:AsyncSession, items:list[dict]) -> int:
    """
    Saves each vector made with MODEL_TAG for a chunk that still exists. No text check:
    a chunk's text never changes (a new JD or resume replaces its chunks with new ids).
    """
    if not items:
        return 0 
    ids = [item["chunk_id"] for item in items]
    chunks = {c.id:c for c in (await db.scalars(select(TextChunk).where(TextChunk.id.in_(ids)))).all()}
    saved = 0
    for item in items:
        chunk = chunks.get(item["chunk_id"])
        if chunk is None or item["model"] != MODEL_TAG:
            continue                               # replaced since, or made by another model/prefix
        chunk.embedding, chunk.embedding_model = item["embedding"], MODEL_TAG
        saved += 1 
    await db.commit()
    return saved


async def embed_missing(db: AsyncSession, limit: int = 100) -> dict:
    """
    Makes the vectors that are missing (or from an older model) with Voyage and
    saves them through the same checks as before. Jobs first, then chunks.
    Returns how many were saved: {"jobs": n, "chunks": m}. Raises if Voyage fails.
    """
    saved = {"jobs": 0, "chunks": 0}

    jobs = await jobs_to_embed(db, limit)
    if jobs:
        # embed() is a blocking HTTP call (and may wait on a 429): run it off the event loop
        vectors = await asyncio.to_thread(embed, [job["text"] for job in jobs])
        saved["jobs"] = await save_embeddings(db, [
            {**job, "model": MODEL_TAG, "embedding": vector}
            for job, vector in zip(jobs, vectors)])

    chunks = await chunks_to_embed(db, limit)
    if chunks:
        texts = [scrub(chunk["text"], chunk["names"]) for chunk in chunks]
        vectors = await asyncio.to_thread(embed, texts)
        saved["chunks"] = await save_chunk_embeddings(db, [
            {"chunk_id": chunk["chunk_id"], "model": MODEL_TAG, "embedding": vector}
            for chunk, vector in zip(chunks, vectors)])
    return saved


async def embed_missing_quietly() -> None:
    """
    For BackgroundTasks, after a resume upload or a job change: its own DB session
    (the request's is closed by then). If Voyage is busy or down, the vectors stay
    empty and the next run (or the backfill) makes them; the request already succeeded.
    """
    async with AsyncSessionLocal() as db:
        if not await ai_enabled(db):                # AI switched off: the next run after it's on catches up
            logger.info("Vectors skipped: AI is switched off")
            return
        try:
            saved = await embed_missing(db)
            logger.info(f"Vectors saved: {saved['jobs']} job(s), {saved['chunks']} chunk(s)")
        except (httpx.HTTPError, ValueError) as error:
            logger.warning(f"Vectors not made this time, the next run retries: {error}")


async def similar_jobs(db: AsyncSession, job_id: int, limit: int = 5) -> list[dict]:
    """
    The `limit` jobs at the same company whose JD is closest to this one's, closest first
    (rejected jobs never). Empty when this job has no vector yet; the caller then falls
    back to the exact-title check.
    """
    job = await db.get(Job, job_id)
    if job is None or job.embedding is None:
        return []
    distance = Job.embedding.cosine_distance(job.embedding)        # the <=> operator
    rows = (await db.execute(
        select(Job, distance.label("distance"))
        .where(Job.company_id == job.company_id,                     # a duplicate is the same opening at the same company
               Job.id != job.id,                                     # not itself
               Job.status != "rejected",
               Job.embedding.is_not(None))
        .order_by(distance)                                          # closest first
        .limit(limit)
    )).all()
    at = now()
    return [{"job_id": other.id, "title": other.title, "location": other.location,
             "experience": other.experience, "status": shown_status(other, at),
             "similarity": round(1 - d, 3)} for other, d in rows]

