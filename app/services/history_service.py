"""
===============================================================================
History Service (app/services/history_service.py)
===============================================================================
Every email a user has sent, newest first, for the History page:
1. One page of emails, filtered by status, words and how many days back.
2. One email with everything that was sent.

Regular users see their own emails; admins see everyone's.
Each email also names the job it was sent for, if any.
===============================================================================
"""

from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.models import Company, EmailSendDetail, EmailTransaction, Job, User
from app.core.masking import can_see_contact_details, hide_in_text, mask


def visible_to(query, user: User):
    """Joins in what was sent and the job it was for, and limits a regular user to their own emails.
    Outer joins: most emails have no job, and they must still show."""
    query = (
        query.outerjoin(EmailSendDetail, EmailSendDetail.request_id == EmailTransaction.request_id)
        .outerjoin(Job, Job.id == EmailTransaction.job_id)
        .outerjoin(Company, Company.id == Job.company_id)
    )
    if user.role != "admin":
        query = query.where(EmailTransaction.user_id == user.id)
    return query


def filtered(query, status_filter: str | None, q: str, days: int | None, search_emails: bool):
    """The History filters: SUCCESS / FAILED, words in the contact, company, subject or job title, last N days.
    Only admins also search the recipient address: a user who sees it masked
    could otherwise guess it letter by letter from which searches still match."""
    if status_filter:
        query = query.where(EmailTransaction.status == status_filter)
    if days:
        query = query.where(EmailTransaction.created_at >= datetime.now(timezone.utc) - timedelta(days=days))
    if q:
        like = f"%{q}%"
        columns = [EmailSendDetail.contact_name, EmailSendDetail.company, EmailSendDetail.subject, Job.title]
        if search_emails:
            columns.append(EmailTransaction.recipient_email)
        query = query.where(or_(*(column.ilike(like) for column in columns)))
    return query


def to_item(transaction: EmailTransaction, detail: EmailSendDetail | None, sender: User | None, job_title: str | None, job_company: str | None,  show: bool) -> dict:
    return {
        "request_id": transaction.request_id,
        "recipient_email": mask(transaction.recipient_email, show),
        "status": transaction.status,
        "error_code": transaction.error_code,
        "created_at": transaction.created_at,
        "contact_name": detail.contact_name if detail else None,
        "company": detail.company if detail else None,
        "subject": detail.subject if detail else None,
        "sender_name": sender.name if sender else None,
        "job_id": transaction.job_id,
        "job_title": job_title,
        "job_company": job_company,
    }


async def list_history(db: AsyncSession,user: User, status_filter: str | None, q: str, days: int | None, limit: int, offset: int) -> dict:
    """One page of emails plus how many match the filters in total (for "Page 2 of 7")."""
    show = can_see_contact_details(user)
    rows_query = filtered(
        visible_to(select(EmailTransaction, EmailSendDetail, User, Job.title, Company.name), user)
        .outerjoin(User, User.id == EmailTransaction.user_id),
        status_filter, q, days, show,
    )
    count_query = filtered(visible_to(select(func.count()).select_from(EmailTransaction), user), status_filter, q, days, show)

    total = await db.scalar(count_query)
    result = await db.execute(
        rows_query.order_by(EmailTransaction.created_at.desc(), EmailTransaction.id.desc()).limit(limit).offset(offset)
    )
    rows = result.all()

    return {"total": total, "items": [to_item(*row, show) for row in rows]}


async def get_history_item(db: AsyncSession,user: User, request_id: str) -> dict:
    """One email with its full content, or 404 (also for someone else's, unless admin)."""
    show = can_see_contact_details(user)
    query = visible_to(select(EmailTransaction, EmailSendDetail, User, Job.title, Company.name), user).outerjoin(User, User.id == EmailTransaction.user_id)
    result = await db.execute(query.where(EmailTransaction.request_id == request_id))
    row = result.first()

    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Email not found.")

    transaction, detail, sender, job_title, job_company = row
    return {
        **to_item(transaction, detail, sender, job_title, job_company, show),
        "response_details": hide_in_text(transaction.response_details, transaction.recipient_email, show),
        "body": detail.body if detail else None,
        "template_name": detail.template_name if detail else None,
        "resume_version": detail.resume_version if detail else None,
        "sender_email": sender.email if sender else None,
    }
