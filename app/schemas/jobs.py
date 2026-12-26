"""
Job openings (app/api/jobs.py).

JobRequest:     what a user sends to add or edit a job
RejectRequest:  an admin's reason for rejecting one
MyStatusRequest: my application status for a job (the tracker)
JobResponse:    one job as the API returns it
"""
from datetime import datetime
from typing import Literal, Optional
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.base import BaseSchema
from app.models.models import APPLICATION_STATUSES

JobStatus = Literal["pending", "approved", "rejected", "closed"]
# saved, emailed, applied, interview, offer, rejected: the same list the database checks
ApplicationStatus = Literal[APPLICATION_STATUSES]


class JobRequest(BaseSchema):
    """A new job, or the new details of one. Anyone signed in may send it."""
    company_name: str = Field(..., min_length=1, max_length=150)
    title: str = Field(..., min_length=2, max_length=200)
    location: Optional[str] = Field(None, max_length=100)
    experience: Optional[str] = Field(None, max_length=50, description='e.g. "2-4 years"')
    description: Optional[str] = Field(None, max_length=20000, description="The JD")
    source_url: Optional[str] = Field(None, max_length=500, description="Where the opening was seen")

    @field_validator("source_url")
    @classmethod
    def only_web_links(cls, url: Optional[str]) -> Optional[str]:
        """Only http(s) links. A "javascript:..." link would run code in the
        browser of whoever clicks it (XSS)."""
        if not url:
            return None
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("Use a full web link starting with http:// or https://")
        return url


class RejectRequest(BaseSchema):
    """Why the admin rejected a job; the person who added it sees this."""
    reason: str = Field(..., min_length=3, max_length=300)


class MyStatusRequest(BaseSchema):
    """Where I am with this job. Any status, forward or back."""
    status: ApplicationStatus


class Tracker(BaseModel):
    """Someone tracking a job, for admins: "Rahul: interview"."""
    name: str 
    status: ApplicationStatus

class JobResponse(BaseModel):
    """One job. `status` is "closed" also once its 30 days have passed.
    `hr_count`: how many HR contacts are saved for its company.
    `emailed_count`: how many HRs the viewer has emailed for this job.
    `my_status`: the viewer's application status, or None if not tracking it.
    `trackers`: admins only, everyone tracking this job (None for other users)."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    company_id: int
    company: str
    title: str
    location: Optional[str] = None
    experience: Optional[str] = None
    description: Optional[str] = None
    source_url: Optional[str] = None
    status: JobStatus
    reject_reason: Optional[str] = None
    approved_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    submitted_by_me: bool
    hr_count: int = 0             # HR contacts saved for this company
    emailed_count: int = 0        # of those, how many I have emailed for this job
    my_status: Optional[ApplicationStatus] = None
    trackers: Optional[list[Tracker]] = None


class SimilarJob(BaseModel):
    """A saved job at the same company with a close JD (pgvector), for an admin reviewing a job."""
    job_id: int
    title: str
    location: Optional[str] = None
    experience: Optional[str] = None
    status: str                 # pending, approved or closed (rejected never)
    similarity: float           # cosine, 0-1


class JobMatch(BaseModel):
    """How well my active resume fits a job, from skills (app/ai/skills.py), not vectors."""
    level: Literal["strong", "medium", "weak", "unknown"]   # unknown: the JD names too few skills
    matched: list[str]          # required skills my resume shows
    missing: list[str]          # required skills it doesn't
    wanted: int                 # how many required skills the JD names
    bonus_matched: list[str]    # "Nice to have" skills I have
    bonus_missing: list[str]
    source: Literal["ai", "list"]   # ai: the job's skills read by the AI (Step 21); list: the plain list, until then
