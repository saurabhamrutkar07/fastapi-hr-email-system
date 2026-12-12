"""
AI uploads (app/api/extractions.py).

ExtractionResponse: one upload as the API returns it, to its uploader or an admin
AiStatus:           is the laptop worker on right now?
"""
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel

from app.models.models import EXTRACTION_STATUSES

# queued, processing, done, failed, submitted, approved, rejected, discarded: the list the database checks
ExtractionStatus = Literal[EXTRACTION_STATUSES]


class ExtractionResponse(BaseModel):
    id: int
    status: ExtractionStatus
    file_names: list[str] = []          # what the files were called on the uploader's device
    text: Optional[str] = None          # or the pasted text
    uploaded_by: str                    # the uploader's name (admins see everyone's uploads)
    uploaded_by_me: bool
    error: Optional[str] = None         # why the AI couldn't read it
    reject_reason: Optional[str] = None
    created_at: datetime
    finished_at: Optional[datetime] = None


class AiStatus(BaseModel):
    online: bool
    last_seen: Optional[datetime] = None    # when a worker last asked for work
