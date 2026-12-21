"""
AI email drafts (Step 20 t4): the user asks for a draft for a job, the laptop
worker writes it, the user reads and edits it. The table is the queue
(models.EmailDraft), like AI uploads.
"""

from datetime import timedelta

from fastapi import HTTPException, status
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.drafting import DRAFT_PIECES, DraftReply, check_draft, clean, with_marks
from app.models.models import Company, EmailDraft, Job, User, UserResume, WorkerToken
from app.services.job_service import find_job
from app.services.retrieval_service import match_chunks
from app.services.worker_service import MAX_ATTEMPTS, now

WAITING = ("queued", "processing")      # a draft the worker hasn't finished yet
DRAFT_LEASE = timedelta(minutes=10)     # t4c: a draft takes 2-4 minutes on the laptop, so no renewing is needed


def to_dict(draft: EmailDraft) -> dict:
    """What the user sees: the draft with its [cN] marks, the clean email HR would get, and the warnings."""
    return {"id": draft.id, "job_id": draft.job_id, "status": draft.status, "error": draft.error,
            "subject": draft.subject, "body": draft.body,
            "email": clean(draft.body) if draft.body else None,
            "problems": draft.problems or [], "pieces": draft.pieces or [],
            "created_at": draft.created_at, "finished_at": draft.finished_at}


async def request_draft(db: AsyncSession, user: User, job_id: int) -> dict:
    """Queues a draft for this job from the user's active resume (or returns the one already waiting)."""
    await find_job(db, job_id, user)                                            # 404 if they can't see it

    resume_id = await db.scalar(
        select(UserResume.id).where(UserResume.user_id == user.id, UserResume.is_active == True))   # blank 1
    if resume_id is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Upload a resume first: the draft is written from it.")

    if not await match_chunks(db, job_id, resume_id, k=1):                      # no vectors yet for the job or the resume
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "The AI hasn't read this job or your resume yet. Try again in a few minutes.")

    waiting = await db.scalar(select(EmailDraft).where(
        EmailDraft.user_id == user.id, EmailDraft.job_id == job_id,
        EmailDraft.resume_id == resume_id, EmailDraft.status.in_(WAITING)))      # blank 2: not finished yet
    if waiting is not None:
        return to_dict(waiting)                                                 # asked twice: the same draft, not a second one

    draft = EmailDraft(user_id=user.id, job_id=job_id, resume_id=resume_id)
    db.add(draft)
    await db.commit()                                                           # blank 3: save it for real
    await db.refresh(draft)                                                     # read back id, status, created_at
    return to_dict(draft)


async def get_draft(db: AsyncSession, user: User, draft_id: int) -> dict:
    """The user's own draft; 404 for anyone else's (not 403, so nobody learns which ids exist)."""
    draft = await db.get(EmailDraft, draft_id)                                    # blank 4
    if draft is None or draft.user_id != user.id:                                # blank 5: only the owner
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Draft not found.")
    return to_dict(draft)

# ---------------------------------------------------------------- the laptop worker's side
# Same queue rules as AI uploads (worker_service): FOR UPDATE SKIP LOCKED, a lease, 3 tries.

def give_up(draft: EmailDraft, reason: str) -> None:
    draft.status, draft.error, draft.finished_at, draft.locked_at = "failed", reason[:500], now(), None


async def claim_draft(db: AsyncSession, worker: WorkerToken) -> dict | None:
    """The oldest draft waiting (or one whose worker stopped), with the job and the resume pieces. None if none."""
    while True:
        draft = (await db.execute(
            select(EmailDraft)
            .where(or_(EmailDraft.status == "queued",
                       and_(EmailDraft.status == "processing", EmailDraft.locked_at < now() - DRAFT_LEASE)))
            .order_by(EmailDraft.created_at, EmailDraft.id)
            .with_for_update(skip_locked=True)
            .limit(1)
        )).scalar_one_or_none()
        if draft is None:
            return None
        if draft.attempts >= MAX_ATTEMPTS:
            give_up(draft, "The AI stopped 3 times while writing this draft.")
            await db.commit()
            continue
        job, company = (await db.execute(
            select(Job, Company.name).join(Company, Company.id == Job.company_id).where(Job.id == draft.job_id))).one()
        pieces = await match_chunks(db, draft.job_id, draft.resume_id, DRAFT_PIECES)
        if not pieces:                              # the job's text or the resume changed since it was asked for
            give_up(draft, "The job or the resume changed and the AI hasn't read it yet. Ask again in a few minutes.")
            await db.commit()
            continue
        draft.status, draft.locked_at, draft.locked_by, draft.error = "processing", now(), worker.name, None
        draft.attempts += 1
        draft.pieces = [{"chunk_id": p["chunk_id"], "heading": p["heading"], "text": p["text"]} for p in pieces]
        await db.commit()
        return {"id": draft.id, "title": job.title, "company": company, "jd": job.description or "",
                "pieces": draft.pieces}


async def held_draft(db: AsyncSession, draft_id: int, worker: WorkerToken) -> EmailDraft:
    """The draft, if this worker is still the one writing it. 409 if it finished or another worker took it."""
    draft = (await db.execute(select(EmailDraft).where(EmailDraft.id == draft_id).with_for_update())).scalar_one_or_none()
    if draft is None or draft.status != "processing" or draft.locked_by != worker.name:
        raise HTTPException(status.HTTP_409_CONFLICT, "This draft isn't yours to work on any more.")
    return draft


async def fail_draft(db: AsyncSession, draft_id: int, worker: WorkerToken, reason: str) -> dict:
    """Back in the queue for another try, or failed for good after the last one."""
    draft = await held_draft(db, draft_id, worker)
    if draft.attempts >= MAX_ATTEMPTS:
        give_up(draft, reason)
    else:
        draft.status, draft.locked_at, draft.error = "queued", None, reason[:500]
    await db.commit()
    return {"status": draft.status}


async def save_draft(db: AsyncSession, draft_id: int, worker: WorkerToken, payload) -> dict:
    """
    The worker's draft, checked again here: the server builds the body itself from the
    sentences and the citations, and runs the checks on it (never trust input, even our
    own worker's). Then the draft is ready for its owner to review.
    """
    draft = await held_draft(db, draft_id, worker)                                  # blank 1: still this worker's draft? (409 if not)
    if len(payload.sources) != len(payload.sentences):                             # blank 2: one citation list per sentence
        return await fail_draft(db, draft_id, worker, "The worker sent citations that don't match the sentences.")

    reply = DraftReply(subject=payload.subject, sentences=[s.model_dump() for s in payload.sentences])
    body = with_marks(reply, payload.sources)                                       # blank 3: sentences + [cN] marks -> one text

    draft.subject, draft.body = payload.subject, body
    draft.problems = payload.weak + check_draft(body, draft.pieces)                  # blank 4: the checks, run again here
    draft.model, draft.seconds = payload.model, payload.seconds
    draft.status, draft.locked_at, draft.finished_at = "done", None, now()    # blank 5: written and checked
    await db.commit()
    return {"status": draft.status}