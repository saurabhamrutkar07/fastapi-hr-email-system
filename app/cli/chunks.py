"""
Makes the chunks that are missing (Step 20): for resumes uploaded and jobs
saved before chunks existed. Safe to run again: anything that already has
chunks is skipped. Run it where the database is:

    python -m app.cli.chunks                                        (laptop)
    docker compose exec -T api python -m app.cli.chunks             (server)
"""

import asyncio

from botocore.exceptions import ClientError
from sqlalchemy import exists, select

from app.core.s3_storage import s3_storage
from app.database.database import AsyncSessionLocal, engine
from app.models.models import Job, TextChunk, UserResume
from app.services.chunk_service import replace_chunks, resume_text


async def backfill()-> None:
    async with AsyncSessionLocal() as db:
        # resumes with no chunks yet 
        resumes = (await db.scalars(
            select(UserResume).where(~exists().where(TextChunk.resume_id == UserResume.id))
        )).all()
        for resume in resumes:
            try:
                pdf = await asyncio.to_thread(s3_storage.download_file, resume.file_path)
            except ClientError as error:
                print(f"resume #{resume.id}: couldn't download it ({error.response['Error']['Code']})")
                continue
            made = await replace_chunks(db, resume_text(pdf), resume_id=resume.id)
            print(f"resume #{resume.id} (User {resume.user_id}, v{resume.version_number}): {made} chunks")

        # jobs with a JD and no chunks yet 
        jobs = (await db.scalars(
            select(Job).where(Job.description.is_not(None),
                              ~exists().where(TextChunk.job_id == Job.id))
        )).all()
        for job in jobs:
            made = await replace_chunks(db, job.description, job_id=job.id)
            print(f"job #{job.id}: {made} chunks")

        await db.commit()
        print(f"Done: {len(resumes)} resume(s), {len(jobs)} job(s) checked.")
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(backfill())