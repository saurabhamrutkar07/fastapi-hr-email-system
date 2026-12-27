"""
The queue the laptop worker pulls from (app/api/worker.py).

claim:   the oldest queued upload, locked with FOR UPDATE SKIP LOCKED so two
         workers never get the same one, and held with a 5-minute lease
renew:   the worker says "still reading" every minute, pushing the lease on
result:  the AI's answer, checked again here (never trust input, even our own
         worker's), then the upload is ready for its uploader to check
fail:    tried again up to 3 times in all, then marked failed with the reason

A lease that runs out (the laptop was closed mid-job) lets another claim
take the upload again; that counts as one of its 3 tries.
"""
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from pydantic import ValidationError
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.extraction import check
from app.ai.extractor import not_in_text
from app.core.s3_storage import s3_storage
from app.models.models import ExtractionJob, WorkerToken

LEASE = timedelta(minutes=5)
MAX_ATTEMPTS = 3
LINK_SECONDS = 10 * 60          # how long a file's download link works

# Read from a picture (a screenshot or a scanned PDF): there is no text to check the emails
# against, and in the t2 eval Gemini dropped one letter from an email (Step 21 t8)
PICTURES = ("images", "pdf-scan")
CHECK_PICTURE_EMAILS = "Read from a picture: check each email against the screenshot, letter by letter."


def now() -> datetime:
    return datetime.now(timezone.utc)


def lease_seconds() -> dict:
    return {"lease_seconds": int(LEASE.total_seconds())}


def give_up(job: ExtractionJob, reason: str) -> None:
    job.status, job.error, job.finished_at = "failed", reason[:500], now()
    job.locked_at = None


# ---------------------------------------------------------------- taking a job
async def claim(db: AsyncSession, worker: WorkerToken, gave_up: list[int] | None = None) -> dict | None:
    """The oldest upload waiting for the AI, or one whose worker stopped renewing. None if there is none.
    gave_up: the ids of uploads failed here for good (their uploader gets an email) are added to it."""
    while True:
        job = (await db.execute(
            select(ExtractionJob)
            .where(or_(ExtractionJob.status == "queued",
                       and_(ExtractionJob.status == "processing", ExtractionJob.locked_at < now() - LEASE)))
            .order_by(ExtractionJob.created_at, ExtractionJob.id)
            .with_for_update(skip_locked=True)
            .limit(1)
        )).scalar_one_or_none()
        if job is None:
            return None
        if job.attempts >= MAX_ATTEMPTS:            # its last worker stopped too: don't loop forever
            give_up(job, "The AI stopped 3 times while reading this upload.")
            await db.commit()
            if gave_up is not None:
                gave_up.append(job.id)
            continue
        job.status, job.locked_at, job.locked_by = "processing", now(), worker.name
        job.attempts += 1
        job.error = None
        await db.commit()
        files = [{"name": name, "url": s3_storage.generate_presigned_url(key, expires_in=LINK_SECONDS)}
                 for name, key in zip(job.file_names or [], job.file_keys or [])]
        return {"id": job.id, "text": job.text, "files": files, **lease_seconds()}


async def held(db: AsyncSession, job_id: int, worker: WorkerToken) -> ExtractionJob:
    """The job, if this worker is still the one reading it. 409 if it finished or another worker took it."""
    job = (await db.execute(
        select(ExtractionJob).where(ExtractionJob.id == job_id).with_for_update()
    )).scalar_one_or_none()
    if job is None or job.status != "processing" or job.locked_by != worker.name:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This upload isn't yours to work on any more.")
    return job


# ---------------------------------------------------------------- while reading, and after
async def renew(db: AsyncSession, job_id: int, worker: WorkerToken) -> dict:
    job = await held(db, job_id, worker)
    job.locked_at = now()
    await db.commit()
    return lease_seconds()


async def save_result(db: AsyncSession, job_id: int, worker: WorkerToken, payload) -> dict:
    job = await held(db, job_id, worker)
    try:
        extraction, warnings = check(payload.raw)
    except ValidationError:
        return await record_failure(db, job, "The AI's answer was not in the expected shape.")
    text = job.text or (payload.source_text if payload.source_kind == "pdf-text" else None)
    if text:
        warnings += not_in_text(extraction, text)
    elif payload.source_kind in PICTURES and any(c.email for c in extraction.contacts):
        warnings.append(CHECK_PICTURE_EMAILS)       # no text to check against: one wrong letter would bounce
    job.status, job.locked_at, job.finished_at = "done", None, now()
    job.raw, job.result, job.warnings = payload.raw, extraction.model_dump(), warnings
    job.model, job.prompt_version, job.source_kind = payload.model, payload.prompt_version, payload.source_kind
    job.tokens_in, job.tokens_out, job.seconds = payload.tokens_in, payload.tokens_out, payload.seconds
    await db.commit()
    return {"status": job.status}


async def record_failure(db: AsyncSession, job: ExtractionJob, reason: str) -> dict:
    """Back in the queue for another try, or failed for good after the last one."""
    if job.attempts >= MAX_ATTEMPTS:
        give_up(job, reason)
    else:
        job.status, job.locked_at, job.error = "queued", None, reason[:500]
    await db.commit()
    return {"status": job.status}


async def fail(db: AsyncSession, job_id: int, worker: WorkerToken, reason: str) -> dict:
    return await record_failure(db, await held(db, job_id, worker), reason)
