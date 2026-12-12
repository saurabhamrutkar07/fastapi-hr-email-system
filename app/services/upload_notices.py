"""
Emails the uploader when the AI has finished with their upload (app/api/worker.py).

- done:   "ready to check", with a link to the AI Upload page
- failed: "couldn't read it", with the reason, after its last try

A try that goes back to the queue sends nothing. The email never holds what
the AI found (HR emails and phones): only the upload's number and a link.
It is sent from the platform's own account after the worker's request has
been answered, and an email that can't be sent is logged, never an error.
"""
import smtplib

from fastapi import BackgroundTasks
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import FRONTEND_URL
from app.core.mailer import send_email
from app.models.models import ExtractionJob, User
from common.Logger import Logger

logger = Logger.get_logger()


def message(job_id: int, status: str, error: str | None) -> tuple[str, str]:
    """The subject and body for a finished upload."""
    link = f"{FRONTEND_URL.rstrip('/')}/uploads"
    if status == "done":
        return (f"Your upload #{job_id} is ready to check",
                f"The AI has read your upload #{job_id}.\n\n"
                f"Check what it found and send it for approval:\n{link}\n")
    return (f"The AI couldn't read your upload #{job_id}",
            f"The AI couldn't read your upload #{job_id}.\n"
            f"Reason: {error or 'unknown'}\n\n"
            f"You can upload it again, for example as pasted text:\n{link}\n")


def send_quietly(user_id: int, to_email: str, subject: str, body: str) -> None:
    """Runs after the response: a mail problem is logged (by user id, not address), never raised."""
    try:
        send_email(to_email=to_email, subject=subject, body=body)
    except (smtplib.SMTPException, OSError) as exc:
        logger.error(f"Upload email to user {user_id} could not be sent: {exc!r}")


async def tell_uploader(db: AsyncSession, job_id: int, background: BackgroundTasks) -> None:
    """Queues the email if the upload is done or failed for good; nothing for any other status."""
    row = (await db.execute(
        select(ExtractionJob.status, ExtractionJob.error, User.id, User.email)
        .join(User, User.id == ExtractionJob.user_id)
        .where(ExtractionJob.id == job_id)
    )).first()
    if row is None or row.status not in ("done", "failed"):
        return
    subject, body = message(job_id, row.status, row.error)
    background.add_task(send_quietly, row.id, row.email, subject, body)
