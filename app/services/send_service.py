"""
===============================================================================
Send Service (app/services/send_service.py)
===============================================================================
Sends cold emails to contacts the user picked on the Send page, filled in
with one of their sender profiles and templates:
1. Previewing the exact email one contact will get.
2. Queuing emails to the chosen contacts (sent in the background).
3. Reporting how each queued email went, and who was emailed before. Each sent email's content is saved too, for the History page.
4. An admin's test mode, which only allows sends to their test emails.

The older /email/send-cold and /email/send-to-hr flows live in
cold_email_service.py and are unchanged.
===============================================================================
"""

import asyncio
import re
import uuid 
from email.utils import make_msgid

from fastapi import BackgroundTasks,HTTPException, status
from sqlalchemy import func, select, union
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.encryption import decrypt_value
from app.core.mailer import send_email
from app.core.masking import can_see_contact_details, hide_in_text, mask
from app.database.database import AsyncSessionLocal
from app.models.models import AdminTestMode, EmailSendDetail, EmailTransaction, HRContactEmail, HRContactsV2, Job, User, UserEmailTemplate, UserResume, UserSenderProfile
from app.schemas.sending import SendEmailsRequest
from app.services.job_service import mark_emailed, open_job_for
from app.services.cold_email_service import(
    classify_email_exception,
    download_resume,
    get_user_active_resume_path,
    get_user_smtp_config,
    render_cold_email,
)
from common.Logger import Logger 

logger = Logger.get_logger()


def skills_list(profile: UserSenderProfile)-> list[str]:
    """Skills are stored comma-separated: "Python,FastAPI" -> ["Python", "FastAPI"]"""
    return [skill for skill in profile.skills.split(",") if skill]


def build_context(user: User, profile:UserSenderProfile, contact: HRContactsV2, opening: Job | None = None) -> dict:
    """
    The variables a template can use, for one recruiter. Names match the 
    older send flows, so the same templates work everywhere.
    `opening`: the job these emails are for (Jobs page); without one the
    job_* variables are empty.
    """
    years = profile.experience_years
    return{
        "hr_name": contact.name,
        "company_name": contact.company or "",
        "job_position": profile.job_position,
        # 3.0 -> "3", 2.5 -> "2.5"
        "experience_years": int(years) if years == int(years) else years,
        "skills" : skills_list(profile),
        "applicant_name": user.name,
        "email": user.email,
        "contact_number": user.mobile or "",
        "linkedin_url": profile.linkedin_url or "",
        "job_title": opening.title if opening else "",
        "job_location": (opening.location or "") if opening else "",
        "job_experience": (opening.experience or "") if opening else "",
    }


def render_email(template: UserEmailTemplate,context: dict) -> tuple[str,str]:
    """
    (subject, body) for one recruiter. An empty subject falls back to the 
    same default subject the other send flows use. 
    """
    try:
        body = render_cold_email(template.content, context)
        if template.subject:
            subject = render_cold_email(template.subject, context)
        else:
            subject = f"{context['job_position']} | Inquiry About Openings - {context['applicant_name']}"

    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"The template '{template.name}' has an error: {exc}",
        )
    return subject, body 


def attachment_name(user:User) -> str:
    """ "Saurabh Amrutkar" -> "Saurabh_Amrutkar_Resume.pdf", so recruiters can tell resumes apart """
    safe = re.sub(r"[^A-Za-z0-9]+", "_", user.name).strip("_")
    return f"{safe or 'My'}_Resume.pdf"


async def get_owned(db: AsyncSession,model,item_id:int, user_id:int, label:str):
    """The user's own row of `model` with this id, or 404 (also for someone else's)."""
    result = await db.execute(select(model).where(model.id == item_id, model.user_id == user_id))
    item = result.scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} not found.")
    return item


async def get_contacts(db: AsyncSession, contact_ids: list[int])-> list[HRContactsV2]:
    """ The contacts in the order they were picked, or 404 if any has been deleted.""" 
    result = await db.execute(select(HRContactsV2).where(HRContactsV2.id.in_(contact_ids)))
    by_id = {contact.id: contact for contact in result.scalars().all()}
    missing = [i for i in contact_ids if i not in by_id]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Some of the chosen contacts no longer exist. Reload the page and choose again."
        )
    return [by_id[i] for i in contact_ids]


async def allowed_test_emails(db: AsyncSession,user: User) -> set[str] |None :
    """
    While an admin's test mode is on, the only addresses they may send to
    (lower-case). None when sends are unrestricted: regular users, or an 
    admin who switched test mode off. Admins start with it on. 
    """
    if user.role != "admin":
        return None
    row = await db.get(AdminTestMode, user.id)
    if row is not None and not row.enabled:
        return None 
    emails = row.test_emails if row else ""
    return {email.lower() for email in emails.split(",") if email}


async def preview_email(db: AsyncSession, user:User, contact_id:int, template_id:int, sender_profile_id:int, job_id: int | None = None) -> dict: 
    """ The exact email `contact_id` would get. Nothing is sent or saved."""
    template = await get_owned(db, UserEmailTemplate,template_id, user.id ,"Template")
    profile = await get_owned(db, UserSenderProfile, sender_profile_id, user.id, "Sender details")
    [contact] = await get_contacts(db, [contact_id])
    opening = await open_job_for(db, job_id, user) if job_id else None

    subject, body = render_email(template,build_context(user, profile, contact, opening))
    show = can_see_contact_details(user)
    return {
        "contact_id": contact.id, 
        "to_name": contact.name,
        "to_email": mask(contact.email, show),
        "company": contact.company,
        "subject": subject,
        "body": body,
        "attachment_name": attachment_name(user)
    }

async def active_resume_version(db: AsyncSession,user_id: int) -> int | None:
    """The version number of the resume that goes with this user's emails, e.g. 2 for "v2"."""
    result = await db.execute(
        select(UserResume.version_number).where(UserResume.user_id == user_id, UserResume.is_active == True)
    )
    return result.scalars().first()


async def queue_emails(db: AsyncSession,user:User, payload: SendEmailsRequest, background_tasks: BackgroundTasks) -> dict:
    """
    Checks everything first (Gmail connected, an active resume, the 
    template, the sender details, the contacts and test mode), fills in 
    every email, then sends them in the background. Returns one request id 
    per contact, to follow with /email/status.
    """
    allowed = await allowed_test_emails(db, user)
    smtp_credential = await get_user_smtp_config(db, user.id)
    resume_version = await active_resume_version(db, user.id)
    
    template = await get_owned(db, UserEmailTemplate, payload.template_id, user.id, "Template")
    profile = await get_owned(db, UserSenderProfile,payload.sender_profile_id, user.id, "Sender details")
    contacts = await get_contacts(db, payload.contact_ids)
    # Sent from a job's card: the job must still be open (its id is saved with each email)
    opening = await open_job_for(db, payload.job_id, user) if payload.job_id else None
    resume_path = await get_user_active_resume_path(db, user.id)
    # Everything is read: give the connection back to the pool before the
    # slow S3 download instead of holding it (objects stay usable)
    await db.commit()
    resume_bytes = await download_resume(resume_path)


    if allowed is not None:
        blocked = [c.email for c in contacts if c.email.lower() not in allowed]
        if blocked:
            more = f" and {len(blocked) - 3} more" if len(blocked) > 3 else ""
            raise HTTPException(
                status_code= status.HTTP_400_BAD_REQUEST,
                detail= f"Test mode is on, so emails can only go to your test emails. Not in the list: {', '.join(blocked[:3])}{more}."
            )

    jobs = []
    # Message-IDs look like <...@gmail.com>, after the address the emails come from
    domain = smtp_credential.email_address.split("@")[-1]
    for contact in contacts:
        subject, body = render_email(template, build_context(user, profile, contact, opening))
        jobs.append({
            "request_id" : str(uuid.uuid4()),
            "contact": contact,
            "subject": subject,
            "body": body,
            "template_name": template.name,
            "resume_version": resume_version,
            "message_id": make_msgid(domain=domain),
            "job_id": opening.id if opening else None,
        })

    background_tasks.add_task(
        send_jobs,
        user_id = user.id,
        jobs=jobs,
        smtp_server=smtp_credential.smtp_server,
        smtp_port=smtp_credential.smtp_port,
        email_address=smtp_credential.email_address,
        email_password=decrypt_value(smtp_credential.encrypted_password),
        resume_bytes=resume_bytes,
        resume_name=attachment_name(user),             
    )

    show = can_see_contact_details(user)
    return {
        "total": len(jobs),
        "test_mode": allowed is not None,
        "items": [
            {"contact_id" : j["contact"].id, "name":j["contact"].name, "email": mask(j["contact"].email, show), "request_id": j["request_id"]}
            for j in jobs
        ],
    }


async def send_jobs(
        user_id : int,
        jobs: list[dict],
        smtp_server: str,
        smtp_port: int, 
        email_address: str, 
        email_password: str, 
        resume_bytes: bytes, 
        resume_name: str,
) -> None:
    """
    Runs after the response: sends each prepared email one after another
    and records the outcome under its request id. Never raises; a failed 
    email is recorded as FAILED with the reason. After a failure that
    would hit every email (wrong App Password, daily limit), the rest are
    marked FAILED with the same reason instead of being tried.
    """
    stop_reason = None

    for job in jobs:
        to_email = job["contact"].email
        if stop_reason:
            await record_outcome(user_id,job, "FAILED", *stop_reason)
            continue
        try:
            await asyncio.to_thread(
                send_email,
                to_email=to_email,
                subject=job["subject"],
                body=job["body"],
                byte_attachments=[{"filename": resume_name, "content": resume_bytes}],
                smtp_server=smtp_server,
                smtp_port=smtp_port,
                email_address=email_address,
                email_password=email_password,
                message_id=job["message_id"]      
            )
            logger.info(f"Email sent to {to_email}")
            await record_outcome(user_id, job, "SUCCESS", None, "Email sent successfully via SMTP")
        except Exception as exc:
            error_code, error_details = classify_email_exception(exc)
            # The raw error goes to the logs; the user sees the clear message
            logger.warning(f"Email to {to_email} failed: {error_code}: {exc!r}")
            await record_outcome(user_id, job, "FAILED", error_code, error_details)
            if error_code in ACCOUNT_WIDE_ERRORS:
                stop_reason = (error_code,error_details)

# Failures that would repeat for every remaining email in the batch
ACCOUNT_WIDE_ERRORS = {"CREDENTIALS_EXPIRED", "SENDING_LIMIT"}


async def record_outcome(user_id: int, job: dict, status: str, error_code: str | None, response_details: str) -> None:
    """
    Saves how one email went (email_transactions) and what it said
    (email_send_details). Runs in the background after the response, when
    the request's session is already closed, so it opens its own.
    """
    contact = job["contact"]
    async with AsyncSessionLocal() as session:
        session.add(EmailTransaction(
            request_id=job["request_id"],
            recipient_email=contact.email,
            status=status,
            error_code=error_code,
            response_details=response_details,
            user_id=user_id,
            job_id=job["job_id"],
        ))
        # The details row points at the transaction, so the transaction is written first
        await session.flush()
        session.add(EmailSendDetail(
            request_id=job["request_id"],
            contact_name=contact.name,
            company=contact.company,
            subject=job["subject"],
            body=job["body"],
            template_name=job["template_name"],
            resume_version=job["resume_version"],
            message_id=job["message_id"],
        ))
                # Sent for a job and delivered: the tracker moves to "emailed" (not past "saved")
        if status == "SUCCESS" and job["job_id"]:
            await mark_emailed(session, user_id, job["job_id"])
        await session.commit()


async def email_statuses(db: AsyncSession, user: User, request_ids: list[str]) -> list[dict]:
    """How each queued email went; PENDING while it hasn't been tried yet.
    An SMTP error can quote the HR address, so non-admins get it masked."""
    show = can_see_contact_details(user)
    result = await db.execute(
        select(EmailTransaction).where(
            EmailTransaction.user_id == user.id,
            EmailTransaction.request_id.in_(request_ids),
        )
    )
    done = {t.request_id: t for t in result.scalars().all()}

    return [
        {
            "request_id": request_id,
            "status": done[request_id].status if request_id in done else "PENDING",
            "error_code": done[request_id].error_code if request_id in done else None,
            "response_details": (
                hide_in_text(done[request_id].response_details, done[request_id].recipient_email, show)
                if request_id in done else None
            ),
        }
        for request_id in request_ids
    ]


async def last_sent(db: AsyncSession, user_id: int) -> dict[int, str]:
    """{ contact id: when this user last emailed that contact successfully }.
    Matched here on the server, because the browser only gets masked emails.
    A contact can have several emails, so every one of them is checked."""
    # 1. When this user last emailed each address successfully
    sent = (
        select(
            func.lower(EmailTransaction.recipient_email).label("email"),
            func.max(EmailTransaction.created_at).label("sent_at"),
        )
        .where(EmailTransaction.user_id == user_id, EmailTransaction.status == "SUCCESS")
        .group_by(func.lower(EmailTransaction.recipient_email))
        .subquery()
    )
    # 2. Every email of every contact: the primary one and the extra ones
    addresses = union(
        select(HRContactsV2.id.label("contact_id"), func.lower(HRContactsV2.email).label("email")),
        select(HRContactEmail.contact_id, func.lower(HRContactEmail.email)),
    ).subquery()
    # 3. Match them, keeping the latest date per contact
    result = await db.execute(
        select(addresses.c.contact_id, func.max(sent.c.sent_at))
        .join(sent, sent.c.email == addresses.c.email)
        .group_by(addresses.c.contact_id)
    )
    return {contact_id: sent_at.isoformat() for contact_id, sent_at in result.all()}
