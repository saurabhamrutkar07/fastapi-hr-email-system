"""
AI email drafts API (Step 20 t4). Every route needs a signed-in user.

- POST /drafts        {job_id}: queue a draft for this job from my active resume (the
                      server writes it in the background); asking again while it waits returns the same one
- GET  /drafts/latest?job_id=  my newest draft for this job (or null), so the page shows it again
- GET  /drafts/{id}   my draft: its status, then the email, its warnings and the pieces it cites

The rules live in app/services/draft_service.py.
"""
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user
from app.database.database import get_db
from app.models.models import User
from app.schemas.drafts import DraftRequest, DraftResponse
from app.services import draft_service

router = APIRouter(dependencies=[Depends(get_current_user)])


@router.post("", response_model=DraftResponse, status_code=status.HTTP_202_ACCEPTED)
async def request_draft(payload: DraftRequest, background: BackgroundTasks,
                        current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """202: accepted, not written yet. Poll GET /drafts/{id} until status is done or failed."""
    return await draft_service.request_draft(db, current_user, payload.job_id, background)


@router.get("/latest", response_model=Optional[DraftResponse])
async def latest_draft(job_id: int, current_user: User = Depends(get_current_user),
                       db: AsyncSession = Depends(get_db)):
    """My newest draft for this job, or null. Must come before /{draft_id}, or "latest" is read as an id (422)."""
    return await draft_service.latest_draft(db, current_user, job_id)


@router.get("/{draft_id}", response_model=DraftResponse)
async def get_draft(draft_id: int, current_user: User = Depends(get_current_user),
                    db: AsyncSession = Depends(get_db)):
    return await draft_service.get_draft(db, current_user, draft_id)
