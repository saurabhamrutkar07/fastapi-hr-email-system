"""
Laptop worker API (app/api/worker.py). Only a worker token opens these routes;
a user's login doesn't.

- POST /worker/claim               the next upload to read (204 when there is none)
- POST /worker/jobs/{id}/renew     still reading: keep the 5-minute lease going
- POST /worker/jobs/{id}/result    what the AI found
- POST /worker/jobs/{id}/fail      couldn't read it (tried again, up to 3 times)

The rules themselves live in app/services/worker_service.py.
"""
from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.worker_auth import get_current_worker
from app.database.database import get_db
from app.models.models import WorkerToken
from app.schemas.worker import LeaseResponse, WorkerFailure, WorkerJob, WorkerResult
from app.services import worker_service

router = APIRouter(dependencies=[Depends(get_current_worker)])


@router.post("/claim", response_model=WorkerJob, responses={204: {"description": "Nothing to read"}})
async def claim(worker: WorkerToken = Depends(get_current_worker), db: AsyncSession = Depends(get_db)):
    job = await worker_service.claim(db, worker)
    return job if job else Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/jobs/{job_id}/renew", response_model=LeaseResponse)
async def renew(job_id: int, worker: WorkerToken = Depends(get_current_worker), db: AsyncSession = Depends(get_db)):
    return await worker_service.renew(db, job_id, worker)


@router.post("/jobs/{job_id}/result")
async def result(job_id: int, payload: WorkerResult, worker: WorkerToken = Depends(get_current_worker),
                 db: AsyncSession = Depends(get_db)):
    return await worker_service.save_result(db, job_id, worker, payload)


@router.post("/jobs/{job_id}/fail")
async def fail(job_id: int, payload: WorkerFailure, worker: WorkerToken = Depends(get_current_worker),
               db: AsyncSession = Depends(get_db)):
    return await worker_service.fail(db, job_id, worker, payload.error)
