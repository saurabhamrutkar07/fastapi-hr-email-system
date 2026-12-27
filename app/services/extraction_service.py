"""
AI uploads (app/api/extractions.py): screenshots, a PDF or pasted text, queued
for the AI: Gemini on the server reads it in seconds (app/services/server_reader.py,
Step 21 t8), or the laptop worker when VISION_PROVIDER is "ollama".

Who sees an upload: only the person who uploaded it, and admins. It holds the
AI's raw result with every email, so nobody else ever sees it; approving it
saves the HRs and the job to their own tables, where the usual masking applies.

Limits (admins have none): 20 uploads in 24 hours, and 5 waiting for the AI at
once, so one person can't fill the queue for everyone.

Checking (the uploader): fix what the AI found (the AI's own reply stays in
`raw`), then send it to an admin, or discard it. Fixes go through the same
rules as the AI's answer, so a bad email can't get in by hand either.

Reviewing (admins): a preview says what approving would save and what is
already saved; approving saves the HRs, the company and the job in one
transaction (all or nothing); rejecting is final (upload it again).
"""
import hashlib
import uuid
from collections import defaultdict
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.extraction import Contact, Extraction
from app.ai.inputs import MAX_IMAGES, MAX_TEXT
from app.core.company_names import clean_company_name, company_key
from app.core.s3_storage import s3_storage
from app.database.repositories import add_fresh_hr_contact, find_existing_contact_by_email_or_phone, get_or_create_company
from app.models.models import Company, ExtractionJob, Job, JobContact, User, WorkerToken
from app.schemas.extractions import ResultEdit
from app.services import job_service, server_reader
from app.services.chunk_service import replace_chunks

MAX_FILE_BYTES = 5 * 1024 * 1024        # 5 MB, the same as a resume
MIN_TEXT = 20                           # shorter than this can't hold a job or an HR
DAILY_UPLOADS = 20                      # per person in 24 hours
WAITING_UPLOADS = 5                     # waiting or being read at once: about 15 minutes of AI work
ONLINE_WINDOW = timedelta(minutes=2)    # the worker asks every 10 s, and renews every 60 s while reading
LINK_SECONDS = 10 * 60                  # how long a file's link on the upload's page works

# What each type of file starts with: the name a browser sends can't be trusted
SIGNATURES = {".png": b"\x89PNG", ".jpg": b"\xff\xd8", ".jpeg": b"\xff\xd8", ".webp": b"RIFF", ".pdf": b"%PDF"}
CONTENT_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                 ".webp": "image/webp", ".pdf": "application/pdf"}

# An upload that ended this way may be sent again; any other is a repeat
FINISHED = ("failed", "discarded", "rejected")


def is_admin(user: User) -> bool:
    return user.role == "admin"


def bad_request(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


def extension(name: str) -> str:
    return Path(name).suffix.lower()


def is_real(data: bytes, ext: str) -> bool:
    """Does the file start the way its type should? (A WEBP is RIFF....WEBP.)"""
    if ext == ".webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return data.startswith(SIGNATURES[ext])


def check_files(files: list[tuple[str, bytes]]) -> None:
    """One PDF, or 1 to 4 screenshots; each a real png, jpg, webp or pdf of at most 5 MB."""
    for name, data in files:
        ext = extension(name)
        if ext not in CONTENT_TYPES:
            raise bad_request(f"{name} is not a PDF or an image (png, jpg, webp).")
        if not data:
            raise bad_request(f"{name} is empty.")
        if len(data) > MAX_FILE_BYTES:
            raise bad_request(f"{name} is bigger than 5 MB.")
        if not is_real(data, ext):
            raise bad_request(f"{name} isn't a real {ext[1:].upper()} file.")
    if any(extension(name) == ".pdf" for name, _ in files) and len(files) > 1:
        raise bad_request("Send one PDF on its own.")
    if len(files) > MAX_IMAGES:
        raise bad_request(f"Send 1 to {MAX_IMAGES} screenshots of one post.")


def fingerprint(parts: list[bytes]) -> str:
    """SHA-256 of the upload: the same files in the same order, or the same text, give the same 64 characters."""
    total = hashlib.sha256()
    for part in parts:
        total.update(hashlib.sha256(part).digest())
    return total.hexdigest()


def to_response(job: ExtractionJob, uploader: str, viewer: User) -> dict:
    return {
        "id": job.id, "status": job.status, "file_names": job.file_names or [], "text": job.text,
        "uploaded_by": uploader, "uploaded_by_me": job.user_id == viewer.id,
        "error": job.error, "reject_reason": job.reject_reason,
        "created_at": job.created_at, "finished_at": job.finished_at,
    }


def to_detail(job: ExtractionJob, uploader: str, viewer: User) -> dict:
    files = [{"name": name, "url": s3_storage.generate_presigned_url(key, expires_in=LINK_SECONDS)}
             for name, key in zip(job.file_names or [], job.file_keys or [])]
    return {**to_response(job, uploader, viewer), "result": job.result, "warnings": job.warnings or [],
            "files": files, "submitted_at": job.submitted_at}


# ---------------------------------------------------------------- uploading
async def check_limits(db: AsyncSession, viewer: User) -> None:
    """429 when this person sent 20 uploads in the last 24 hours, or has 5 still waiting. Admins have no limit."""
    if is_admin(viewer):
        return
    mine = select(func.count()).select_from(ExtractionJob).where(ExtractionJob.user_id == viewer.id)
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    if await db.scalar(mine.where(ExtractionJob.created_at >= since)) >= DAILY_UPLOADS:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            detail=f"You can send {DAILY_UPLOADS} uploads a day. Try again tomorrow.")
    if await db.scalar(mine.where(ExtractionJob.status.in_(("queued", "processing")))) >= WAITING_UPLOADS:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            detail=f"You have {WAITING_UPLOADS} uploads waiting for the AI. Send more once they are read.")


async def create_extraction(db: AsyncSession, viewer: User, files: list[UploadFile], text: Optional[str]) -> dict:
    await check_limits(db, viewer)
    text = (text or "").strip() or None
    if bool(files) == bool(text):
        raise bad_request("Send screenshots or a PDF, or paste text: one of the two.")

    named: list[tuple[str, bytes]] = []
    if text:
        if not MIN_TEXT <= len(text) <= MAX_TEXT:
            raise bad_request(f"Paste {MIN_TEXT} to {MAX_TEXT:,} characters.")
        parts = [text.encode()]
    else:
        named = [(f.filename or "file", await f.read()) for f in files]
        check_files(named)
        parts = [data for _, data in named]

    file_hash = fingerprint(parts)
    earlier = (await db.execute(
        select(ExtractionJob.id).where(ExtractionJob.user_id == viewer.id, ExtractionJob.file_hash == file_hash,
                                       ExtractionJob.status.not_in(FINISHED)).limit(1)
    )).scalar()
    if earlier:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"You already uploaded this (upload #{earlier}).")

    # Files go to S3 first, under a random folder, so the row is saved with its keys in one go
    folder = f"extractions/{viewer.id}/{uuid.uuid4().hex}"
    keys = [s3_storage.upload_file(data, f"{folder}/{number}{extension(name)}", content_type=CONTENT_TYPES[extension(name)])
            for number, (name, data) in enumerate(named, 1)]

    job = ExtractionJob(user_id=viewer.id, text=text, file_hash=file_hash,
                        file_keys=keys or None, file_names=[name for name, _ in named] or None)
    db.add(job)
    await db.commit()
    await db.refresh(job)
    return to_response(job, viewer.name, viewer)


# ---------------------------------------------------------------- seeing uploads
def uploads_with_names():
    return select(ExtractionJob, User.name).join(User, User.id == ExtractionJob.user_id)


async def list_extractions(db: AsyncSession, viewer: User, wanted: Optional[str], limit: int, offset: int) -> list[dict]:
    """Newest first: my own uploads, or everyone's for an admin."""
    query = uploads_with_names()
    if not is_admin(viewer):
        query = query.where(ExtractionJob.user_id == viewer.id)
    if wanted:
        query = query.where(ExtractionJob.status == wanted)
    rows = (await db.execute(query.order_by(ExtractionJob.created_at.desc(), ExtractionJob.id.desc())
                             .limit(limit).offset(offset))).all()
    return [to_response(job, name, viewer) for job, name in rows]


async def get_extraction(db: AsyncSession, extraction_id: int, viewer: User) -> dict:
    """404 for anyone but the uploader and admins, so nobody can tell which ids exist."""
    query = uploads_with_names().where(ExtractionJob.id == extraction_id)
    if not is_admin(viewer):
        query = query.where(ExtractionJob.user_id == viewer.id)
    row = (await db.execute(query)).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upload not found.")
    return to_detail(row[0], row[1], viewer)


# ---------------------------------------------------------------- checking (the uploader)
async def locked(db: AsyncSession, extraction_id: int, viewer: User) -> ExtractionJob:
    """The upload, locked until commit so two changes can't cross. Mine only (an admin's: anyone's), else 404."""
    query = select(ExtractionJob).where(ExtractionJob.id == extraction_id).with_for_update()
    if not is_admin(viewer):
        query = query.where(ExtractionJob.user_id == viewer.id)
    job = await db.scalar(query)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upload not found.")
    return job


def must_be(job: ExtractionJob, wanted: tuple, action: str) -> None:
    if job.status not in wanted:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"Upload #{job.id} is {job.status}, so it can't be {action}.")


def clean_edits(edit: ResultEdit) -> dict:
    """The AI's rules for the uploader's fixes too. 422 for a bad email or phone,
    or one email or phone on two contacts (it can belong to one HR only)."""
    problems = []
    contacts = [Contact.model_validate(c.model_dump(), context={"warnings": problems}) for c in edit.contacts]
    problems = [p.removesuffix(", removed") for p in problems]
    for kind in ("email", "phone"):
        owners = defaultdict(list)
        for contact in contacts:
            if getattr(contact, kind):
                owners[getattr(contact, kind)].append(contact.name or "no name")
        problems += [f"{value} is on {len(names)} contacts ({', '.join(names)}): one {kind} can belong to one contact only"
                     for value, names in owners.items() if len(names) > 1]
    if problems:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="; ".join(problems) + ".")
    # Empty contacts, and a job with no title or description, are dropped here
    return Extraction.model_validate(edit.model_dump()).model_dump()


def can_save(result: Optional[dict]) -> bool:
    """Approving saves HRs with a name and an email, and a job with a company and a title."""
    result = result or {}
    contacts = any(c["name"] and c["email"] for c in result.get("contacts", []))
    job = bool(result.get("company") and (result.get("job") or {}).get("title"))
    return contacts or job


async def save_edits(db: AsyncSession, extraction_id: int, viewer: User, edit: ResultEdit) -> dict:
    """The uploader fixes the result while it's ready to check; an admin may also fix it while reviewing."""
    job = await locked(db, extraction_id, viewer)
    must_be(job, ("done", "submitted") if is_admin(viewer) else ("done",), "changed")
    job.result = clean_edits(edit)
    await db.commit()
    return await get_extraction(db, extraction_id, viewer)


async def submit(db: AsyncSession, extraction_id: int, viewer: User) -> dict:
    """Send it to an admin. Only the uploader, only once, and only if approving would save something."""
    job = await locked(db, extraction_id, viewer)
    if job.user_id != viewer.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the uploader can send it for review.")
    must_be(job, ("done",), "sent for review")
    if not can_save(job.result):
        raise bad_request("Nothing to save yet: add an HR with a name and an email, or a job with a company and a title.")
    job.status, job.submitted_at = "submitted", datetime.now(timezone.utc)
    await db.commit()
    return await get_extraction(db, extraction_id, viewer)


async def discard(db: AsyncSession, extraction_id: int, viewer: User) -> dict:
    """The uploader throws it away (wrong post, nothing useful). It can then be uploaded again."""
    job = await locked(db, extraction_id, viewer)
    if job.user_id != viewer.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the uploader can discard it.")
    must_be(job, ("done",), "discarded")
    job.status = "discarded"
    await db.commit()
    return await get_extraction(db, extraction_id, viewer)


# ---------------------------------------------------------------- reviewing (admins)
def savable_contacts(result: dict) -> list[dict]:
    return [c for c in result["contacts"] if c["name"] and c["email"]]


def job_to_save(result: dict) -> Optional[dict]:
    job = result.get("job")
    return job if result.get("company") and job and job.get("title") else None


async def existing_company(db: AsyncSession, name: Optional[str]) -> Optional[int]:
    """The id of the company saved under this name ("TCS Pvt Ltd" finds "TCS"), without saving it."""
    name = clean_company_name(name)
    key = company_key(name) if name else ""
    return await db.scalar(select(Company.id).where(Company.name_key == key)) if key else None


async def similar_companies(db: AsyncSession, name: Optional[str], limit: int = 3) -> list[dict]:
    """Saved companies whose name looks like this one (pg_trgm, typos like "Acenture"); closest first."""
    name = clean_company_name(name)
    key = company_key(name) if name else ""
    if not key:
        return []
    score = func.similarity(Company.name_key, key)
    rows = (await db.execute(
        select(Company.id, Company.name, score.label("score"))
        .where(Company.name_key.op("%")(key), Company.name_key != key)   # % = similarity above 0.3
        .order_by(score.desc())
        .limit(limit)
    )).all()
    return [{"id": r.id, "name": r.name, "similarity": round(r.score, 3)} for r in rows]


async def similar_open_job(db: AsyncSession, company_id: Optional[int], title: str) -> Optional[int]:
    """A pending or open job with the same title (any case) at the same company."""
    if company_id is None:
        return None
    return await db.scalar(
        select(Job.id).where(Job.company_id == company_id, func.lower(Job.title) == title.strip().lower(),
                             Job.status.in_(("pending", "approved")),
                             or_(Job.expires_at.is_(None), Job.expires_at > datetime.now(timezone.utc)))
        .limit(1))


async def preview(db: AsyncSession, extraction_id: int) -> dict:
    """What approving would do: new or existing company (and saved ones with a similar spelling),
    HRs that merge into saved ones, a similar open job."""
    job = await db.get(ExtractionJob, extraction_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upload not found.")
    if job.result is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Upload #{job.id} has no result to review.")
    result = job.result
    company_id = await existing_company(db, result.get("company"))
    did_you_mean = await similar_companies(db, result.get("company")) if company_id is None else []
    contacts = []
    for c in result["contacts"]:
        will_save = bool(c["name"] and c["email"])
        found = await find_existing_contact_by_email_or_phone(db, [c["email"]], [c["phone"]] if c["phone"] else []) \
            if will_save else None
        contacts.append({"name": c["name"], "email": c["email"], "phone": c["phone"], "will_save": will_save,
                         "merges_into": found.id if found else None,
                         "merges_into_name": found.name if found else None,
                         "merges_into_company": found.company if found else None})
    found_job = None
    if result.get("job"):
        title = result["job"].get("title")
        found_job = {"title": title, "will_save": job_to_save(result) is not None,
                     "similar_job_id": await similar_open_job(db, company_id, title) if title else None}
    return {"company": result.get("company"), "company_id": company_id, "did_you_mean": did_you_mean,
            "contacts": contacts, "job": found_job}


def with_skills(job: dict) -> Optional[str]:
    """jobs has no skills column: they go at the end of the description."""
    parts = [job.get("description"), f"Skills: {', '.join(job['skills'])}" if job.get("skills") else None]
    return "\n\n".join(p for p in parts if p) or None


async def approve(db: AsyncSession, extraction_id: int, admin: User) -> dict:
    """Save the HRs (name + email), the company and the job, linked to each other. All or nothing:
    one commit at the end. A second approve waits for the lock, then sees "approved" (409)."""
    upload = await locked(db, extraction_id, admin)
    # An admin's own upload needn't be sent to themselves first
    must_be(upload, ("submitted", "done") if upload.user_id == admin.id else ("submitted",), "approved")
    if not can_save(upload.result):
        raise bad_request("Nothing to save: add an HR with a name and an email, or a job with a company and a title.")
    result = upload.result

    contact_ids, new = set(), 0
    for c in savable_contacts(result):
        payload = SimpleNamespace(name=c["name"], email=c["email"], phone=c["phone"], title=c["job_title"],
                                  company_name=result.get("company"))
        hr, is_new = await add_fresh_hr_contact(db, payload, commit=False)
        contact_ids.add(hr.id)
        new += is_new

    job_id = None
    found = job_to_save(result)
    if found:
        job = Job(company_id=await job_service.company_for(db, result["company"]), title=found["title"],
                  location=found.get("location"), experience=found.get("experience"),
                  description=with_skills(found), submitted_by=upload.user_id)
        job_service.approve(job, admin)
        db.add(job)
        await db.flush()                        # gives job.id
        await replace_chunks(db, job.description, job_id=job.id)
        db.add_all(JobContact(job_id=job.id, contact_id=contact_id) for contact_id in contact_ids)
        job_id = job.id

    upload.status, upload.job_id = "approved", job_id
    upload.reviewed_by, upload.reviewed_at = admin.id, datetime.now(timezone.utc)
    await db.commit()
    return {"upload": await get_extraction(db, extraction_id, admin), "new_contacts": new,
            "merged_contacts": len(savable_contacts(result)) - new, "job_id": job_id}


async def reject(db: AsyncSession, extraction_id: int, reason: str, admin: User) -> dict:
    """Final: nothing is saved, and the uploader sees the reason."""
    upload = await locked(db, extraction_id, admin)
    must_be(upload, ("submitted",), "rejected")
    upload.status, upload.reject_reason = "rejected", reason
    upload.reviewed_by, upload.reviewed_at = admin.id, datetime.now(timezone.utc)
    await db.commit()
    return await get_extraction(db, extraction_id, admin)


# ---------------------------------------------------------------- is the AI on?
async def ai_status(db: AsyncSession) -> dict:
    """Online when the server reads uploads itself (Step 21 t8), or when a worker (not revoked)
    asked for work or renewed in the last 2 minutes."""
    if server_reader.reads_on_server():
        return {"online": True, "last_seen": None, "on_server": True}
    last_seen = await db.scalar(select(func.max(WorkerToken.last_used_at)).where(WorkerToken.revoked_at.is_(None)))
    online = last_seen is not None and last_seen >= datetime.now(timezone.utc) - ONLINE_WINDOW
    return {"online": online, "last_seen": last_seen, "on_server": False}
