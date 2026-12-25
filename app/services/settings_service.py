"""
App-wide settings an admin can change without a deploy (Step 20 t8): models.AppSetting.

ai_enabled:  the AI switch. Off = no Gemini drafts and no Voyage vectors, for everyone,
             until an admin turns it back on. Missing vectors are made later (the next
             upload or job change, or python -m app.cli.vectors).
"""
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import AppSetting, User

AI_ENABLED = "ai_enabled"
AI_OFF_MESSAGE = "AI drafts are turned off for now. Please write this email yourself."


async def ai_enabled(db: AsyncSession) -> bool:
    """Is cloud AI on? No row yet = on (the default)."""
    row = await db.get(AppSetting, AI_ENABLED)
    return True if row is None else bool(row.value)


async def set_ai_enabled(db: AsyncSession, enabled: bool, admin: User) -> bool:
    """Turns cloud AI on or off for everyone; remembers which admin did it."""
    row = await db.get(AppSetting, AI_ENABLED)
    if row is None:
        row = AppSetting(key=AI_ENABLED)
        db.add(row)
    row.value, row.updated_by = enabled, admin.id
    await db.commit()
    return enabled


async def require_ai(db: AsyncSession) -> None:
    """For routes that need the AI: 503 while it is switched off."""
    if not await ai_enabled(db):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, AI_OFF_MESSAGE)
