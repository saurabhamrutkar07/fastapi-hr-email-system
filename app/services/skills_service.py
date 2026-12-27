"""
Job skills read by the AI (Step 21, skill extraction), made on the server.
Same pattern as the vectors (embedding_service.py).

jobs_to_read:        jobs whose skills are missing or were read by an older prompt
save_skills:         saves them only if the job's title and JD haven't changed since they were read
read_missing_skills: reads and saves up to `limit` jobs, one Gemini call each
read_missing_skills_quietly: the same for BackgroundTasks; a failure is logged, the next run retries

No AI consent needed (only the JD goes out, scrubbed); the AI switch stops it.
Until a job's skills are read, the match score uses the plain list (app/ai/skills.py).
"""

import asyncio

import httpx
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.skill_extraction import PROMPT_VERSION, read_skills
from app.database.database import AsyncSessionLocal
from app.models.models import Job
from app.services.settings_service import ai_enabled
from common.Logger import Logger

logger = Logger.get_logger()

ROUND = 10      # jobs per run = Gemini calls per run (the free plan allows ~500 a day for the whole app)


async def jobs_to_read(db: AsyncSession, limit: int = ROUND) -> list[dict]:
    """Up to `limit` jobs with a JD whose skills need reading, oldest first, as {job_id, title, jd}."""
    rows = (await db.execute(
        select(Job.id, Job.title, Job.description)
        .where(Job.status != "rejected",                                    # rejected jobs are never matched
               Job.description.is_not(None), Job.description != "",         # no JD: nothing to read
               or_(Job.skills_model.is_(None),                                  # never read
                   ~Job.skills_model.endswith(f"/{PROMPT_VERSION}")))        # read by an older prompt
        .order_by(Job.id)
        .limit(limit)
    )).all()
    return [{"job_id": r.id, "title": r.title, "jd": r.description} for r in rows]


async def save_skills(db: AsyncSession, items: list[dict]) -> int:
    """Saves each job's skills unless the job changed or went away; returns how many were saved."""
    if not items:
        return 0
    ids = [item["job_id"] for item in items]
    jobs = {job.id: job for job in (await db.scalars(select(Job).where(Job.id.in_(ids)))).all()}

    saved = 0
    for item in items:
        job = jobs.get(item["job_id"])
        if job is None:
            continue                                                        # deleted since
        if job.title != item["title"] or job.description != item["jd"]:    # edited since it was read
            continue                                                        # the next run reads the new text
        job.skills, job.skills_model = item["skills"], item["model"]
        saved += 1
    await db.commit()
    return saved


async def read_missing_skills(db: AsyncSession, limit: int = ROUND) -> int:
    """
    Reads the skills of up to `limit` jobs with Gemini and saves them. A job where nothing
    passes the check is saved with empty lists, so it isn't read again and again.
    Raises if Gemini fails; the jobs read before the failure are still saved.
    """
    items = []
    try:
        for job in await jobs_to_read(db, limit):
            # read_skills() is a blocking HTTP call (and may wait on a 429): run it off the event loop
            result = await asyncio.to_thread(read_skills, job["title"], job["jd"])
            items.append({**job, **result})
    finally:
        saved = await save_skills(db, items)
    return saved


async def read_missing_skills_quietly() -> None:
    """
    For BackgroundTasks, after a job is added, edited or approved from an AI Upload: its own
    DB session (the request's is closed by then). If Gemini is busy, the skills stay empty,
    the match uses the plain list, and the next run (or app.cli.skills) reads them.
    """
    async with AsyncSessionLocal() as db:
        if not await ai_enabled(db):                               # AI switched off: the next run after it is on catches up
            logger.info("Skills skipped: AI is switched off")
            return
        try:
            saved = await read_missing_skills(db)
            logger.info(f"Skills read for {saved} job(s)")
        except (httpx.HTTPError, ValueError) as error:                      # ValueError covers a reply that isn't valid JSON
            logger.warning(f"Skills not read this time, the next run retries: {error}")
