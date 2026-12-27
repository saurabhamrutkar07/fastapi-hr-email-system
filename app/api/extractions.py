"""
AI uploads API (app/api/extractions.py). Every route needs a signed-in user.

- POST /extractions          upload screenshots or a PDF ("files"), or paste text ("text"); queued for the AI
- GET  /extractions          my uploads, newest first (admins see everyone's); ?status=
- GET  /extractions/ai-status   is the laptop worker on? (so the page can say "AI offline")
- GET  /extractions/{id}     one upload with what the AI found: its uploader or an admin, 404 for anyone else
- PUT  /extractions/{id}/result    fix what the AI found (while it's "done")
- POST /extractions/{id}/submit    send it to an admin to approve
- POST /extractions/{id}/discard   throw it away

Admins only:
- GET  /extractions/{id}/preview   what approving would save, and what is already saved
- POST /extractions/{id}/approve   save its HRs, company and job
- POST /extractions/{id}/reject    with a reason; final

The rules themselves live in app/services/extraction_service.py.
"""
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user, require_admin
from app.database.database import get_db
from app.models.models import User
from app.schemas.extractions import (AiStatus, ApprovalResult, ExtractionDetail, ExtractionResponse,
                                     ExtractionStatus, ResultEdit, ReviewPreview)
from app.schemas.jobs import RejectRequest
from app.services import (consent_service, embedding_service, extraction_service, server_reader, settings_service,
                          skills_service)

AI_UPLOAD_OFF = "AI Upload is turned off for now. Please add the HR or the job yourself."

router = APIRouter(dependencies=[Depends(get_current_user)])


@router.post("", response_model=ExtractionResponse, status_code=status.HTTP_201_CREATED)
async def upload(
    background: BackgroundTasks,
    files: list[UploadFile] = File([]),
    text: Optional[str] = Form(None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Screenshots of one post (1 to 4), one PDF, or pasted text. Gemini on the server reads it
    in seconds (Step 21 t8); with VISION_PROVIDER "ollama" the laptop worker reads it later."""
    await consent_service.require_consent(db, current_user)                  # AI Upload needs a yes (Step 21 t6)
    if server_reader.reads_on_server() and not await settings_service.ai_enabled(db):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, AI_UPLOAD_OFF)
    created = await extraction_service.create_extraction(db, current_user, files, text)
    background.add_task(server_reader.read_waiting_uploads)                  # does nothing when the laptop reads
    return created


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


@router.get("/{extraction_id}", response_model=ExtractionDetail)
async def get_upload(extraction_id: int, current_user: User = Depends(get_current_user),
                     db: AsyncSession = Depends(get_db)):
    return await extraction_service.get_extraction(db, extraction_id, current_user)


@router.put("/{extraction_id}/result", response_model=ExtractionDetail)
async def save_edits(extraction_id: int, edit: ResultEdit, current_user: User = Depends(get_current_user),
                     db: AsyncSession = Depends(get_db)):
    return await extraction_service.save_edits(db, extraction_id, current_user, edit)


@router.post("/{extraction_id}/submit", response_model=ExtractionDetail)
async def submit(extraction_id: int, current_user: User = Depends(get_current_user),
                 db: AsyncSession = Depends(get_db)):
    return await extraction_service.submit(db, extraction_id, current_user)


@router.post("/{extraction_id}/discard", response_model=ExtractionDetail)
async def discard(extraction_id: int, current_user: User = Depends(get_current_user),
                  db: AsyncSession = Depends(get_db)):
    return await extraction_service.discard(db, extraction_id, current_user)


# ---------------------------------------------------------------- admins
@router.get("/{extraction_id}/preview", response_model=ReviewPreview)
async def preview(extraction_id: int, admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    return await extraction_service.preview(db, extraction_id)


@router.post("/{extraction_id}/approve", response_model=ApprovalResult)
async def approve(extraction_id: int, background: BackgroundTasks, admin: User = Depends(require_admin),
                  db: AsyncSession = Depends(get_db)):
    result = await extraction_service.approve(db, extraction_id, admin)
    background.add_task(embedding_service.embed_missing_quietly)     # vectors for the jobs it added (Step 20 t8)
    background.add_task(skills_service.read_missing_skills_quietly)  # and their skills (Step 21)
    return result


@router.post("/{extraction_id}/reject", response_model=ExtractionDetail)
async def reject(extraction_id: int, payload: RejectRequest, admin: User = Depends(require_admin),
                 db: AsyncSession = Depends(get_db)):
    return await extraction_service.reject(db, extraction_id, payload.reason, admin)
