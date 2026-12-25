"""
The AI switch (Step 20 t8).

- GET /ai/status   anyone signed in: is AI on? (the frontend hides the draft box when it's off)
- PUT /ai/status   admins only: {enabled: true/false} turns Gemini drafts and Voyage vectors on or off

The rules live in app/services/settings_service.py.
"""
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user, require_admin
from app.database.database import get_db
from app.models.models import User
from app.schemas.ai import AIStatus
from app.services import settings_service

router = APIRouter(dependencies=[Depends(get_current_user)])


@router.get("/status", response_model=AIStatus)
async def get_status(db: AsyncSession = Depends(get_db)):
    return AIStatus(enabled=await settings_service.ai_enabled(db))


@router.put("/status", response_model=AIStatus)
async def set_status(payload: AIStatus, admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    return AIStatus(enabled=await settings_service.set_ai_enabled(db, payload.enabled, admin))
