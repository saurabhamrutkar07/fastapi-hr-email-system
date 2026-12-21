"""
Step 20 t4c: one real draft on the laptop, to see how long it takes, whether the
model follows the rules, and whether its facts are right.

The draft holds resume facts, so it goes to a file in ai-runs/ (gitignored) and
the screen shows only time, tokens, citations and problems.
Run (Docker DB on, Ollama on, worker off):
    $env:DB_ECHO="false"; python -m scripts.try_draft RESUME_ID JOB_ID [K]   (K pieces, default DRAFT_PIECES = 15)
"""

import asyncio
import sys
import time
from pathlib import Path

from app.ai.drafting import CITE, DRAFT_PIECES, SYSTEM, DraftReply, build_request, check_draft, cite, clean, with_marks
from app.ai.embeddings import embed
from app.ai.providers import OllamaProvider
from app.database.database import AsyncSessionLocal, engine
from app.models.models import Company, Job
from app.services.retrieval_service import match_chunks

OUT = Path("ai-runs")


async def main(resume_id: int, job_id: int, k: int = DRAFT_PIECES) -> None:
    async with AsyncSessionLocal() as db:
        job = await db.get(Job, job_id)
        company = await db.get(Company, job.company_id) if job else None
        pieces = await match_chunks(db, job_id, resume_id, k)                           # blank 1: t3b's function
    await engine.dispose()

    if job is None or not pieces:
        print("No job, or no matching pieces yet: run the chunks backfill and the worker first."); return

    request = build_request(job.title, company.name, job.description or "", pieces)

    started = time.perf_counter()
    reply = OllamaProvider().read(SYSTEM, request, [], DraftReply.model_json_schema())   # blank 2: the rules for the model
    seconds = time.perf_counter() - started

    draft = DraftReply.model_validate_json(reply.raw)                                        # blank 3: JSON text -> DraftReply

    # the code decides the citations: a vector for every sentence and every piece, then cosine
    texts = [s.text for s in draft.sentences]
    vectors = embed(texts + [p["text"] for p in pieces])
    sentence_vectors, piece_vectors = vectors[:len(texts)], vectors[len(texts):]
    scores = [[sum(a * b for a, b in zip(sv, pv)) for pv in piece_vectors] for sv in sentence_vectors]
    sources, unsupported = cite(draft, scores)
    body = with_marks(draft, sources)
    problems = unsupported + check_draft(body, pieces)

    OUT.mkdir(exist_ok=True)
    path = OUT / f"draft_job{job_id}_resume{resume_id}_k{k}.txt"
    path.write_text(
        f"SUBJECT: {draft.subject}\n\n"
        f"--- with citations (for you) ---\n{body}\n\n"
        f"--- what HR gets ---\n{clean(body)}\n\n"                       # blank 5: without the [cN] marks
        "--- the pieces it was given ---\n"
        + "\n".join(f"[c{n}] ({p['heading'] or 'Header'}) {p['text']}" for n, p in enumerate(pieces, 1)),
        encoding="utf-8")

    cited = sorted({int(n) for n in CITE.findall(body)})
    print(f"{reply.model}: {seconds:.1f} s, {reply.tokens_in} tokens in, {reply.tokens_out} out")
    print(f"pieces given: {len(pieces)}, cited: {', '.join(f'c{n}' for n in cited) or 'none'}")
    for i, (sentence, row, nums) in enumerate(zip(draft.sentences, scores, sources), 1):   # scores only, never the text
        print(f"  s{i}: fact={'yes' if sentence.states_fact else 'no '}  best {max(row):.2f}  cites {nums or '-'}")
    print("problems:", problems or "none")
    print(f"draft written to {path} (it holds resume facts: read it, don't paste it)")


if __name__ == "__main__":
    asyncio.run(main(*(int(a) for a in sys.argv[1:4])))      # resume id, job id, and k if given