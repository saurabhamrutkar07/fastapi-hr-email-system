"""
JD vectors for the laptop worker (Step 19). The server has no Ollama, so the
worker asks what needs a vector, makes it locally and sends it back.

jobs_to_embed:    jobs with no vector, or one made by an older model/prefix,
                  as {job_id, text}
save_embeddings:  saves a vector only if it was made with MODEL_TAG and the
                  job's text hasn't changed since the worker read it
similar_jobs:     the 5 jobs at the same company with the closest JD (cosine, the
                  HNSW index), with a score; the admin decides, nothing is merged
"""

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embeddings import MODEL_TAG, job_text
from app.models.models import Job, TextChunk
from app.services.job_service import now, shown_status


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


async def chunks_to_embed(db: AsyncSession, limit:int = 20) -> list[dict]:
    """Up to `limit` resume/JD chunks that need a vector, oldest first, as {chunk_id, text}."""
    rows = (await db.execute(
        select(TextChunk.id , TextChunk.text)
        .where(or_(TextChunk.embedding.is_(None), TextChunk.embedding_model != MODEL_TAG))
        .order_by(TextChunk.id)
        .limit(limit)
    )).all()
    return [{"chunk_id": r.id, "text": r.text} for r in rows]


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

