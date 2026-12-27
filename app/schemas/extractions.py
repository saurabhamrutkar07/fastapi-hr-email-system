"""
AI uploads (app/api/extractions.py).

ExtractionResponse: one upload as the API returns it, to its uploader or an admin
ExtractionDetail:   the same, plus what the AI found and links to the files (one upload's page)
ResultEdit:         the uploader's fixes to what the AI found, before sending it to an admin
ReviewPreview:      for the admin: what approving would save, and what is already saved
ApprovalResult:     what approving saved
AiStatus:           is the laptop worker on right now?
"""
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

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


class FileLink(BaseModel):
    name: str
    url: str                            # works for 10 minutes


class ExtractionDetail(ExtractionResponse):
    result: Optional[dict] = None       # company, contacts and job, with the uploader's fixes
    warnings: list[str] = []            # what the server fixed in the AI's answer
    files: list[FileLink] = []
    submitted_at: Optional[datetime] = None


# The same sizes as the tables the answer is saved to on approval (hr_contacts, companies, jobs)
class ContactEdit(BaseModel):
    name: Optional[str] = Field(None, max_length=100)
    job_title: Optional[str] = Field(None, max_length=150)
    email: Optional[str] = Field(None, max_length=254)
    phone: Optional[str] = Field(None, max_length=20)


class JobEdit(BaseModel):
    title: Optional[str] = Field(None, max_length=200)
    location: Optional[str] = Field(None, max_length=100)
    experience: Optional[str] = Field(None, max_length=50)
    skills: list[str] = Field([], max_length=30)
    description: Optional[str] = Field(None, max_length=10_000)


class ResultEdit(BaseModel):
    company: Optional[str] = Field(None, max_length=150)
    contacts: list[ContactEdit] = Field([], max_length=20)
    job: Optional[JobEdit] = None


class ContactPreview(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    will_save: bool                     # only an HR with a name and an email is saved
    merges_into: Optional[int] = None   # an HR already saved with this email or phone
    merges_into_name: Optional[str] = None      # who that is, so the admin can spot a wrong match
    merges_into_company: Optional[str] = None


class JobPreview(BaseModel):
    title: Optional[str] = None
    will_save: bool                     # needs a company and a title
    similar_job_id: Optional[int] = None    # the same title at the same company, still open


class CompanySuggestion(BaseModel):
    id: int
    name: str
    similarity: float       # pg_trgm, 0-1


class ReviewPreview(BaseModel):
    company: Optional[str] = None
    company_id: Optional[int] = None    # None: a new company (or no company)
    did_you_mean: list[CompanySuggestion] = []     # for a new company: saved ones with a similar spelling
    contacts: list[ContactPreview] = []
    job: Optional[JobPreview] = None


class ApprovalResult(BaseModel):
    upload: ExtractionDetail
    new_contacts: int
    merged_contacts: int
    job_id: Optional[int] = None


class AiStatus(BaseModel):
    online: bool
    last_seen: Optional[datetime] = None    # when a worker last asked for work
    on_server: bool = False                 # Gemini on the server reads uploads in seconds (Step 21 t8)
