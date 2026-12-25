"""
AI email drafts (Step 20 t4): the user asks for a draft for a job, the server
writes it in the background (Step 20 t8: Gemini + Voyage, so the laptop can be off),
the user reads and edits it. The table keeps each draft's status (models.EmailDraft).
"""

import asyncio
from datetime import datetime, timedelta, timezone

from fastapi import BackgroundTasks, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

import httpx

from app.ai.drafting import DRAFT_PIECES, DraftReply, check_draft, clean, with_marks, write
from app.ai.providers import GeminiProvider
from app.core.config import DAILY_DRAFT_LIMIT
from app.database.database import AsyncSessionLocal
from app.models.models import Company, EmailDraft, Job, User, UserResume
from app.services.consent_service import CONSENT_NEEDED, has_consent, require_consent
from app.services.embedding_service import embed_missing
from app.services.job_service import find_job
from app.services.retrieval_service import match_chunks
from app.services.settings_service import AI_OFF_MESSAGE, ai_enabled, require_ai
from app.services.worker_service import MAX_ATTEMPTS, now
from common.Logger import Logger

logger = Logger.get_logger()

WAITING = ("queued", "processing")      # a draft that isn't finished yet
STUCK = timedelta(minutes=3)            # t8: the server writes one in ~10 s; still waiting after 3 min = the server restarted mid-way
IST = timezone(timedelta(hours=5, minutes=30))   # India has no daylight saving, so a fixed offset is exact (no tzdata needed)


def to_dict(draft: EmailDraft) -> dict:
    """What the user sees: the draft with its [cN] marks, the clean email HR would get, and the warnings."""
    return {"id": draft.id, "job_id": draft.job_id, "status": draft.status, "error": draft.error,
            "subject": draft.subject, "body": draft.body,
            "email": clean(draft.body) if draft.body else None,
            "problems": draft.problems or [], "pieces": draft.pieces or [],
            "created_at": draft.created_at, "finished_at": draft.finished_at}


def start_of_today() -> datetime:
    """Midnight today in India (the daily limit resets then), as a timezone-aware datetime."""
    return datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0)


async def check_daily_limit(db: AsyncSession, user: User) -> None:
    """429 once the user has asked for DAILY_DRAFT_LIMIT drafts today. Every new draft counts, failed ones too."""
    used = await db.scalar(select(func.count()).select_from(EmailDraft).where(
        EmailDraft.user_id == user.id, EmailDraft.created_at >= start_of_today()))
    if used >= DAILY_DRAFT_LIMIT:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            f"You've used today's {DAILY_DRAFT_LIMIT} AI drafts. More at midnight (India time).")


async def request_draft(db: AsyncSession, user: User, job_id: int, background: BackgroundTasks) -> dict:
    """
    Queues a draft for this job from the user's active resume and starts writing it in the
    background (after the 202 is sent). Asking again while it waits returns the same draft,
    and starts it again if it got stuck. 503 while an admin has switched AI off,
    429 after today's DAILY_DRAFT_LIMIT new drafts.
    """
    await require_ai(db)
    await require_consent(db, user)                                             # 403 until the user said yes to the AI terms
    await find_job(db, job_id, user)                                            # 404 if they can't see it

    resume_id = await db.scalar(
        select(UserResume.id).where(UserResume.user_id == user.id, UserResume.is_active == True))   # blank 1
    if resume_id is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Upload a resume first: the draft is written from it.")

    waiting = await db.scalar(select(EmailDraft).where(
        EmailDraft.user_id == user.id, EmailDraft.job_id == job_id,
        EmailDraft.resume_id == resume_id, EmailDraft.status.in_(WAITING)))      # blank 2: not finished yet
    if waiting is not None:
        if (waiting.locked_at or waiting.created_at) < now() - STUCK:
            background.add_task(write_in_background, waiting.id)                # the server restarted mid-way: start it again
        return to_dict(waiting)                                                 # asked twice: the same draft, not a second one

    await check_daily_limit(db, user)
    draft = EmailDraft(user_id=user.id, job_id=job_id, resume_id=resume_id)
    db.add(draft)
    await db.commit()
    await db.refresh(draft)                                                     # read back id, status, created_at
    background.add_task(write_in_background, draft.id)
    return to_dict(draft)


async def get_draft(db: AsyncSession, user: User, draft_id: int) -> dict:
    """The user's own draft; 404 for anyone else's (not 403, so nobody learns which ids exist)."""
    draft = await db.get(EmailDraft, draft_id)                                    # blank 4
    if draft is None or draft.user_id != user.id:                                # blank 5: only the owner
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Draft not found.")
    return to_dict(draft)


async def latest_draft(db: AsyncSession, user: User, job_id: int) -> dict | None:
    """
    My newest draft for this job from my active resume, so the Send page shows it again
    when I come back: no AI call, nothing counted against the daily limit. None if there's none.
    A stuck one is left out: asking again (POST) restarts it instead of making a new one.
    """
    await find_job(db, job_id, user)
    draft = await db.scalar(
        select(EmailDraft)
        .join(UserResume, UserResume.id == EmailDraft.resume_id)
        .where(EmailDraft.user_id == user.id, EmailDraft.job_id == job_id,
               UserResume.is_active == True)
        .order_by(EmailDraft.id.desc())
        .limit(1))
    if draft is None:
        return None
    if draft.status in WAITING and (draft.locked_at or draft.created_at) < now() - STUCK:
        return None
    return to_dict(draft)

# ---------------------------------------------------------------- the server writes it (Step 20 t8)

def give_up(draft: EmailDraft, reason: str) -> None:
    draft.status, draft.error, draft.finished_at, draft.locked_at = "failed", reason[:500], now(), None


def reason(error: Exception) -> str:
    """What the user reads when a draft failed. Busy or briefly down (429/5xx): try later, no Google URL."""
    if isinstance(error, httpx.HTTPStatusError) and error.response.status_code in GeminiProvider.RETRY:
        return "The AI is busy right now. Try again in a few minutes."
    if isinstance(error, httpx.TimeoutException):
        return "The AI took too long to answer. Try again in a few minutes."
    return f"The AI couldn't write this draft: {error}"[:500]


async def start(db: AsyncSession, draft_id: int) -> EmailDraft | None:
    """Marks the draft as being written. None if it is done, gone, or already being written right now."""
    draft = (await db.execute(
        select(EmailDraft).where(EmailDraft.id == draft_id).with_for_update(skip_locked=True))).scalar_one_or_none()
    if draft is None or draft.status not in WAITING:
        return None
    if not await ai_enabled(db):                            # switched off after it was asked for
        give_up(draft, AI_OFF_MESSAGE)
        await db.commit()
        return None
    if not await has_consent(db, await db.get(User, draft.user_id)):    # took consent back after asking
        give_up(draft, CONSENT_NEEDED)
        await db.commit()
        return None
    if draft.status == "processing" and draft.locked_at and draft.locked_at > now() - STUCK:
        return None                                         # another run is writing it (asked twice quickly)
    if draft.attempts >= MAX_ATTEMPTS:
        give_up(draft, "The AI stopped 3 times while writing this draft.")
        await db.commit()
        return None
    draft.status, draft.locked_at, draft.locked_by, draft.error = "processing", now(), "server", None
    draft.attempts += 1
    await db.commit()
    return draft


async def write_now(db: AsyncSession, draft: EmailDraft) -> None:
    """Finds the pieces (making missing vectors first), has the AI write, checks it, saves it as done."""
    job, company = (await db.execute(
        select(Job, Company.name).join(Company, Company.id == Job.company_id).where(Job.id == draft.job_id))).one()
    pieces = await match_chunks(db, draft.job_id, draft.resume_id, DRAFT_PIECES)
    if not pieces:                                          # the job or the resume has no vectors yet: make them now
        await embed_missing(db)
        pieces = await match_chunks(db, draft.job_id, draft.resume_id, DRAFT_PIECES)
    if not pieces:
        raise ValueError("this job or your resume has no text the AI can read")

    user = await db.get(User, draft.user_id)
    draft.pieces = [{"chunk_id": p["chunk_id"], "heading": p["heading"], "text": p["text"]} for p in pieces]
    names = [user.name] if user.name else []
    result = await asyncio.to_thread(write, job.title, company, job.description or "", draft.pieces, names=names)

    reply = DraftReply(subject=result["subject"], sentences=result["sentences"])
    body = with_marks(reply, result["sources"])
    draft.subject, draft.body = result["subject"][:200], body
    draft.problems = result["weak"] + check_draft(body, draft.pieces)
    draft.model, draft.seconds = result["model"], result["seconds"]
    draft.status, draft.locked_at, draft.finished_at = "done", None, now()
    await db.commit()


async def write_in_background(draft_id: int) -> None:
    """
    For BackgroundTasks: its own DB session (the request's is closed by then). Anything
    that goes wrong ends the draft as failed with a reason, never leaves it spinning.
    """
    async with AsyncSessionLocal() as db:
        draft = await start(db, draft_id)
        if draft is None:
            return
        try:
            await write_now(db, draft)
        except Exception as error:                          # a background task has nobody to raise to
            logger.warning(f"Draft #{draft_id} failed: {error!r}")
            await db.rollback()
            draft = await db.get(EmailDraft, draft_id)
            give_up(draft, reason(error))
            await db.commit()
