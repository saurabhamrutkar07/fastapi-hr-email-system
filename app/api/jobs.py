"""
Job openings API (app/api/jobs.py). Every route needs a signed-in user.

- GET    /jobs                  jobs I may see (?status=open|closed|pending|rejected|tracked, ?company_id=)
- GET    /jobs/{id}             one job
- POST   /jobs                  add a job: pending until an admin approves; an admin's is approved
- PUT    /jobs/{id}             edit: my own pending job, or any job for an admin
- DELETE /jobs/{id}             delete: same rule as edit
- POST   /jobs/{id}/approve     admins only
- POST   /jobs/{id}/reject      admins only, with a reason
- POST   /jobs/{id}/close       admins only
- GET    /jobs/{id}/similar     admins only: jobs like this one (same company, closest JD)
- GET    /jobs/{id}/match       how well my active resume fits it: skills matched, missing, a level
- PUT    /jobs/{id}/my-status   my application status for this job (saved ... offer)
- DELETE /jobs/{id}/my-status   stop tracking it

The rules themselves live in app/services/job_service.py.
"""
from typing import Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user, require_admin
from app.database.database import get_db
from app.models.models import User
from app.schemas.jobs import JobMatch, JobRequest, JobResponse, MyStatusRequest, RejectRequest, SimilarJob
from app.services import embedding_service, job_service, match_service, skills_service

router = APIRouter(dependencies=[Depends(get_current_user)])


@router.get("", response_model=list[JobResponse])
async def list_jobs(
    status_filter: Literal["open", "closed", "pending", "rejected", "tracked"] = Query("open", alias="status"),
    company_id: Optional[int] = Query(None),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Newest first. Pending and rejected show only my own jobs (all of them for admins).
    "tracked": the jobs I gave an application status, open or closed."""
    return await job_service.list_jobs(db, current_user, status_filter, company_id, limit, offset)


@router.get("/{job_id}", response_model=JobResponse)
async def get_job(job_id: int, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await job_service.get_job(db, job_id, current_user)


@router.post("", response_model=JobResponse, status_code=status.HTTP_201_CREATED)
async def add_job(payload: JobRequest, background: BackgroundTasks, current_user: User = Depends(get_current_user),
                  db: AsyncSession = Depends(get_db)):
    job = await job_service.create_job(db, payload, current_user)
    background.add_task(embedding_service.embed_missing_quietly)     # its vectors, after the response (Step 20 t8)
    background.add_task(skills_service.read_missing_skills_quietly)  # its skills, after the response (Step 21)
    return job


@router.put("/{job_id}", response_model=JobResponse)
async def edit_job(job_id: int, payload: JobRequest, background: BackgroundTasks,
                   current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    job = await job_service.update_job(db, job_id, payload, current_user)
    background.add_task(embedding_service.embed_missing_quietly)     # a new JD clears its vectors; make new ones
    background.add_task(skills_service.read_missing_skills_quietly)  # and its skills; read them again
    return job


@router.delete("/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_job(job_id: int, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await job_service.delete_job(db, job_id, current_user)

# ---------------------------------------------------------------- application tracker
@router.put("/{job_id}/my-status", response_model=JobResponse)
async def set_my_status(job_id: int, payload: MyStatusRequest, current_user: User = Depends(get_current_user),
                        db: AsyncSession = Depends(get_db)):
    return await job_service.set_my_status(db, job_id, payload.status, current_user)


@router.delete("/{job_id}/my-status", status_code=status.HTTP_204_NO_CONTENT)
async def clear_my_status(job_id: int, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await job_service.clear_my_status(db, job_id, current_user)

# ---------------------------------------------------------------- admins only
@router.post("/{job_id}/approve", response_model=JobResponse)
async def approve_job(job_id: int, admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    return await job_service.approve_job(db, job_id, admin)


@router.post("/{job_id}/reject", response_model=JobResponse)
async def reject_job(job_id: int, payload: RejectRequest, admin: User = Depends(require_admin),
                     db: AsyncSession = Depends(get_db)):
    return await job_service.reject_job(db, job_id, payload.reason, admin)


@router.post("/{job_id}/close", response_model=JobResponse)
async def close_job(job_id: int, admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    return await job_service.close_job(db, job_id, admin)


@router.get("/{job_id}/similar", response_model=list[SimilarJob])
async def similar_jobs(job_id: int, admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    """Jobs at the same company with the closest JD; empty until the laptop worker has made this job's vector."""
    return await embedding_service.similar_jobs(db, job_id)


@router.get("/{job_id}/match", response_model=JobMatch)
async def match(job_id: int, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Skills the JD asks for that my active resume shows, and the ones it doesn't. No AI: works with the worker off."""
    return await match_service.match_for_job(db, current_user, job_id)
