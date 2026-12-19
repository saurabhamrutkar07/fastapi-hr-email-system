"""
JD vectors for the laptop worker (Step 19). The server has no Ollama, so the
worker asks what needs a vector, makes it locally and sends it back.

jobs_to_embed:    jobs with no vector, or one made by an older model/prefix,
                  as {job_id, text}
save_embeddings:  saves a vector only if it was made with MODEL_TAG and the
                  job's text hasn't changed since the worker read it
"""

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embeddings import MODEL_TAG, job_text
from app.models.models import Job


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


