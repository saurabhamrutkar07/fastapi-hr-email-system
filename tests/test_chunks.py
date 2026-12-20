"""
Resume and JD chunks for RAG (Step 20): when they are made and replaced, how
the backfill fills the gaps, and the worker routes that give them vectors.
S3 is faked (conftest.py); the resume PDF is built here so it has real text.
"""
from botocore.exceptions import ClientError
from sqlalchemy import select

from app.ai.chunking import chunk_text
from app.core.s3_storage import s3_storage
from app.ai.embeddings import DIMENSIONS, MODEL_TAG
from app.cli.chunks import backfill
from app.database.database import AsyncSessionLocal
from app.models.models import ExtractionJob, Job, TextChunk
from tests.helpers import headers_for
from tests.test_jobs import JOB, add_job
from tests.test_upload_review import edit, post, submitted
from tests.test_worker import as_worker, make_worker

LONG_JD = "Responsibilities\nBuild APIs with FastAPI.\n\nRequirements\n3+ years of Python and PostgreSQL."
VECTOR = [0.5] * DIMENSIONS


def tiny_pdf(lines: list[str]) -> bytes:
    """A one-page PDF with real text in it (a fake resume, example.com data only)."""
    ops = ["BT /F1 11 Tf 50 750 Td 14 TL"] + [f"({line}) Tj T*" for line in lines] + ["ET"]
    stream = "\n".join(ops).encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    pdf, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(pdf)
    pdf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    pdf += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    pdf += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return pdf


RESUME_PDF = tiny_pdf(["Priya Test", "priya.test@example.com", "SKILLS", "Python, FastAPI, PostgreSQL",
                       "PROJECTS", "ColdReach: cold emails to HRs, with an AI reader for job posts"])


async def chunks_of(*, resume_id=None, job_id=None) -> list[tuple]:
    """(id, position, heading, text) of an owner's chunks, in order."""
    owner = TextChunk.resume_id == resume_id if resume_id is not None else TextChunk.job_id == job_id
    async with AsyncSessionLocal() as session:
        rows = (await session.scalars(select(TextChunk).where(owner).order_by(TextChunk.position))).all()
    return [(c.id, c.position, c.heading, c.text) for c in rows]


def without_ids(chunks):
    return [c[1:] for c in chunks]


async def upload_resume(client, who, pdf=RESUME_PDF):
    r = await client.post("/resumes/upload", headers=headers_for(who),
                          files={"file": ("cv.pdf", pdf, "application/pdf")})
    assert r.status_code == 201, r.text
    return r.json()["id"]


# ------------------------------------------------------------- made and replaced

async def test_an_uploaded_resume_is_cut_at_its_headings(client, user):
    resume_id = await upload_resume(client, user)
    assert without_ids(await chunks_of(resume_id=resume_id)) == [
        (0, None, "Priya Test\npriya.test@example.com"),
        (1, "Skills", "Python, FastAPI, PostgreSQL"),
        (2, "Projects", "ColdReach: cold emails to HRs, with an AI reader for job posts"),
    ]


async def test_a_pdf_with_no_words_still_uploads_with_no_chunks(client, user):
    resume_id = await upload_resume(client, user, pdf=b"%PDF-1.4 not really a pdf")
    assert await chunks_of(resume_id=resume_id) == []


async def test_a_new_job_is_cut_from_its_jd_and_a_job_without_one_has_none(client, admin):
    job = await add_job(client, admin, description=LONG_JD)
    assert without_ids(await chunks_of(job_id=job["id"])) == [
        (0, "Responsibilities", "Build APIs with FastAPI."),
        (1, "Requirements", "3+ years of Python and PostgreSQL."),
    ]
    bare = await add_job(client, admin, title="QA Engineer", description=None)
    assert await chunks_of(job_id=bare["id"]) == []


async def test_editing_the_jd_replaces_the_chunks_but_other_edits_keep_them(client, admin):
    job = await add_job(client, admin, description=LONG_JD)
    before = await chunks_of(job_id=job["id"])
    url = f"/jobs/{job['id']}"
    await client.put(url, headers=headers_for(admin), json={**JOB, "description": LONG_JD, "location": "Pune"})
    assert await chunks_of(job_id=job["id"]) == before               # same ids: their vectors stay
    await client.put(url, headers=headers_for(admin), json={**JOB, "description": "Must have\nDjango"})
    after = await chunks_of(job_id=job["id"])
    assert without_ids(after) == [(0, "Must have", "Django")]
    assert not {c[0] for c in after} & {c[0] for c in before}         # new ids, the old chunks are gone
    await client.put(url, headers=headers_for(admin), json={**JOB, "description": None})
    assert await chunks_of(job_id=job["id"]) == []


async def test_approving_an_upload_cuts_the_new_jobs_jd(client, user, admin):
    upload_id = await submitted(client, user, edit(job={"title": "QA Engineer", "description": LONG_JD}))
    assert (await post(client, admin, upload_id, "approve")).status_code == 200
    async with AsyncSessionLocal() as session:
        job_id = (await session.get(ExtractionJob, upload_id)).job_id
        description = (await session.get(Job, job_id)).description
    assert [(c[2], c[3]) for c in await chunks_of(job_id=job_id)] == [
        (c.heading, c.text) for c in chunk_text(description)]


async def test_deleting_a_job_deletes_its_chunks(client, admin):
    job = await add_job(client, admin, description=LONG_JD)
    assert (await client.delete(f"/jobs/{job['id']}", headers=headers_for(admin))).status_code in (200, 204)
    assert await chunks_of(job_id=job["id"]) == []                   # ON DELETE CASCADE


# ------------------------------------------------------------- backfill

async def test_the_backfill_cuts_what_has_no_chunks_and_is_safe_to_run_again(client, user, admin, fakes):
    resume_id = await upload_resume(client, user)
    job = await add_job(client, admin, description=LONG_JD)
    async with AsyncSessionLocal() as session:                      # as if saved before Step 20
        for chunk in (await session.scalars(select(TextChunk))).all():
            await session.delete(chunk)
        await session.commit()

    await backfill()
    first = (await chunks_of(resume_id=resume_id), await chunks_of(job_id=job["id"]))
    assert len(first[0]) == 3 and len(first[1]) == 2
    await backfill()
    assert (await chunks_of(resume_id=resume_id), await chunks_of(job_id=job["id"])) == first   # nothing doubled


async def test_the_backfill_skips_a_resume_missing_from_s3(client, user, fakes, monkeypatch, capsys):
    resume_id = await upload_resume(client, user)
    async with AsyncSessionLocal() as session:
        for chunk in (await session.scalars(select(TextChunk).where(TextChunk.resume_id == resume_id))).all():
            await session.delete(chunk)
        await session.commit()

    def gone(key):                                                    # what real S3 says for a missing file
        raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
    monkeypatch.setattr(s3_storage, "download_file", gone)

    await backfill()
    assert f"resume #{resume_id}: couldn't download it (NoSuchKey)" in capsys.readouterr().out
    assert await chunks_of(resume_id=resume_id) == []


# ------------------------------------------------------------- worker routes

async def test_the_chunk_todo_lists_chunks_without_a_vector(client, admin):
    token = await make_worker()
    job = await add_job(client, admin, description=LONG_JD)
    r = await client.get("/worker/chunks/todo", headers=as_worker(token))
    assert r.status_code == 200
    assert r.json() == [{"chunk_id": c[0], "text": c[3]} for c in await chunks_of(job_id=job["id"])]


async def test_a_chunk_vector_is_saved_and_leaves_the_todo(client, admin):
    token = await make_worker()
    job = await add_job(client, admin, description=LONG_JD)
    first = (await chunks_of(job_id=job["id"]))[0][0]
    r = await client.post("/worker/chunks", headers=as_worker(token),
                          json={"items": [{"chunk_id": first, "model": MODEL_TAG, "embedding": VECTOR}]})
    assert r.json() == {"saved": 1}
    async with AsyncSessionLocal() as session:
        chunk = await session.get(TextChunk, first)
        assert list(chunk.embedding) == VECTOR and chunk.embedding_model == MODEL_TAG
    todo = (await client.get("/worker/chunks/todo", headers=as_worker(token))).json()
    assert first not in [t["chunk_id"] for t in todo]


async def test_a_vector_for_a_replaced_chunk_or_another_model_is_not_saved(client, admin):
    token = await make_worker()
    job = await add_job(client, admin, description=LONG_JD)
    old = (await chunks_of(job_id=job["id"]))[0][0]
    current = (await chunks_of(job_id=job["id"]))[1][0]
    await client.put(f"/jobs/{job['id']}", headers=headers_for(admin), json={**JOB, "description": "Must have\nDjango"})
    items = [{"chunk_id": old, "model": MODEL_TAG, "embedding": VECTOR},                       # replaced by the edit
             {"chunk_id": current, "model": "some-other-model/search_query", "embedding": VECTOR}]
    r = await client.post("/worker/chunks", headers=as_worker(token), json={"items": items})
    assert r.json() == {"saved": 0}


async def test_a_chunk_vector_must_have_exactly_768_numbers(client, admin):
    token = await make_worker()
    job = await add_job(client, admin, description=LONG_JD)
    first = (await chunks_of(job_id=job["id"]))[0][0]
    r = await client.post("/worker/chunks", headers=as_worker(token),
                          json={"items": [{"chunk_id": first, "model": MODEL_TAG, "embedding": [0.5] * 767}]})
    assert r.status_code == 422


async def test_a_users_login_does_not_open_the_chunk_routes(client, user):
    r = await client.get("/worker/chunks/todo", headers=headers_for(user))
    assert r.status_code == 401
