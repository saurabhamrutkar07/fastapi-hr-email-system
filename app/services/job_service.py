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
- Application tracker: each user keeps one status per approved or closed job
  (saved ... offer). Only admins see other people's statuses.
"""
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import and_, delete, func, or_, select, true
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.repositories import get_or_create_company
from app.models.models import Company, EmailTransaction, HRContactsV2, Job, JobApplication,User
from app.ai.embeddings import job_text
from app.services.chunk_service import replace_chunks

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


def to_response(job: Job, company: str, viewer: User, at: datetime, hr_count: int, emailed_count: int, my_status: str | None = None, trackers: list[dict] | None = None) -> dict:
    return {
        "id": job.id, "company_id": job.company_id, "company": company,
        "title": job.title, "location": job.location, "experience": job.experience,
        "description": job.description, "source_url": job.source_url,
        "status": shown_status(job, at), "reject_reason": job.reject_reason,
        "approved_at": job.approved_at, "expires_at": job.expires_at,
        "created_at": job.created_at, "submitted_by_me": job.submitted_by == viewer.id,
        "hr_count": hr_count,
        "emailed_count": emailed_count,
        "my_status": my_status,
        "trackers": trackers,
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


async def my_statuses(db: AsyncSession, viewer: User, job_ids: set[int]) -> dict[int, str]:
    """This person's application status for each of these jobs, in one query."""
    if not job_ids:
        return {}
    rows = await db.execute(
        select(JobApplication.job_id, JobApplication.status)
        .where(JobApplication.user_id == viewer.id, JobApplication.job_id.in_(job_ids))
    )
    return dict(rows.all())


async def trackers_for(db: AsyncSession, job_ids: set[int]) -> dict[int, list[dict]]:
    """Admins only: everyone tracking each of these jobs, latest change first, in one query."""
    if not job_ids:
        return {}
    rows = await db.execute(
        select(JobApplication.job_id, User.name, JobApplication.status)
        .join(User, User.id == JobApplication.user_id)
        .where(JobApplication.job_id.in_(job_ids))
        .order_by(JobApplication.updated_at.desc())
    )
    found: dict[int, list[dict]] = {}
    for job_id, name, application_status in rows.all():
        found.setdefault(job_id, []).append({"name": name, "status": application_status})
    return found


async def responses(db: AsyncSession, viewer: User, rows: list, at: datetime) -> list[dict]:
    """(job, company name) rows -> what the API returns, with every count and
    status loaded in a few grouped queries, never one query per job."""
    job_ids = {job.id for job, _ in rows}
    counts = await hr_counts(db, {job.company_id for job, _ in rows})
    emailed = await emailed_counts(db, viewer, job_ids)
    mine = await my_statuses(db, viewer, job_ids)
    trackers = await trackers_for(db, job_ids) if is_admin(viewer) else None
    return [
        to_response(job, company, viewer, at, counts.get(job.company_id, 0), emailed.get(job.id, 0),
                    mine.get(job.id), trackers.get(job.id, []) if trackers is not None else None)
        for job, company in rows
    ]


def visible_to(viewer: User):
    """SQL condition: the jobs this person may see."""
    if is_admin(viewer):
        return true()
    return or_(Job.status.in_(["approved", "closed"]), Job.submitted_by == viewer.id)


def has_status(wanted: str, at: datetime, viewer: User):
    """SQL condition for the status people see (see shown_status).
    "tracked": the jobs this person has given an application status."""
    if wanted == "tracked":
        return Job.id.in_(select(JobApplication.job_id).where(JobApplication.user_id == viewer.id))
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
        .where(visible_to(viewer), has_status(wanted, at, viewer))
        .order_by(Job.created_at.desc(), Job.id.desc())
        .limit(limit).offset(offset)
    )
    if company_id is not None:
        query = query.where(Job.company_id == company_id)
    rows = (await db.execute(query)).all()
    return await responses(db, viewer, rows, at)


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
    return (await responses(db, viewer, [(job, company)], now()))[0]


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
    await db.flush()                                                # gives job.id
    await replace_chunks(db, job.description, job_id=job.id)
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
    old_text = job_text(job.title, job.description)          # the text the current vector was made from
    old_jd = job.description
    job.company_id = await company_for(db, payload.company_name)
    job.title, job.location, job.experience = payload.title, payload.location, payload.experience
    job.description, job.source_url = payload.description, payload.source_url
    if job_text(job.title, job.description) != old_text:
        job.embedding, job.embedding_model = None, None      # the old vector describes the old JD; the worker makes a new one
        job.skills, job.skills_model = None, None              # the old skills describe the old JD; the next run reads it again
    if job.description != old_jd:
        await replace_chunks(db, job.description, job_id=job.id)    # new JD = new chunks (none if it was removed)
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



# ---------------------------------------------------------------- C5: application tracker
async def set_my_status(db: AsyncSession, job_id:int, new_status:str, viewer:User) -> dict:
    """Saves where I am with a job: any status, forward or back. Only approved or
    closed jobs (an interview can come after the 30 days). One row per user and 
     job: INSERT ... ON CONFLICT updates it, safe even for two clicks at once."""
    job, _ = await find_job(db, job_id, viewer)
    if job.status not in ("approved", "closed"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="You can track a job once an admin has approved it.")

    await db.execute(
        pg_insert(JobApplication)
        .values(user_id = viewer.id, job_id = job.id, status = new_status )
        .on_conflict_do_update(
            constraint="uq_job_applications_user_job",
            set_={"status":new_status, "updated_at": func.now()},
        )
    )
    await db.commit()
    return await get_job(db,job.id, viewer)


async def clear_my_status(db:AsyncSession, job_id:int, viewer:User)-> None:
    """Stops tracking a job. Fine to call again when nothing is tracked."""
    job, _ = await find_job(db,job_id, viewer)
    await db.execute(delete(JobApplication).where(JobApplication.user_id == viewer.id, JobApplication.job_id == job.id))
    await db.commit()


async def mark_emailed(db:AsyncSession, user_id: int, job_id:int) -> None:
    """After an email for a job goes out: status "emailed", but only over no
    status or "saved". Someone at "interview" stays at "interview"."""
    await db.execute(
        pg_insert(JobApplication)
        .values(user_id = user_id, job_id=job_id, status="emailed")
        .on_conflict_do_update(
            constraint="uq_job_applications_user_job",
            set_={"status": "emailed", "updated_at": func.now()},
            where=JobApplication.status == "saved",
        )
    )