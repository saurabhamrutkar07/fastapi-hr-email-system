"""
The laptop worker's API (app/api/worker.py).

WorkerJob:     an upload the worker claimed: pasted text, or links to download its files
LeaseResponse: how long the worker may keep the job before it must renew
WorkerResult:  what the AI found, sent back by the worker
WorkerFailure: why the worker couldn't read an upload
"""
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.ai.inputs import MAX_TEXT


class WorkerFile(BaseModel):
    name: str
    url: str                    # a private S3 link that stops working after 10 minutes


class WorkerJob(BaseModel):
    id: int
    text: Optional[str] = None
    files: list[WorkerFile] = []
    lease_seconds: int


class LeaseResponse(BaseModel):
    lease_seconds: int


class WorkerResult(BaseModel):
    raw: str = Field(..., max_length=100_000)      # the model's JSON, exactly as it wrote it
    model: str = Field(..., max_length=50)
    prompt_version: str = Field(..., max_length=30)
    source_kind: Literal["images", "text", "pdf-text", "pdf-scan"]
    tokens_in: int = Field(..., ge=0)
    tokens_out: int = Field(..., ge=0)
    seconds: float = Field(..., ge=0)
    # A text PDF's text, so the server checks every email is in it (pasted text it has already).
    # Optional: an older worker without it still works, just without that check.
    source_text: Optional[str] = Field(None, max_length=MAX_TEXT)


class WorkerFailure(BaseModel):
    error: str = Field(..., min_length=1, max_length=500)
