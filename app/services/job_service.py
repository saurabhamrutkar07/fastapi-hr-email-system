"""
Job openings: who may see, add, change and review a job.

Every rule is checked here, on the server:
- Anyone signed in may add a job. A user's job waits as "pending" until an
  admin looks at it; an admin's own job is approved straight away.
- Approved and closed jobs are seen by everyone. Pending and rejected jobs
  only by the person who added them, and by admins.
- The person who added a job may edit or delete it while it is pending.
  Admins may do both at any time.
- Admins approve, reject (with a reason) or close jobs.
- An approved job closes by itself 30 days after approval. Every query
  compares expires_at with the time now, so no nightly job is needed.
- A user may add at most 20 jobs in 24 hours.
"""
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import and_, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.repositories import get_or_create_company
from app.models.models import Company, EmailTransaction, HRContactsV2, Job, User

OPEN_FOR = timedelta(days=30)
DAILY_LIMIT = 20


def is_admin(user: User) -> bool:
    return user.role == "admin"


def now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------- C1: seeing jobs
def shown_status(job: Job, at: datetime) -> str:
    """The status people see: an approved job past its 30 days is closed."""
    if job.status == "approved" and job.expires_at and job.expires_at <= at:
        return "closed"
    return job.status


def to_response(job: Job, company: str, viewer: User, at: datetime, hr_count: int, emailed_count: int) -> dict:
    return {
        "id": job.id, "company_id": job.company_id, "company": company,
        "title": job.title, "location": job.location, "experience": job.experience,
        "description": job.description, "source_url": job.source_url,
        "status": shown_status(job, at), "reject_reason": job.reject_reason,
        "approved_at": job.approved_at, "expires_at": job.expires_at,
        "created_at": job.created_at, "submitted_by_me": job.submitted_by == viewer.id,
        "hr_count": hr_count,
        "emailed_count": emailed_count,
    }


async def hr_counts(db: AsyncSession, company_ids: set[int]) -> dict[int, int]:
    """How many HR contacts each of these companies has, for all of them in
    one query (not one query per job)."""
    if not company_ids:
        return {}
    rows = await db.execute(
        select(HRContactsV2.company_id, func.count())
        .where(HRContactsV2.company_id.in_(company_ids))
        .group_by(HRContactsV2.company_id)
    )
    return dict(rows.all())


async def emailed_counts(db: AsyncSession, viewer: User, job_ids: set[int]) -> dict[int, int]:
    """How many different HRs this person has emailed successfully for
    each of these jobs (their own emails only, admins too)."""
    if not job_ids:
        return {}
    rows = await db.execute(
        select(EmailTransaction.job_id, func.count(func.distinct(func.lower(EmailTransaction.recipient_email))))
        .where(
            EmailTransaction.job_id.in_(job_ids),
            EmailTransaction.user_id == viewer.id,
            EmailTransaction.status == "SUCCESS",
        )
        .group_by(EmailTransaction.job_id)
    )
    return dict(rows.all())


def visible_to(viewer: User):
    """SQL condition: the jobs this person may see."""
    if is_admin(viewer):
        return true()
    return or_(Job.status.in_(["approved", "closed"]), Job.submitted_by == viewer.id)


def has_status(wanted: str, at: datetime):
    """SQL condition for the status people see (see shown_status)."""
    if wanted == "open":
        return and_(Job.status == "approved", Job.expires_at > at)
    if wanted == "closed":
        return or_(Job.status == "closed", and_(Job.status == "approved", Job.expires_at <= at))
    return Job.status == wanted          # pending or rejected


async def list_jobs(db: AsyncSession, viewer: User, wanted: str, company_id: int | None,
                    limit: int, offset: int) -> list[dict]:
    at = now()
    query = (
        select(Job, Company.name)
        .join(Company, Company.id == Job.company_id)
        .where(visible_to(viewer), has_status(wanted, at))
        .order_by(Job.created_at.desc(), Job.id.desc())
        .limit(limit).offset(offset)
    )
    if company_id is not None:
        query = query.where(Job.company_id == company_id)
    rows = (await db.execute(query)).all()
    counts = await hr_counts(db, {job.company_id for job, _ in rows})
    emailed = await emailed_counts(db, viewer, {job.id for job, _ in rows})
    return [
        to_response(job, company, viewer, at, counts.get(job.company_id, 0), emailed.get(job.id, 0))
        for job, company in rows
    ]


async def find_job(db: AsyncSession, job_id: int, viewer: User) -> tuple[Job, str]:
    """The job and its company name. 404 also when this person may not see
    it, so nobody can find out which pending job ids exist."""
    row = (await db.execute(
        select(Job, Company.name)
        .join(Company, Company.id == Job.company_id)
        .where(Job.id == job_id, visible_to(viewer))
    )).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
    return row[0], row[1]


async def open_job_for(db: AsyncSession, job_id: int, viewer: User) -> Job:
    """The job someone is emailing HRs for: one they can see that is still
    open. A job closed after the page loaded is refused here."""
    job, _ = await find_job(db, job_id, viewer)
    if shown_status(job, now()) != "approved":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="This job is no longer open, so emails can't be sent for it.")
    return job


async def get_job(db: AsyncSession, job_id: int, viewer: User) -> dict:
    job, company = await find_job(db, job_id, viewer)
    counts = await hr_counts(db, {job.company_id})
    emailed = await emailed_counts(db, viewer, {job.id})
    return to_response(job, company, viewer, now(), counts.get(job.company_id, 0), emailed.get(job.id, 0))


# ---------------------------------------------------------------- C2: adding a job
async def check_daily_limit(db: AsyncSession, viewer: User) -> None:
    """At most DAILY_LIMIT jobs from one user in 24 hours. Admins have no limit."""
    if is_admin(viewer):
        return
    added = await db.scalar(
        select(func.count()).select_from(Job)
        .where(Job.submitted_by == viewer.id, Job.created_at > now() - timedelta(hours=24))
    )
    if added >= DAILY_LIMIT:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            detail=f"You can add up to {DAILY_LIMIT} jobs a day. Try again tomorrow.")


async def company_for(db: AsyncSession, name: str) -> int:
    company_id = await get_or_create_company(db, name)
    if company_id is None:              # e.g. "..." has no letters left
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="Enter the company name.")
    return company_id


def approve(job: Job, admin: User) -> None:
    at = now()
    job.status = "approved"
    job.reviewed_by, job.reviewed_at = admin.id, at
    job.approved_at, job.expires_at = at, at + OPEN_FOR
    job.reject_reason = None


async def create_job(db: AsyncSession, payload, viewer: User) -> dict:
    await check_daily_limit(db, viewer)
    job = Job(
        company_id=await company_for(db, payload.company_name),
        title=payload.title, location=payload.location, experience=payload.experience,
        description=payload.description, source_url=payload.source_url,
        submitted_by=viewer.id,
    )
    if is_admin(viewer):
        approve(job, viewer)           # the page asks the admin to confirm first
    db.add(job)
    await db.commit()
    return await get_job(db, job.id, viewer)


# ---------------------------------------------------------------- C3: edit / delete
async def find_job_to_change(db: AsyncSession, job_id: int, viewer: User) -> Job:
    """Admins may change any job; the person who added it only while pending."""
    job, _ = await find_job(db, job_id, viewer)
    if not is_admin(viewer) and not (job.submitted_by == viewer.id and job.status == "pending"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="You can change your own job only until an admin reviews it.")
    return job


async def update_job(db: AsyncSession, job_id: int, payload, viewer: User) -> dict:
    job = await find_job_to_change(db, job_id, viewer)
    job.company_id = await company_for(db, payload.company_name)
    job.title, job.location, job.experience = payload.title, payload.location, payload.experience
    job.description, job.source_url = payload.description, payload.source_url
    await db.commit()
    return await get_job(db, job.id, viewer)


async def delete_job(db: AsyncSession, job_id: int, viewer: User) -> None:
    job = await find_job_to_change(db, job_id, viewer)
    await db.delete(job)
    await db.commit()


# ---------------------------------------------------------------- C4: admin review
async def approve_job(db: AsyncSession, job_id: int, admin: User) -> dict:
    job, _ = await find_job(db, job_id, admin)
    if job.status != "pending":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Only a pending job can be approved.")
    approve(job, admin)
    await db.commit()
    return await get_job(db, job.id, admin)


async def reject_job(db: AsyncSession, job_id: int, reason: str, admin: User) -> dict:
    job, _ = await find_job(db, job_id, admin)
    if job.status != "pending":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Only a pending job can be rejected.")
    job.status, job.reject_reason = "rejected", reason
    job.reviewed_by, job.reviewed_at = admin.id, now()
    await db.commit()
    return await get_job(db, job.id, admin)


async def close_job(db: AsyncSession, job_id: int, admin: User) -> dict:
    job, _ = await find_job(db, job_id, admin)
    if shown_status(job, now()) != "approved":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Only an open job can be closed.")
    job.status = "closed"
    await db.commit()
    return await get_job(db, job.id, admin)
