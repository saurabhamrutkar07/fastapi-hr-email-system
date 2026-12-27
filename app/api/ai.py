"""
The AI switch (Step 20 t8) and each user's AI consent (Step 21 t6).

- GET    /ai/status    anyone signed in: is AI on? (the frontend hides the draft box when it's off)
- PUT    /ai/status    admins only: {enabled: true/false} turns Gemini drafts, AI Upload and Voyage vectors on or off;
                       turning it on reads the AI uploads that waited (Step 21 t8)
- GET    /ai/consent   my answer to the AI terms
- POST   /ai/consent   I agree to the current terms
- DELETE /ai/consent   I take it back: waiting drafts stop, my resume vectors are deleted

The rules live in app/services/settings_service.py and app/services/consent_service.py.
"""
from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user, require_admin
from app.database.database import get_db
from app.models.models import User
from app.schemas.ai import AIConsentStatus, AIStatus
from app.services import consent_service, server_reader, settings_service

router = APIRouter(dependencies=[Depends(get_current_user)])


@router.get("/status", response_model=AIStatus)
async def get_status(db: AsyncSession = Depends(get_db)):
    return AIStatus(enabled=await settings_service.ai_enabled(db))


@router.put("/status", response_model=AIStatus)
async def set_status(payload: AIStatus, background: BackgroundTasks, admin: User = Depends(require_admin),
                     db: AsyncSession = Depends(get_db)):
    enabled = await settings_service.set_ai_enabled(db, payload.enabled, admin)
    if enabled:
        background.add_task(server_reader.read_waiting_uploads)     # uploads that waited while it was off
    return AIStatus(enabled=enabled)


@router.get("/consent", response_model=AIConsentStatus)
async def get_consent(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await consent_service.consent_status(db, current_user)


@router.post("/consent", response_model=AIConsentStatus)
async def give_consent(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await consent_service.grant(db, current_user)


@router.delete("/consent", response_model=AIConsentStatus)
async def withdraw_consent(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await consent_service.withdraw(db, current_user)
