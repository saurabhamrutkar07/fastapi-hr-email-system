"""
Laptop worker API (app/api/worker.py). Only a worker token opens these routes;
a user's login doesn't.

- POST /worker/claim               the next upload to read (204 when there is none)
- POST /worker/jobs/{id}/renew     still reading: keep the 5-minute lease going
- POST /worker/jobs/{id}/result    what the AI found
- POST /worker/jobs/{id}/fail      couldn't read it (tried again, up to 3 times)
- GET  /worker/embeddings/todo     jobs that need a JD vector (up to 20)
- POST /worker/embeddings          the vectors the worker made (saved only if the job didn't change)
- GET  /worker/chunks/todo         resume and JD chunks that need a vector (up to 20)
- POST /worker/chunks              their vectors (saved if the chunk still exists)

The rules themselves live in app/services/worker_service.py and
app/services/embedding_service.py. When an upload is
done or has failed for good, its uploader gets an email (app/services/upload_notices.py).
"""
from fastapi import APIRouter, BackgroundTasks, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.worker_auth import get_current_worker
from app.database.database import get_db
from app.models.models import WorkerToken
from app.schemas.worker import ChunkBatch, ChunkTodo, DraftJob, DraftResult, EmbeddingBatch, EmbeddingTodo, LeaseResponse, WorkerFailure, WorkerJob, WorkerResult
from app.services import draft_service, embedding_service, upload_notices, worker_service

router = APIRouter(dependencies=[Depends(get_current_worker)])


@router.post("/claim", response_model=WorkerJob, responses={204: {"description": "Nothing to read"}})
async def claim(background: BackgroundTasks, worker: WorkerToken = Depends(get_current_worker),
                db: AsyncSession = Depends(get_db)):
    gave_up: list[int] = []
    job = await worker_service.claim(db, worker, gave_up)
    for job_id in gave_up:
        await upload_notices.tell_uploader(db, job_id, background)
    return job if job else Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/jobs/{job_id}/renew", response_model=LeaseResponse)
async def renew(job_id: int, worker: WorkerToken = Depends(get_current_worker), db: AsyncSession = Depends(get_db)):
    return await worker_service.renew(db, job_id, worker)


@router.post("/jobs/{job_id}/result")
async def result(job_id: int, payload: WorkerResult, background: BackgroundTasks,
                 worker: WorkerToken = Depends(get_current_worker), db: AsyncSession = Depends(get_db)):
    answer = await worker_service.save_result(db, job_id, worker, payload)
    await upload_notices.tell_uploader(db, job_id, background)
    return answer


@router.post("/jobs/{job_id}/fail")
async def fail(job_id: int, payload: WorkerFailure, background: BackgroundTasks,
               worker: WorkerToken = Depends(get_current_worker), db: AsyncSession = Depends(get_db)):
    answer = await worker_service.fail(db, job_id, worker, payload.error)
    await upload_notices.tell_uploader(db, job_id, background)
    return answer

@router.get("/embeddings/todo", response_model=list[EmbeddingTodo])
async def embeddings_todo(db: AsyncSession = Depends(get_db)):
    return await embedding_service.jobs_to_embed(db)


@router.post("/embeddings")
async def save_embeddings(payload: EmbeddingBatch, db: AsyncSession = Depends(get_db)):
    saved = await embedding_service.save_embeddings(db, [item.model_dump() for item in payload.items])
    return {"saved": saved}


@router.get("/chunks/todo", response_model=list[ChunkTodo])
async def chunks_todo(db: AsyncSession = Depends(get_db)):
    return await embedding_service.chunks_to_embed(db)


@router.post("/chunks")
async def save_chunks(payload: ChunkBatch, db: AsyncSession = Depends(get_db)):
    saved = await embedding_service.save_chunk_embeddings(db, [item.model_dump() for item in payload.items])
    return {"saved": saved}



# ---------------------------------------------------------------- AI email drafts (Step 20 t4)
@router.post("/drafts/claim", response_model=DraftJob, responses={204: {"description": "No draft to write"}})
async def claim_draft(worker: WorkerToken = Depends(get_current_worker), db: AsyncSession = Depends(get_db)):
    """The oldest draft waiting, with the job and the resume pieces to write it from."""
    draft = await draft_service.claim_draft(db, worker)
    return draft if draft else Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/drafts/{draft_id}/result")
async def draft_result(draft_id: int, payload: DraftResult, worker: WorkerToken = Depends(get_current_worker),
                       db: AsyncSession = Depends(get_db)):
    """The written draft: the server rebuilds the body from the sentences and checks it again."""
    return await draft_service.save_draft(db, draft_id, worker, payload)


@router.post("/drafts/{draft_id}/fail")
async def draft_fail(draft_id: int, payload: WorkerFailure, worker: WorkerToken = Depends(get_current_worker),
                     db: AsyncSession = Depends(get_db)):
    return await draft_service.fail_draft(db, draft_id, worker, payload.error)
