"""
AI consent (Step 21 t6): a user says yes or no to the AI terms, and every AI feature
asks here first.

The ai_consents table is a log: each yes (granted) or no (withdrawn) is a new row and
old rows are never changed, so we can always show who agreed to which terms and when.
The user's newest row is their answer now. New terms (TERMS_VERSION "v2") need a new yes.

Needs consent:  AI drafts, AI Upload (screenshots), vectors of the user's resume.
Stays open:     the match score (plain word matching on our server, no AI call).
"""
from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import AiConsent, EmailDraft, TextChunk, User, UserResume
from app.services.worker_service import now

TERMS_VERSION = "v1"
CONSENT_NEEDED = "Turn on AI features first: read what is sent to the AI and agree, here or in Settings."
WITHDRAWN = "You turned AI features off, so this draft was stopped."


async def newest(db: AsyncSession, user: User) -> AiConsent | None:
    """The user's latest answer (None if they never answered)."""
    return await db.scalar(
        select(AiConsent).where(AiConsent.user_id == user.id)
        .order_by(AiConsent.id.desc())                  # newest first (ids only grow; the index is user_id, id)
        .limit(1))


async def has_consent(db: AsyncSession, user: User) -> bool:
    """True only if their latest answer is a yes to the current terms."""
    row = await newest(db, user)
    return row is not None and row.action == "granted" and row.terms_version == TERMS_VERSION


async def require_consent(db: AsyncSession, user: User) -> None:
    """403 for an AI feature until the user has said yes."""
    if not await has_consent(db, user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, CONSENT_NEEDED)


async def consent_status(db: AsyncSession, user: User) -> dict:
    row = await newest(db, user)
    return {"granted": await has_consent(db, user), "terms_version": TERMS_VERSION,
            "answered_at": row.created_at if row else None}


async def grant(db: AsyncSession, user: User) -> dict:
    """Yes to the current terms. Saying yes twice adds no second row."""
    if not await has_consent(db, user):
        db.add(AiConsent(user_id=user.id, action="granted", terms_version=TERMS_VERSION))
        await db.commit()
    return await consent_status(db, user)


async def withdraw(db: AsyncSession, user: User) -> dict:
    """
    No from now on: a withdrawn row, the user's waiting drafts are stopped (nothing more goes
    to Gemini), and their resume vectors are deleted (the chunk text stays: it never leaves our
    server). Finished drafts stay: they are plain text here now. Saying yes again later makes
    the vectors again (embed_missing finds the empty ones).
    """
    from app.services.draft_service import WAITING     # here, not at the top: draft_service imports this file

    row = await newest(db, user)
    if row is None or row.action == "withdrawn":
        return await consent_status(db, user)          # nothing to take back
    db.add(AiConsent(user_id=user.id, action="withdrawn", terms_version=TERMS_VERSION))

    await db.execute(
        update(EmailDraft)
        .where(EmailDraft.user_id == user.id, EmailDraft.status.in_(WAITING))
        .values(status="failed", error=WITHDRAWN, finished_at=now(), locked_at=None))

    my_resumes = select(UserResume.id).where(UserResume.user_id == user.id)
    await db.execute(
        update(TextChunk)
        .where(TextChunk.resume_id.in_(my_resumes))
        .values(embedding=None, embedding_model=None))  # forget the vector
    await db.commit()
    return await consent_status(db, user)
