"""
Clear status for AI uploads (Step 17, task 7): is the AI on, upload limits,
and the email an uploader gets when the AI has finished.

No model runs here; the worker routes are called the way the laptop worker calls them.
"""
import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import update

from app.core.worker_auth import hash_token, new_token
from app.database.database import AsyncSessionLocal
from app.models.models import ExtractionJob, WorkerToken
from app.services import extraction_service, worker_service
from tests.helpers import headers_for

POST = "Hiring at Zoho. Mail Priya Sharma at priya@zoho.com or call 98765 43210."
GOOD = {"company": "Zoho", "job": None, "contacts": [
    {"name": "Priya Sharma", "job_title": "HR", "email": "priya@zoho.com", "phone": "+91 98765 43210"}]}
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 100


def now():
    return datetime.now(timezone.utc)


async def make_worker(name="saurabh-laptop", last_used=None, revoked=False):
    token = new_token()
    async with AsyncSessionLocal() as session:
        session.add(WorkerToken(name=name, token_hash=hash_token(token), last_used_at=last_used,
                                revoked_at=now() if revoked else None))
        await session.commit()
    return token


def as_worker(token):
    return {"Authorization": f"Bearer {token}"}


async def add_uploads(user, count, status="done", hours_ago=0):
    """Rows straight into the table, each with its own text so none is a repeat."""
    async with AsyncSessionLocal() as session:
        for n in range(count):
            session.add(ExtractionJob(user_id=user.id, text=f"{POST} ({status} {hours_ago} {n})", status=status,
                                      created_at=now() - timedelta(hours=hours_ago)))
        await session.commit()


async def add_upload(user, **fields):
    async with AsyncSessionLocal() as session:
        job = ExtractionJob(user_id=user.id, text=POST, **fields)
        session.add(job)
        await session.commit()
        await session.refresh(job)
        return job.id


async def upload_text(client, who, text="A brand new post: hiring at Acme, mail hr@acme.example"):
    return await client.post("/extractions", headers=headers_for(who), data={"text": text})


async def claimed(client, token, user):
    """An upload this worker is holding, as the claim route gave it."""
    job_id = await add_upload(user)
    r = await client.post("/worker/claim", headers=as_worker(token))
    assert r.json()["id"] == job_id
    return job_id


def result_body(raw=None):
    return {"raw": json.dumps(GOOD) if raw is None else raw, "model": "qwen2.5vl:7b", "prompt_version": "extract-v3",
            "source_kind": "text", "tokens_in": 165, "tokens_out": 90, "seconds": 31.5}


# ---------------------------------------------------------------- limits
async def test_twenty_uploads_a_day_then_429(client, user):
    await add_uploads(user, extraction_service.DAILY_UPLOADS - 1)
    assert (await upload_text(client, user)).status_code == 201       # the 20th
    r = await upload_text(client, user, "Another new post: hiring at Beta, mail hr@beta.example")
    assert r.status_code == 429
    assert r.json()["detail"] == "You can send 20 uploads a day. Try again tomorrow."


async def test_uploads_older_than_24_hours_do_not_count(client, user):
    await add_uploads(user, 30, hours_ago=25)
    assert (await upload_text(client, user)).status_code == 201


async def test_five_waiting_then_429_and_finished_ones_do_not_count(client, user):
    await add_uploads(user, 3, status="queued")
    await add_uploads(user, 1, status="processing")
    await add_uploads(user, 6, status="failed")
    await add_uploads(user, 6, status="done")
    assert (await upload_text(client, user)).status_code == 201       # the 5th waiting
    r = await upload_text(client, user, "Another new post: hiring at Beta, mail hr@beta.example")
    assert r.status_code == 429
    assert r.json()["detail"] == "You have 5 uploads waiting for the AI. Send more once they are read."


async def test_other_peoples_uploads_do_not_count(client, user, other_user):
    await add_uploads(other_user, 25)
    await add_uploads(other_user, 6, status="queued")
    assert (await upload_text(client, user)).status_code == 201


async def test_admins_have_no_limit(client, admin):
    await add_uploads(admin, 25)
    await add_uploads(admin, 6, status="queued")
    assert (await upload_text(client, admin)).status_code == 201


async def test_a_refused_upload_saves_nothing_and_sends_nothing_to_s3(client, user, fakes):
    await add_uploads(user, 5, status="queued")
    r = await client.post("/extractions", headers=headers_for(user), files=[("files", ("post.png", PNG, "image/png"))])
    assert r.status_code == 429
    assert fakes.s3 == {}
    r = await client.get("/extractions", headers=headers_for(user))
    assert len(r.json()) == 5


# ---------------------------------------------------------------- is the AI on?
async def test_with_no_worker_the_ai_is_offline(client, user):
    r = await client.get("/extractions/ai-status", headers=headers_for(user))
    assert r.status_code == 200
    assert r.json() == {"online": False, "last_seen": None, "on_server": False}


async def test_a_worker_seen_in_the_last_two_minutes_is_online(client, user):
    await make_worker(last_used=now() - timedelta(seconds=100))
    assert (await client.get("/extractions/ai-status", headers=headers_for(user))).json()["online"] is True


async def test_a_worker_quiet_for_over_two_minutes_is_offline_with_when(client, user):
    seen = now() - timedelta(minutes=3)
    await make_worker(last_used=seen)
    body = (await client.get("/extractions/ai-status", headers=headers_for(user))).json()
    assert body["online"] is False
    assert datetime.fromisoformat(body["last_seen"]) == seen


async def test_the_newest_worker_counts_and_a_revoked_one_never(client, user):
    await make_worker("old-laptop", last_used=now() - timedelta(hours=5))
    await make_worker("stolen", last_used=now(), revoked=True)
    assert (await client.get("/extractions/ai-status", headers=headers_for(user))).json()["online"] is False
    await make_worker("saurabh-laptop", last_used=now() - timedelta(seconds=30))
    assert (await client.get("/extractions/ai-status", headers=headers_for(user))).json()["online"] is True


async def test_asking_for_work_is_the_heartbeat(client, user):
    token = await make_worker()
    assert (await client.get("/extractions/ai-status", headers=headers_for(user))).json()["online"] is False
    await client.post("/worker/claim", headers=as_worker(token))      # 204, nothing to read
    assert (await client.get("/extractions/ai-status", headers=headers_for(user))).json()["online"] is True


async def test_ai_status_needs_a_signed_in_user_not_a_worker(client):
    assert (await client.get("/extractions/ai-status")).status_code == 403    # no login at all
    token = await make_worker()
    assert (await client.get("/extractions/ai-status", headers=as_worker(token))).status_code == 401


async def test_ai_status_is_not_taken_for_an_upload_id(client, user):
    # /extractions/{id} would answer 422 if it were matched first
    assert (await client.get("/extractions/ai-status", headers=headers_for(user))).status_code == 200
    assert (await client.get("/extractions/123456", headers=headers_for(user))).status_code == 404


# ---------------------------------------------------------------- the email when it's done
async def test_when_the_ai_is_done_the_uploader_gets_an_email_without_the_hrs(client, user, fakes):
    token = await make_worker()
    job_id = await claimed(client, token, user)
    r = await client.post(f"/worker/jobs/{job_id}/result", headers=as_worker(token), json=result_body())
    assert r.json() == {"status": "done"}
    assert len(fakes.notices) == 1
    mail = fakes.notices[0]
    assert mail["to"] == user.email
    assert mail["subject"] == f"Your upload #{job_id} is ready to check"
    assert "/uploads" in mail["body"]
    for secret in ("priya@zoho.com", "98765", "Priya"):                # what the AI found stays in the app
        assert secret not in mail["body"] and secret not in mail["subject"]


async def test_a_try_that_goes_back_to_the_queue_sends_nothing(client, user, fakes):
    token = await make_worker()
    job_id = await claimed(client, token, user)
    r = await client.post(f"/worker/jobs/{job_id}/fail", headers=as_worker(token), json={"error": "Ollama crashed"})
    assert r.json() == {"status": "queued"}
    assert fakes.notices == []


async def test_the_last_failed_try_emails_the_reason(client, user, fakes):
    token = await make_worker()
    job_id = await add_upload(user, attempts=2)
    await client.post("/worker/claim", headers=as_worker(token))      # the 3rd try
    r = await client.post(f"/worker/jobs/{job_id}/fail", headers=as_worker(token),
                          json={"error": "Couldn't read it: the PDF is damaged"})
    assert r.json() == {"status": "failed"}
    assert [m["subject"] for m in fakes.notices] == [f"The AI couldn't read your upload #{job_id}"]
    assert "Reason: Couldn't read it: the PDF is damaged" in fakes.notices[0]["body"]


async def test_an_answer_in_the_wrong_shape_on_the_last_try_emails_too(client, user, fakes):
    token = await make_worker()
    job_id = await add_upload(user, attempts=2)
    await client.post("/worker/claim", headers=as_worker(token))
    r = await client.post(f"/worker/jobs/{job_id}/result", headers=as_worker(token), json=result_body(raw="not json"))
    assert r.json() == {"status": "failed"}
    assert "Reason: The AI's answer was not in the expected shape." in fakes.notices[0]["body"]


async def test_an_upload_given_up_while_claiming_emails_its_uploader(client, user, other_user, fakes):
    token = await make_worker()
    stuck = await add_upload(other_user, status="processing", attempts=3, locked_by="closed-laptop",
                             locked_at=now() - timedelta(minutes=6), created_at=now() - timedelta(minutes=9))
    r = await client.post("/worker/claim", headers=as_worker(token))
    assert r.status_code == 204                                       # nothing else to read
    assert [(m["to"], m["subject"]) for m in fakes.notices] == [
        (other_user.email, f"The AI couldn't read your upload #{stuck}")]
    assert "The AI stopped 3 times" in fakes.notices[0]["body"]

    fakes.notices.clear()
    stuck2 = await add_upload(other_user, status="processing", attempts=3, locked_by="closed-laptop",
                              locked_at=now() - timedelta(minutes=6), created_at=now() - timedelta(minutes=9))
    waiting = await add_upload(user)
    r = await client.post("/worker/claim", headers=as_worker(token))
    assert r.json()["id"] == waiting                                  # the next upload is still handed out
    assert [m["subject"] for m in fakes.notices] == [f"The AI couldn't read your upload #{stuck2}"]


async def test_renewing_sends_no_email(client, user, fakes):
    token = await make_worker()
    job_id = await claimed(client, token, user)
    assert (await client.post(f"/worker/jobs/{job_id}/renew", headers=as_worker(token))).status_code == 200
    assert fakes.notices == []


async def test_a_mail_problem_never_fails_the_workers_request(client, user, fakes):
    fakes.notice_mail_down = True
    token = await make_worker()
    job_id = await claimed(client, token, user)
    r = await client.post(f"/worker/jobs/{job_id}/result", headers=as_worker(token), json=result_body())
    assert r.status_code == 200
    async with AsyncSessionLocal() as session:
        assert (await session.get(ExtractionJob, job_id)).status == "done"


async def test_a_worker_no_longer_holding_the_upload_sends_no_email(client, user, fakes):
    token = await make_worker()
    job_id = await claimed(client, token, user)
    async with AsyncSessionLocal() as session:                        # another laptop took it over
        await session.execute(update(ExtractionJob).where(ExtractionJob.id == job_id).values(locked_by="other"))
        await session.commit()
    r = await client.post(f"/worker/jobs/{job_id}/result", headers=as_worker(token), json=result_body())
    assert r.status_code == 409
    assert fakes.notices == []


def test_an_email_that_cant_be_sent_is_logged_by_user_id_not_raised(fakes, monkeypatch):
    # It runs after the response, so the route test above can't see a crash here
    from app.services import upload_notices
    fakes.notice_mail_down = True
    logged = []
    monkeypatch.setattr(upload_notices.logger, "error", logged.append)
    upload_notices.send_quietly(42, "asha@example.com", "subject", "body")
    assert len(logged) == 1
    assert "user 42" in logged[0] and "asha@example.com" not in logged[0]


@pytest.mark.parametrize("status", ["queued", "processing", "submitted", "approved"])
async def test_only_done_and_failed_send_an_email(user, status, fakes):
    from fastapi import BackgroundTasks
    from app.services import upload_notices
    job_id = await add_upload(user, status=status)
    background = BackgroundTasks()
    async with AsyncSessionLocal() as session:
        await upload_notices.tell_uploader(session, job_id, background)
    assert background.tasks == []


def test_the_limits_and_the_online_window():
    assert (extraction_service.DAILY_UPLOADS, extraction_service.WAITING_UPLOADS) == (20, 5)
    assert extraction_service.ONLINE_WINDOW == timedelta(minutes=2)
    assert worker_service.LEASE == timedelta(minutes=5)
