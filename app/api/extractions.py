"""
AI uploads API (app/api/extractions.py). Every route needs a signed-in user.

- POST /extractions          upload screenshots or a PDF ("files"), or paste text ("text"); queued for the AI
- GET  /extractions          my uploads, newest first (admins see everyone's); ?status=
- GET  /extractions/ai-status   is the laptop worker on? (so the page can say "AI offline")
- GET  /extractions/{id}     one upload: its uploader or an admin, 404 for anyone else

The rules themselves live in app/services/extraction_service.py.
"""
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user
from app.database.database import get_db
from app.models.models import User
from app.schemas.extractions import AiStatus, ExtractionResponse, ExtractionStatus
from app.services import extraction_service

router = APIRouter(dependencies=[Depends(get_current_user)])


@router.post("", response_model=ExtractionResponse, status_code=status.HTTP_201_CREATED)
async def upload(
    files: list[UploadFile] = File([]),
    text: Optional[str] = Form(None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Screenshots of one post (1 to 4), one PDF, or pasted text. The laptop worker reads it later."""
    return await extraction_service.create_extraction(db, current_user, files, text)


@router.get("", response_model=list[ExtractionResponse])
async def list_uploads(
    status_filter: Optional[ExtractionStatus] = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await extraction_service.list_extractions(db, current_user, status_filter, limit, offset)


# Before /{extraction_id}: routes are matched in order, and "ai-status" isn't a number (that would be a 422)
@router.get("/ai-status", response_model=AiStatus)
async def ai_status(db: AsyncSession = Depends(get_db)):
    return await extraction_service.ai_status(db)


@router.get("/{extraction_id}", response_model=ExtractionResponse)
async def get_upload(extraction_id: int, current_user: User = Depends(get_current_user),
                     db: AsyncSession = Depends(get_db)):
    return await extraction_service.get_extraction(db, extraction_id, current_user)