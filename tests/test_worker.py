"""
The laptop worker (Step 17, task 3): worker tokens, the queue it pulls from
(claim, renew, result, fail) and scripts/worker.py.

No model runs here. The routes are called the way the worker calls them;
the script is run with a fake API and a fake AI.
"""
import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select

import app.ai.extractor as extractor_module
from app.cli import worker_tokens as cli
from app.core.worker_auth import PREFIX, hash_token, new_token
from app.database.database import AsyncSessionLocal
from app.models.models import ExtractionJob, WorkerToken
from app.services import worker_service
from tests.helpers import headers_for

GOOD = {"company": "Zoho", "job": None, "contacts": [
    {"name": "Priya Sharma", "job_title": "HR", "email": "Priya@Zoho.com", "phone": "+91 98765 43210"}]}
POST = "Hiring at Zoho. Mail Priya Sharma at priya@zoho.com or call 98765 43210."


def result_body(raw=None, **extra):
    return {"raw": json.dumps(GOOD) if raw is None else raw, "model": "qwen2.5vl:7b", "prompt_version": "extract-v3",
            "source_kind": "text", "tokens_in": 165, "tokens_out": 90, "seconds": 31.5, **extra}


async def make_worker(name="saurabh-laptop", revoked=False):
    token = new_token()
    async with AsyncSessionLocal() as session:
        session.add(WorkerToken(name=name, token_hash=hash_token(token),
                                revoked_at=datetime.now(timezone.utc) if revoked else None))
        await session.commit()
    return token


def as_worker(token):
    return {"Authorization": f"Bearer {token}"}


async def add_upload(user, text=POST, status="queued", age_minutes=0, **fields):
    async with AsyncSessionLocal() as session:
        job = ExtractionJob(user_id=user.id, text=text, status=status,
                            created_at=datetime.now(timezone.utc) - timedelta(minutes=age_minutes), **fields)
        session.add(job)
        await session.commit()
        await session.refresh(job)
        return job.id


async def upload_row(job_id):
    async with AsyncSessionLocal() as session:
        return await session.get(ExtractionJob, job_id)


async def claim(client, token):
    return await client.post("/worker/claim", headers=as_worker(token))


# ---------------------------------------------------------------- tokens
def test_a_token_is_long_random_and_only_its_hash_would_be_kept():
    first, second = new_token(), new_token()
    assert first.startswith(PREFIX) and len(first) >= 40 and first != second
    assert len(hash_token(first)) == 64 and hash_token(first) == hash_token(first) and first not in hash_token(first)


async def test_without_a_token_the_worker_routes_are_closed(client):
    for url in ["/worker/claim", "/worker/jobs/1/renew", "/worker/jobs/1/result", "/worker/jobs/1/fail"]:
        assert (await client.post(url)).status_code == 403


@pytest.mark.parametrize("who", ["user", "admin"])
async def test_a_users_login_does_not_open_the_worker_routes(client, user, admin, who):
    r = await client.post("/worker/claim", headers=headers_for(user if who == "user" else admin))
    assert r.status_code == 401 and r.json()["detail"] == "Not a valid worker token."


async def test_an_unknown_or_revoked_worker_token_is_refused(client):
    revoked = await make_worker("old-laptop", revoked=True)
    for token in [new_token(), revoked, "wk_" + "x" * 43]:
        assert (await claim(client, token)).status_code == 401


async def test_a_worker_token_does_not_open_any_user_route(client):
    token = await make_worker()
    for method, url in [("GET", "/extractions"), ("GET", "/hr-contacts/v2/list"), ("GET", "/users/me"),
                        ("POST", "/extractions")]:
        assert (await client.request(method, url, headers=as_worker(token))).status_code == 401


async def test_each_use_notes_when_the_worker_last_asked(client):
    token = await make_worker()
    assert (await claim(client, token)).status_code == 204
    async with AsyncSessionLocal() as session:
        [worker] = (await session.execute(select(WorkerToken))).scalars().all()
    assert worker.last_used_at is not None


async def test_the_token_tool_prints_the_token_once_and_keeps_only_its_hash(capsys):
    token = await cli.make("saurabh-laptop")
    async with AsyncSessionLocal() as session:
        [row] = (await session.execute(select(WorkerToken))).scalars().all()
    assert row.token_hash == hash_token(token) and token not in row.token_hash and row.revoked_at is None
    with pytest.raises(SystemExit, match="already exists"):
        await cli.make("saurabh-laptop")


async def test_revoking_stops_the_token_and_frees_the_name(client):
    token = await cli.make("saurabh-laptop")
    await cli.revoke("saurabh-laptop")
    assert (await claim(client, token)).status_code == 401
    assert (await cli.make("saurabh-laptop")).startswith(PREFIX)           # the same laptop can get a new token
    with pytest.raises(SystemExit, match="No worker called"):
        await cli.revoke("nobody")


# ---------------------------------------------------------------- claim
async def test_with_nothing_queued_claim_says_204(client):
    assert (await claim(client, await make_worker())).status_code == 204


async def test_claim_takes_the_oldest_and_holds_it_with_a_lease(client, user):
    token = await make_worker()
    newer = await add_upload(user, text=POST + " newer", age_minutes=1)
    older = await add_upload(user, text=POST, age_minutes=5)
    r = await claim(client, token)
    assert r.status_code == 200
    assert r.json() == {"id": older, "text": POST, "files": [], "lease_seconds": 300}
    job = await upload_row(older)
    assert (job.status, job.locked_by, job.attempts) == ("processing", "saurabh-laptop", 1) and job.locked_at
    assert (await claim(client, token)).json()["id"] == newer
    assert (await claim(client, token)).status_code == 204


async def test_files_come_as_short_lived_links_in_order(client, user, monkeypatch):
    asked = []
    monkeypatch.setattr(worker_service.s3_storage, "generate_presigned_url",
                        lambda key, expires_in: asked.append(expires_in) or f"https://fake-s3/{key}")
    job_id = await add_upload(user, text=None, file_keys=["extractions/1/a/1.png", "extractions/1/a/2.jpg"],
                              file_names=["top.png", "bottom.jpg"])
    body = (await claim(client, await make_worker())).json()
    assert body["id"] == job_id and body["text"] is None
    assert body["files"] == [{"name": "top.png", "url": "https://fake-s3/extractions/1/a/1.png"},
                             {"name": "bottom.jpg", "url": "https://fake-s3/extractions/1/a/2.jpg"}]
    assert asked == [600, 600]                                              # the links stop working after 10 minutes


@pytest.mark.parametrize("status", ["done", "failed", "submitted", "approved", "rejected", "discarded"])
async def test_only_uploads_waiting_for_the_ai_are_claimed(client, user, status):
    await add_upload(user, status=status)
    assert (await claim(client, await make_worker())).status_code == 204


async def test_two_workers_never_get_the_same_upload(client, user):
    # One worker holds the oldest upload in an open transaction (FOR UPDATE);
    # another claiming at that moment must skip it, not wait or take it too
    first = await add_upload(user, age_minutes=5)
    second = await add_upload(user, text=POST + " two", age_minutes=1)
    token = await make_worker()
    async with AsyncSessionLocal() as other_worker:
        await other_worker.execute(select(ExtractionJob).where(ExtractionJob.id == first).with_for_update())
        assert (await claim(client, token)).json()["id"] == second
        await other_worker.rollback()


async def test_a_lease_still_running_is_not_taken(client, user):
    await add_upload(user, status="processing", locked_by="other", locked_at=datetime.now(timezone.utc), attempts=1)
    assert (await claim(client, await make_worker())).status_code == 204


async def test_a_run_out_lease_goes_to_the_next_worker_as_another_try(client, user):
    job_id = await add_upload(user, status="processing", locked_by="closed-laptop", attempts=1,
                              locked_at=datetime.now(timezone.utc) - timedelta(minutes=6))
    assert (await claim(client, await make_worker())).json()["id"] == job_id
    job = await upload_row(job_id)
    assert (job.locked_by, job.attempts) == ("saurabh-laptop", 2)


async def test_after_three_stopped_tries_the_upload_fails_instead_of_looping(client, user):
    stuck = await add_upload(user, status="processing", locked_by="closed-laptop", attempts=3, age_minutes=9,
                             locked_at=datetime.now(timezone.utc) - timedelta(minutes=6))
    waiting = await add_upload(user, text=POST + " next", age_minutes=1)
    assert (await claim(client, await make_worker())).json()["id"] == waiting
    job = await upload_row(stuck)
    assert job.status == "failed" and job.error == "The AI stopped 3 times while reading this upload."
    assert job.finished_at is not None


# ---------------------------------------------------------------- renew
async def test_renew_pushes_the_lease_on(client, user):
    token = await make_worker()
    job_id = await add_upload(user)
    await claim(client, token)
    async with AsyncSessionLocal() as session:
        job = await session.get(ExtractionJob, job_id)
        job.locked_at = datetime.now(timezone.utc) - timedelta(minutes=4)
        await session.commit()
    r = await client.post(f"/worker/jobs/{job_id}/renew", headers=as_worker(token))
    assert r.status_code == 200 and r.json() == {"lease_seconds": 300}
    assert (await upload_row(job_id)).locked_at > datetime.now(timezone.utc) - timedelta(seconds=30)


async def test_only_the_worker_holding_an_upload_may_touch_it(client, user):
    mine, other = await make_worker(), await make_worker("other-laptop")
    job_id = await add_upload(user)
    await claim(client, mine)
    for url, body in [("renew", None), ("result", result_body()), ("fail", {"error": "x"})]:
        r = await client.post(f"/worker/jobs/{job_id}/{url}", headers=as_worker(other), json=body)
        assert r.status_code == 409 and r.json()["detail"] == "This upload isn't yours to work on any more."
    assert (await client.post("/worker/jobs/9999/renew", headers=as_worker(mine))).status_code == 409


# ---------------------------------------------------------------- result
async def test_a_result_is_checked_again_and_the_upload_is_ready_to_check(client, user):
    token = await make_worker()
    job_id = await add_upload(user)
    await claim(client, token)
    r = await client.post(f"/worker/jobs/{job_id}/result", headers=as_worker(token), json=result_body())
    assert r.status_code == 200 and r.json() == {"status": "done"}
    job = await upload_row(job_id)
    assert job.status == "done" and job.locked_at is None and job.finished_at is not None
    assert job.result["contacts"][0]["email"] == "priya@zoho.com"          # cleaned by the server's own check
    assert job.result["contacts"][0]["phone"] == "9876543210"
    assert job.raw == json.dumps(GOOD) and job.warnings == []
    assert (job.model, job.prompt_version, job.source_kind) == ("qwen2.5vl:7b", "extract-v3", "text")
    assert (job.tokens_in, job.tokens_out, job.seconds) == (165, 90, 31.5)
    seen = (await client.get(f"/extractions/{job_id}", headers=headers_for(user))).json()
    assert seen["status"] == "done"
    assert (await client.post(f"/worker/jobs/{job_id}/result", headers=as_worker(token),
                              json=result_body())).status_code == 409   # a finished upload can't be sent twice


async def test_the_server_adds_its_own_warnings(client, user):
    token = await make_worker()
    job_id = await add_upload(user)
    await claim(client, token)
    tagged = {**GOOD, "contacts": GOOD["contacts"] + [
        {"name": "Leena Popli", "job_title": None, "email": "priya@zoho.com", "phone": None}]}
    await client.post(f"/worker/jobs/{job_id}/result", headers=as_worker(token), json=result_body(json.dumps(tagged)))
    warnings = (await upload_row(job_id)).warnings
    assert "email 'priya@zoho.com' was on 2 contacts, kept on the first" in warnings
    assert "name 'Leena Popli' is not in the text, check it" in warnings  # the grounding check, from the pasted text


async def test_an_answer_in_the_wrong_shape_counts_as_a_failed_try(client, user):
    token = await make_worker()
    job_id = await add_upload(user)
    await claim(client, token)
    r = await client.post(f"/worker/jobs/{job_id}/result", headers=as_worker(token), json=result_body('{"company": 1}'))
    assert r.json() == {"status": "queued"}
    job = await upload_row(job_id)
    assert job.status == "queued" and job.error == "The AI's answer was not in the expected shape." and job.result is None


@pytest.mark.parametrize("bad", [{"source_kind": "video"}, {"tokens_in": -1}, {"seconds": -2}, {"raw": "x" * 100_001}])
async def test_a_result_with_odd_values_is_refused(client, user, bad):
    token = await make_worker()
    job_id = await add_upload(user)
    await claim(client, token)
    r = await client.post(f"/worker/jobs/{job_id}/result", headers=as_worker(token), json=result_body(**bad))
    assert r.status_code == 422 and (await upload_row(job_id)).status == "processing"


# ---------------------------------------------------------------- fail
async def test_a_failed_read_is_tried_again_then_fails_for_good_with_the_reason(client, user):
    token = await make_worker()
    job_id = await add_upload(user)
    for attempt, expected in [(1, "queued"), (2, "queued"), (3, "failed")]:
        assert (await claim(client, token)).json()["id"] == job_id
        r = await client.post(f"/worker/jobs/{job_id}/fail", headers=as_worker(token), json={"error": "Damaged PNG"})
        assert r.json() == {"status": expected}
    job = await upload_row(job_id)
    assert (job.status, job.attempts, job.error) == ("failed", 3, "Damaged PNG") and job.finished_at
    seen = (await client.get(f"/extractions/{job_id}", headers=headers_for(user))).json()
    assert seen["status"] == "failed" and seen["error"] == "Damaged PNG"   # the uploader sees why
    assert (await claim(client, token)).status_code == 204


async def test_a_failure_needs_a_reason(client, user):
    token = await make_worker()
    job_id = await add_upload(user)
    await claim(client, token)
    for body in [{"error": ""}, {}, {"error": "x" * 501}]:
        assert (await client.post(f"/worker/jobs/{job_id}/fail", headers=as_worker(token), json=body)).status_code == 422


# ---------------------------------------------------------------- scripts/worker.py
def load_worker_script():
    path = Path(__file__).resolve().parent.parent / "scripts" / "worker.py"
    spec = importlib.util.spec_from_file_location("worker_script", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeServer:
    """Plays the server's side of WorkerAPI and records every call."""

    def __init__(self, jobs=(), claim_errors=0, todo=(), chunk_todo=(), drafts=()):
        self.jobs, self.claim_errors, self.calls = list(jobs), claim_errors, []
        self.drafts = list(drafts)              # AI email drafts asked for (Step 20)
        self.todo = list(todo)                  # jobs that need a vector (Step 19)
        self.chunk_todo = list(chunk_todo)      # resume/JD chunks that need a vector (Step 20)

    def __call__(self, url, token):
        self.url, self.token = url, token
        return self

    def claim(self):
        self.calls.append(("claim",))
        if self.claim_errors:
            self.claim_errors -= 1
            raise script.APIError("Can't reach the server")
        return self.jobs.pop(0) if self.jobs else None

    def renew(self, job_id):
        self.calls.append(("renew", job_id))

    def result(self, job_id, payload):
        self.calls.append(("result", job_id, payload))

    def fail(self, job_id, error):
        self.calls.append(("fail", job_id, error))

    def embeddings_todo(self):
        self.calls.append(("embeddings_todo",))
        todo, self.todo = self.todo, []       # hand them out once, like a real server after saving
        return todo

    def save_embeddings(self, items):
        self.calls.append(("save_embeddings", items))
        return {"saved": len(items)}

    def chunks_todo(self):
        self.calls.append(("chunks_todo",))
        todo, self.chunk_todo = self.chunk_todo, []     # handed out once, like the job todo
        return todo

    def save_chunks(self, items):
        self.calls.append(("save_chunks", items))
        return {"saved": len(items)}

    def claim_draft(self):
        self.calls.append(("claim_draft",))
        return self.drafts.pop(0) if self.drafts else None

    def draft_result(self, draft_id, payload):
        self.calls.append(("draft_result", draft_id, payload))
        return {"status": "done"}

    def draft_fail(self, draft_id, error):
        self.calls.append(("draft_fail", draft_id, error))
        return {"status": "queued"}

    def download(self, url):
        self.calls.append(("download", url))
        return b"\x89PNG fake"

    def called(self, name):
        return [c for c in self.calls if c[0] == name]


script = load_worker_script()


@pytest.fixture
def worker(monkeypatch):
    monkeypatch.setenv("WORKER_TOKEN", "wk_test")
    monkeypatch.setattr(script, "ai_is_up", lambda: True)
    pauses = []

    def run(server, rounds, ai=None):
        monkeypatch.setattr(script, "WorkerAPI", server)
        if ai:
            monkeypatch.setattr(script, "extract", ai)
        script.main([], sleep=pauses.append, rounds=rounds)
        return pauses
    return run


class FakeResult:
    raw, model, prompt_version, source_kind = '{"company": null}', "qwen2.5vl:7b", "extract-v3", "text"
    tokens_in, tokens_out, seconds = 100, 50, 12.0


def test_the_worker_needs_its_token(monkeypatch):
    monkeypatch.delenv("WORKER_TOKEN", raising=False)
    with pytest.raises(SystemExit, match="Set WORKER_TOKEN first"):
        script.main([], rounds=1)


def test_it_works_for_the_local_backend_unless_told_live(worker):
    server = FakeServer()
    worker(server, rounds=1)
    assert server.url == "http://localhost:8000" and server.token == "wk_test"
    script.main(["--live"], sleep=lambda s: None, rounds=0)
    assert server.url == "https://saurabhamrutkar.com/api"


def test_with_nothing_to_do_it_waits_10_seconds(worker):
    server = FakeServer()
    assert worker(server, rounds=3) == [10, 10, 10] and len(server.called("claim")) == 3


def test_with_no_upload_it_makes_vectors_for_jobs_that_need_one(worker, monkeypatch):
    monkeypatch.setattr(script, "embed", lambda texts: [[0.5] * 768 for _ in texts])
    server = FakeServer(todo=[{"job_id": 7, "text": "QA Engineer"}, {"job_id": 9, "text": "Python Developer"}])
    pauses = worker(server, rounds=2)
    (_, items), = server.called("save_embeddings")
    assert [(i["job_id"], i["text"], i["model"]) for i in items] == [
        (7, "QA Engineer", script.MODEL_TAG), (9, "Python Developer", script.MODEL_TAG)]
    assert pauses == [10]   # no pause right after saving (more may be waiting); then nothing left


def test_with_no_upload_it_also_makes_vectors_for_resume_and_jd_chunks(worker, monkeypatch):
    monkeypatch.setattr(script, "embed", lambda texts: [[0.5] * 768 for _ in texts])
    server = FakeServer(chunk_todo=[{"chunk_id": 3, "text": "Projects\nColdReach: cold emails to HRs"}])
    pauses = worker(server, rounds=2)
    (_, items), = server.called("save_chunks")
    # no text sent back: a chunk's text never changes, the server only checks the chunk still exists
    assert items == [{"chunk_id": 3, "model": script.MODEL_TAG, "embedding": [0.5] * 768}]
    assert pauses == [10]


def test_if_ollama_fails_while_making_vectors_it_waits_and_keeps_going(worker, monkeypatch, capsys):
    def broken(texts):
        raise script.httpx.ConnectError("Ollama went away")
    monkeypatch.setattr(script, "embed", broken)
    server = FakeServer(todo=[{"job_id": 7, "text": "QA Engineer"}])
    assert worker(server, rounds=2) == [10, 10]
    assert server.called("save_embeddings") == []
    assert "Couldn't make vectors" in capsys.readouterr().out


def test_while_ollama_is_off_it_takes_no_job(worker, monkeypatch):
    monkeypatch.setattr(script, "ai_is_up", lambda: False)
    server = FakeServer(jobs=[{"id": 1, "text": POST, "files": []}])
    worker(server, rounds=2)
    assert server.called("claim") == []


def test_when_the_server_is_down_it_waits_longer_each_time_up_to_2_minutes(worker):
    server = FakeServer(claim_errors=6)
    assert worker(server, rounds=7) == [10, 20, 40, 80, 120, 120, 10]   # back to 10 s once the server answers


def test_after_the_server_comes_back_the_next_error_starts_from_10_seconds_again(worker):
    class Flaky(FakeServer):
        outcomes = ["down", "down", "ok", "down"]

        def claim(self):
            self.calls.append(("claim",))
            if self.outcomes.pop(0) == "down":
                raise script.APIError("Can't reach the server")
            return None
    assert worker(Flaky(), rounds=4) == [10, 20, 10, 10]


def test_a_text_upload_is_read_and_the_result_sent(worker):
    seen = []
    server = FakeServer(jobs=[{"id": 7, "text": POST, "files": []}])
    worker(server, rounds=1, ai=lambda source: seen.append(source) or FakeResult())
    assert seen[0].kind == "text" and seen[0].text == POST
    [(_, job_id, payload)] = server.called("result")
    assert job_id == 7 and payload == {"raw": FakeResult.raw, "model": "qwen2.5vl:7b", "prompt_version": "extract-v3",
                                       "source_kind": "text", "tokens_in": 100, "tokens_out": 50, "seconds": 12.0}


def test_files_are_downloaded_from_their_links(worker, monkeypatch):
    monkeypatch.setattr(script, "from_files", lambda files: files)
    seen = []
    job = {"id": 8, "text": None, "files": [{"name": "a.png", "url": "https://s3/a"}, {"name": "b.png", "url": "https://s3/b"}]}
    worker(FakeServer(jobs=[job]), rounds=1, ai=lambda source: seen.append(source) or FakeResult())
    assert seen == [[("a.png", b"\x89PNG fake"), ("b.png", b"\x89PNG fake")]]


def test_a_read_that_fails_is_reported_with_the_reason(worker):
    server = FakeServer(jobs=[{"id": 9, "text": POST, "files": []}])

    def broken_ai(source):
        raise ValueError("damaged.png is not an image we can read")
    worker(server, rounds=1, ai=broken_ai)
    assert server.called("fail") == [("fail", 9, "Couldn't read it: damaged.png is not an image we can read")]
    assert server.called("result") == []


def test_the_lease_is_renewed_while_the_ai_reads_and_stops_after(worker, monkeypatch):
    monkeypatch.setattr(script, "RENEW_SECONDS", 0.02)
    server = FakeServer(jobs=[{"id": 5, "text": POST, "files": []}])

    def slow_ai(source):
        import time
        time.sleep(0.15)
        return FakeResult()
    worker(server, rounds=1, ai=slow_ai)
    renews = len(server.called("renew"))
    assert renews >= 3 and all(c == ("renew", 5) for c in server.called("renew"))
    import time
    time.sleep(0.1)
    assert len(server.called("renew")) == renews                      # the thread stopped with the job
    assert server.calls.index(("renew", 5)) < server.calls.index(server.called("result")[0])


def test_ctrl_c_stops_it_cleanly(worker, capsys):
    class Interrupting(FakeServer):
        def claim(self):
            raise KeyboardInterrupt
    worker(Interrupting(), rounds=5)
    assert "Stopped." in capsys.readouterr().out


DRAFT = {"id": 4, "title": "Python Developer", "company": "Zoho Pvt Ltd", "jd": "FastAPI, PostgreSQL",
         "pieces": [{"chunk_id": 9, "heading": "Skills", "text": "Python, FastAPI, PostgreSQL"}]}


def test_with_no_upload_it_writes_a_draft_before_making_vectors(worker, monkeypatch):
    written = {"subject": "Python Developer", "sentences": [], "sources": [], "weak": [], "model": "m", "seconds": 1.0}
    monkeypatch.setattr(script, "write", lambda title, company, jd, pieces: written)
    server = FakeServer(drafts=[DRAFT], todo=[{"job_id": 7, "text": "QA Engineer"}])
    monkeypatch.setattr(script, "embed", lambda texts: [[0.5] * 768 for _ in texts])
    worker(server, rounds=2)
    names = [call[0] for call in server.calls]
    assert names.index("draft_result") < names.index("embeddings_todo")      # drafts come before vectors
    assert server.called("draft_result") == [("draft_result", 4, written)]


def test_a_draft_the_model_couldnt_write_goes_back_with_the_reason(worker, monkeypatch, capsys):
    def broken(*args):
        raise ValueError("The model's reply wasn't JSON")
    monkeypatch.setattr(script, "write", broken)
    server = FakeServer(drafts=[DRAFT])
    worker(server, rounds=1)
    assert server.called("draft_fail") == [("draft_fail", 4, "Couldn't write it: The model's reply wasn't JSON")]
    assert "couldn't write draft #4" in capsys.readouterr().out
