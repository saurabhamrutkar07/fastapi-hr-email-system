"""
AI uploads (app/api/extractions.py): screenshots, a PDF or pasted text,
queued for the laptop worker to read.

Who sees an upload: only the person who uploaded it, and admins. It holds the
AI's raw result with every email, so nobody else ever sees it; approving it
saves the HRs and the job to their own tables, where the usual masking applies.

Limits (admins have none): 20 uploads in 24 hours, and 5 waiting for the AI at
once, so one person can't fill the queue for everyone.
"""
import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.inputs import MAX_IMAGES, MAX_TEXT
from app.core.s3_storage import s3_storage
from app.models.models import ExtractionJob, User, WorkerToken

MAX_FILE_BYTES = 5 * 1024 * 1024        # 5 MB, the same as a resume
MIN_TEXT = 20                           # shorter than this can't hold a job or an HR
DAILY_UPLOADS = 20                      # per person in 24 hours
WAITING_UPLOADS = 5                     # waiting or being read at once: about 15 minutes of AI work
ONLINE_WINDOW = timedelta(minutes=2)    # the worker asks every 10 s, and renews every 60 s while reading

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
    return to_response(row[0], row[1], viewer)


# ---------------------------------------------------------------- is the AI on?
async def ai_status(db: AsyncSession) -> dict:
    """Online when a worker (not revoked) asked for work or renewed in the last 2 minutes."""
    last_seen = await db.scalar(select(func.max(WorkerToken.last_used_at)).where(WorkerToken.revoked_at.is_(None)))
    online = last_seen is not None and last_seen >= datetime.now(timezone.utc) - ONLINE_WINDOW
    return {"online": online, "last_seen": last_seen}
