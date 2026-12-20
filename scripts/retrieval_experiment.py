"""
Step 20 t3a experiment: which query finds the right resume chunks for a JD?

Scores every chunk of one resume against one job, three ways:
  A  the job's stored vector (search_document, title + JD) - already in the DB
  B  the JD embedded again with the search_query prefix    - would need the worker
  C  the best match among the JD's own chunks               - already in the DB

Prints only position, heading and scores, never chunk text (a resume is PII).
Run (worker vectors must exist, Ollama on):
    $env:DB_ECHO="false"; python -m scripts.retrieval_experiment RESUME_ID JOB_ID
"""

import asyncio
import sys

import httpx 
from sqlalchemy import select

from app.ai.embeddings import MODEL, job_text
from app.core.config import OLLAMA_URL
from app.database.database import AsyncSessionLocal, engine
from app.models.models import Job, TextChunk


def embed_as(prefix: str, text: str) -> list[float]:
    """One vector for one text, with the prefix we choose (embeddings.embed always uses search_document)."""
    response = httpx.post(f"{OLLAMA_URL}/api/embed",
                          json={"model": MODEL, "input": [prefix + text]}, timeout=60)
    response.raise_for_status()
    return response.json()["embeddings"][0]


def cosine(a,b) -> float:
    """Ollama vectors already have length 1 (step 18), so cosine is just the dot product."""
    return float(sum(x * y for x,y in (zip(a,b))))


async def main(resume_id: int, job_id: int) -> None:
    async with AsyncSessionLocal() as db:
        job = await db.get(Job, job_id)
        resume_chunks = (await db.scalars(
            select(TextChunk).where(TextChunk.resume_id == resume_id).order_by(TextChunk.position))).all() 
        jd_chunks = (await db.scalars(
            select(TextChunk).where(TextChunk.job_id == job_id))).all()
    await engine.dispose()

    # stop early with a clear message insted of a crash
    if job is None or not job.description:
        print(f"Job #{job_id} not found or has no JD.");return
    if not resume_chunks or not jd_chunks:
        print("No chunks yet: run python -m app.cli.chunks first.");return 
    if job.embedding is None or any(c.embedding is None for c in resume_chunks + jd_chunks):
        print("Some vectors are missing: run the worker first."); return

    query_b = embed_as("search_query: ", job_text(job.title, job.description))               # blank 1: the query prefix (with its space)

    rows = []           # (position, heading, A, B, C)
    for c in resume_chunks:
        a = cosine(job.embedding, c.embedding)                                        # blank 2: the job's stored vector
        b = cosine(query_b, c.embedding)
        best = max(cosine(j.embedding,c.embedding) for j in jd_chunks)        # blank 3: best JD chunk for this resume chunk 
        rows.append((c.position, c.heading or "-", a, b,best))

    print(f"Job #{job.id} {job.title!r}: {len(jd_chunks)} JD chunk(s), resume #{resume_id}: {len(rows)} chunks\n")
    print(f"{'#':>3}  {'heading':<26} {'A':>6} {'B':>6} {'C':>6}")
    for pos, heading, a, b, best in rows:
        print(f"{pos:>3}  {heading[:26]:<26} {a:6.3f} {b:6.3f} {best:6.3f}")

    # what each way would hand to the LLM: its top 3
    for name, col in (("A", 2), ("B", 3), ("C", 4)):
        top = sorted(rows, key=lambda r: r[col], reverse=True)[:3]     # blank 4: highest score first
        gap = top[0][col] - sorted(r[col] for r in rows)[len(rows) // 2]  # best minus the middle score: how clearly it stands out
        print(f"\nTop 3 by {name} (gap {gap:.3f}): " + ", ".join(f"#{r[0]} {r[1]}" for r in top))

if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]), int(sys.argv[2])))