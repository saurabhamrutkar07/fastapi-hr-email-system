"""
Retrieval for RAG (Step 20 t3): which pieces of a resume match a job best.

The query is the job's own stored vector (title + JD, made by the worker in
Step 19). The t3a experiment on a real resume showed it picks the same top
chunks as a search_query vector and separates them better than taking the
best JD chunk, and it needs no new vector, so no extra work for the worker.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embeddings import MODEL_TAG
from app.models.models import Job, TextChunk

TOP_K = 5   # t3a: the best experience chunk came 5th, so 3 would have missed it


async def match_chunks(db: AsyncSession, job_id: int, resume_id: int, k: int = TOP_K) -> list[dict]:
    """
    The k chunks of this resume closest to the job, closest first, each with a
    similarity (1 = same meaning). Empty when the job or its vector is missing or
    out of date: the worker hasn't run yet, and the caller says so.
    """
    job = await db.get(Job, job_id)
    if job is None or job.embedding is None or job.embedding_model != MODEL_TAG:      # blank 1
        return []

    distance = TextChunk.embedding.cosine_distance(job.embedding)                            # blank 2: the <=> operator
    rows = (await db.execute(
        select(TextChunk, distance.label("distance"))
        .where(TextChunk.resume_id == resume_id,                                       # blank 3: only this resume
               TextChunk.embedding.is_not(None),
               TextChunk.embedding_model == MODEL_TAG)                              # same model as the query
        .order_by(distance)                                                           # blank 4: closest first
        .limit(k)
    )).all()

    return [{"chunk_id": c.id, "position": c.position, "heading": c.heading,
             "text": c.text, "similarity": round(1 - d, 3)}                   # blank 5: distance -> similarity
            for c, d in rows]