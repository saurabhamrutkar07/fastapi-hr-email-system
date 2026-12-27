"""
How well my resume fits a job (Step 20 t5): from skills, not vectors (see app/ai/skills.py).
The job's skills come from the AI when it has read them (Step 21), else from the plain list.
No AI call here: the resume's text is already in its chunks (Step 20 t2) and never leaves.
"""

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embeddings import  job_text
from app.ai.skills import match_skills
from app.models.models import TextChunk, User, UserResume
from app.services.job_service import find_job


async def match_for_job(db:AsyncSession, user: User, job_id:int) -> dict:
    """The skills match between this job and the user's active resume."""
    job, _ = await find_job(db, job_id, user)

    resume_id = await db.scalar(
        select(UserResume.id).where(UserResume.user_id == user.id, UserResume.is_active == True))
    if resume_id is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Upload a resume first: the match is worked out from it.")

    text = (await db.scalars(
        select(TextChunk.text)
        .where(TextChunk.resume_id == resume_id)
        .order_by(TextChunk.position))).all()
    resume = "\n".join(text)

    return match_skills(job_text(job.title, job.description), resume, job.skills)   # None until the AI has read it
