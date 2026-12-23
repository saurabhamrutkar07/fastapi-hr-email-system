"""
AI email drafts (app/api/drafts.py).

DraftRequest:  which job to write a draft for (the user's active resume is used)
DraftResponse: one draft as its owner sees it, while it waits and once it's written
"""
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel

from app.models.models import DRAFT_STATUSES

DraftStatus = Literal[DRAFT_STATUSES]          # queued, processing, done, failed: the list the database checks


class DraftRequest(BaseModel):
    job_id: int


class DraftPiece(BaseModel):
    """One resume piece the model was given, as [cN] in the draft (N = its place in the list, from 1)."""
    chunk_id: int
    heading: Optional[str] = None
    text: str


class DraftResponse(BaseModel):
    id: int
    job_id: int
    status: DraftStatus
    error: Optional[str] = None           # why it failed
    subject: Optional[str] = None
    body: Optional[str] = None            # with [cN] marks, for the review
    email: Optional[str] = None           # what HR would get: body without the marks
    problems: list[str] = []              # the checks' warnings
    pieces: list[DraftPiece] = []
    created_at: datetime
    finished_at: Optional[datetime] = None
