"""
Saves the chunks of a resume or a job description (Step 20, RAG).

A resume's text comes from its PDF (pypdfium2, no AI); a job's from its JD.
Every save replaces that owner's chunks, so old chunks never describe new
text. The laptop worker fills in the vectors later, like jobs.embedding.
Nothing here commits: the caller saves chunks in the same transaction as
the resume or job, so both are written or neither is.
"""
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.chunking import chunk_text
from app.ai.inputs import from_pdf
from app.models.models import TextChunk



def resume_text(pdf:bytes) -> str:
    """The words in a resume PDF; "" for a scanned PDF (pictures only) or one we can't open."""
    try:
        source = from_pdf("resume.pdf", pdf)
    except ValueError:
        return ""
    return source.text              # empty for "pdf-scan": no words to cut


async def replace_chunks(db: AsyncSession, text: str | None, *, resume_id: int | None = None, 
                         job_id: int | None = None) -> int:
    """Deletes the resume's or job's chunks and adds new ones cut from `text`. Returns how many."""
    if (resume_id is None) == (job_id is None):
        raise ValueError("Give exactly one of resume_id or job_id")
    owner = TextChunk.resume_id == resume_id if resume_id is not None else TextChunk.job_id == job_id
    await db.execute(delete(TextChunk).where(owner))
    chunks = chunk_text(text) if text else []
    db.add_all(
        TextChunk(resume_id=resume_id, job_id=job_id,position=i,heading=c.heading, text=c.text)
        for i,c in enumerate(chunks)
    )
    return len(chunks)

