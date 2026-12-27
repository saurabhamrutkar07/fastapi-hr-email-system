"""
Uploads read on the server (Step 21 t8): app/services/server_reader.py.

A fake provider stands in for Gemini (no network, no key); uploads go through the
real route, the real queue and the fake S3, so the whole path is tested.
"""
import io
import json

import asyncio

import httpx
from botocore.exceptions import ClientError
import pytest
from PIL import Image
from sqlalchemy import select

from app.ai import extractor as extractor_module
from app.ai.inputs import Source
from app.ai.providers import Reply
from app.database.database import AsyncSessionLocal
from app.models.models import AppSetting, ExtractionJob
from app.core.s3_storage import s3_storage
from app.services import server_reader
from app.services.worker_service import CHECK_PICTURE_EMAILS
from app.main import app
from tests.helpers import headers_for

HR_ONLY = {"company": "Orbit Analytics", "job": None, "contacts": [
    {"name": "Rahul Mehta", "job_title": "HR", "email": "careers.rahul@example.org", "phone": "9876511111"}]}
POSTED = "Share your resume with Rahul Mehta (careers.rahul@example.org, +91 98765 11111)"


class FakeGemini:
    """Answers like Gemini, or raises the error it's given; remembers what it was sent."""

    def __init__(self, answer=HR_ONLY, error=None):
        self.answer, self.error, self.calls = answer, error, []

    def read(self, prompt, request, images, schema):
        self.calls.append({"request": request, "images": images})
        if self.error:
            raise self.error
        return Reply(raw=json.dumps(self.answer), model="fake-gemini", tokens_in=1180, tokens_out=90)


@pytest.fixture
def gemini(monkeypatch):
    """The server reads uploads, with a fake Gemini."""
    fake = FakeGemini()
    monkeypatch.setattr(server_reader, "reads_on_server", lambda: True)
    monkeypatch.setattr(extractor_module, "get_provider", lambda: fake)
    return fake


def png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (40, 20), "white").save(buffer, format="PNG")
    return buffer.getvalue()


async def upload(client, who, text=None, files=None):
    return await client.post("/extractions", headers=headers_for(who), data={"text": text} if text else None,
                             files=[("files", f) for f in files] if files else None)


async def rows():
    async with AsyncSessionLocal() as session:
        return (await session.execute(select(ExtractionJob).order_by(ExtractionJob.id))).scalars().all()


async def ai_switch(enabled):
    async with AsyncSessionLocal() as session:
        session.add(AppSetting(key="ai_enabled", value=enabled))
        await session.commit()


# ---------------------------------------------------------------- reading
async def test_pasted_text_is_read_and_ready_to_check_right_after_the_upload(client, user, gemini):
    r = await upload(client, user, text=POSTED)
    assert r.status_code == 201
    [row] = await rows()
    assert row.status == "done" and row.locked_by == "server" and row.attempts == 1
    assert row.result["contacts"][0]["email"] == "careers.rahul@example.org" and row.result["job"] is None
    assert row.warnings == []                       # everything it found is in the text
    assert (row.model, row.source_kind, row.tokens_in) == ("fake-gemini", "text", 1180)
    assert POSTED in gemini.calls[0]["request"] and gemini.calls[0]["images"] == []


async def test_a_screenshot_comes_from_s3_and_goes_to_gemini_as_an_image(client, user, gemini):
    r = await upload(client, user, files=[("post.png", png())])
    assert r.status_code == 201
    [row] = await rows()
    assert row.status == "done" and row.source_kind == "images"
    assert row.warnings == [CHECK_PICTURE_EMAILS]                 # nothing to check the email against
    [call] = gemini.calls
    assert len(call["images"]) == 1 and call["request"].startswith("Here are 1 screenshot(s)")


async def test_a_name_or_email_not_in_the_text_is_flagged_for_the_user(client, user, gemini):
    gemini.answer = {**HR_ONLY, "contacts": [{**HR_ONLY["contacts"][0], "email": "careers.rahul@exampl.org"}]}
    await upload(client, user, text=POSTED)
    [row] = await rows()
    assert row.status == "done"
    assert row.warnings == ["email 'careers.rahul@exampl.org' is not in the text, check it"]


async def test_every_waiting_upload_is_read_oldest_first(client, user, gemini, monkeypatch):
    monkeypatch.setattr(server_reader, "reads_on_server", lambda: False)        # two wait, as if the AI was busy
    await upload(client, user, text=POSTED)
    await upload(client, user, text=POSTED + " today")
    monkeypatch.setattr(server_reader, "reads_on_server", lambda: True)
    await upload(client, user, text=POSTED + " tomorrow")
    assert [row.status for row in await rows()] == ["done", "done", "done"]
    assert "today" not in gemini.calls[0]["request"] and "tomorrow" in gemini.calls[2]["request"]


# ---------------------------------------------------------------- when it goes wrong
async def test_a_busy_gemini_is_tried_3_times_then_fails_without_googles_url(client, user, gemini):
    request = httpx.Request("POST", "https://generativelanguage.googleapis.com/secret-path")
    gemini.error = httpx.HTTPStatusError("429", request=request, response=httpx.Response(429, request=request))
    await upload(client, user, text=POSTED)
    [row] = await rows()
    assert row.status == "failed" and row.attempts == 3 and len(gemini.calls) == 3
    assert row.error == "The AI is busy right now. Upload it again in a few minutes."


async def test_an_answer_in_the_wrong_shape_fails_with_a_reason(client, user, gemini):
    gemini.answer = {"company": "Orbit"}                          # no contacts, no job
    await upload(client, user, text=POSTED)
    [row] = await rows()
    assert row.status == "failed" and row.error


def test_the_reasons_a_user_reads():
    request = httpx.Request("POST", "https://example.org")
    assert server_reader.reason(httpx.ReadTimeout("slow", request=request)).startswith("The AI took too long")
    bad = httpx.HTTPStatusError("400", request=request, response=httpx.Response(400, request=request))
    assert server_reader.reason(bad).startswith("Couldn't read it:")
    assert len(server_reader.reason(ValueError("x" * 900))) == 500


# ---------------------------------------------------------------- when the server doesn't read
async def test_with_the_laptop_model_the_upload_waits_for_the_worker(client, user, gemini, monkeypatch):
    monkeypatch.setattr(server_reader, "reads_on_server", lambda: False)
    await upload(client, user, text=POSTED)
    [row] = await rows()
    assert row.status == "queued" and gemini.calls == []


async def test_the_ai_switch_off_stops_uploads_with_a_plain_message(client, user, gemini):
    await ai_switch(False)
    r = await upload(client, user, text=POSTED)
    assert r.status_code == 503
    assert r.json()["detail"] == "AI Upload is turned off for now. Please add the HR or the job yourself."
    assert await rows() == [] and gemini.calls == []


async def test_reads_on_server_follows_vision_provider(monkeypatch):
    monkeypatch.undo()                                          # the real function, not conftest's "off"
    for name, expected in [("ollama", False), (" Ollama ", False), ("gemini", True)]:
        monkeypatch.setattr(server_reader, "VISION_PROVIDER", name)
        assert server_reader.reads_on_server() is expected


async def test_the_ai_is_online_when_the_server_reads(client, user, gemini):
    body = (await client.get("/extractions/ai-status", headers=headers_for(user))).json()
    assert body == {"online": True, "last_seen": None, "on_server": True}      # no laptop needed


async def test_a_picture_with_no_email_needs_no_email_check(client, user, gemini):
    gemini.answer = {**HR_ONLY, "contacts": [{**HR_ONLY["contacts"][0], "email": None}]}
    await upload(client, user, files=[("card.png", png())])
    [row] = await rows()
    assert row.status == "done" and row.warnings == []



# ---------------------------------------------------------------- PDFs (fix round)
PDF = b"%PDF-1.4\n" + b"x" * 100


async def test_a_text_pdfs_emails_are_checked_against_its_text(client, user, gemini, monkeypatch):
    monkeypatch.setattr(server_reader, "from_files", lambda files: Source("pdf-text", text=POSTED))
    gemini.answer = {**HR_ONLY, "contacts": [{**HR_ONLY["contacts"][0], "email": "careers.rahul@exampl.org"}]}
    await upload(client, user, files=[("jd.pdf", PDF)])
    [row] = await rows()
    assert row.status == "done" and row.source_kind == "pdf-text"
    assert row.warnings == ["email 'careers.rahul@exampl.org' is not in the text, check it"]
    assert POSTED in gemini.calls[0]["request"]


async def test_a_scanned_pdf_gets_the_picture_email_note(client, user, gemini, monkeypatch):
    monkeypatch.setattr(server_reader, "from_files", lambda files: Source("pdf-scan", images=["aW1n"]))
    await upload(client, user, files=[("scan.pdf", PDF)])
    [row] = await rows()
    assert row.status == "done" and row.warnings == [CHECK_PICTURE_EMAILS]
    assert gemini.calls[0]["images"] == ["aW1n"]


async def test_a_damaged_pdf_fails_with_the_reason_and_gemini_is_not_asked(client, user, gemini):
    await upload(client, user, files=[("bad.pdf", PDF)])          # right first bytes, not a real PDF
    [row] = await rows()
    assert row.status == "failed" and "is not a PDF we can open" in row.error and gemini.calls == []


# ---------------------------------------------------------------- other failures (fix round)
async def test_s3_failing_is_tried_3_times_then_fails(client, user, gemini, monkeypatch):
    def s3_down(key):
        raise ClientError({"Error": {"Code": "503", "Message": "Slow Down"}}, "GetObject")

    monkeypatch.setattr(s3_storage, "download_file", s3_down)
    await upload(client, user, files=[("post.png", png())])
    [row] = await rows()
    assert row.status == "failed" and row.attempts == 3 and row.error.startswith("Couldn't read it:")
    assert gemini.calls == []


async def test_an_unexpected_error_never_leaves_the_upload_stuck(client, user, gemini):
    gemini.error = RuntimeError("a bug we didn't think of")
    await upload(client, user, text=POSTED)
    [row] = await rows()
    assert row.status == "failed" and row.attempts == 3 and row.locked_at is None
    assert row.error == server_reader.SOMETHING_WRONG and "bug" not in row.error   # no internals shown


# ---------------------------------------------------------------- uploads that waited (fix round)
async def waiting_upload(client, user, monkeypatch):
    monkeypatch.setattr(server_reader, "reads_on_server", lambda: False)
    await upload(client, user, text=POSTED)
    monkeypatch.setattr(server_reader, "reads_on_server", lambda: True)
    assert [row.status for row in await rows()] == ["queued"]


async def test_turning_the_ai_on_reads_what_waited(client, user, admin, gemini, monkeypatch):
    await waiting_upload(client, user, monkeypatch)
    await ai_switch(False)
    r = await client.put("/ai/status", headers=headers_for(admin), json={"enabled": True})
    assert r.status_code == 200
    assert [row.status for row in await rows()] == ["done"]


async def test_turning_the_ai_off_reads_nothing(client, user, admin, gemini, monkeypatch):
    await waiting_upload(client, user, monkeypatch)
    await client.put("/ai/status", headers=headers_for(admin), json={"enabled": False})
    assert [row.status for row in await rows()] == ["queued"] and gemini.calls == []


async def test_the_app_starting_reads_what_waited(client, user, gemini, monkeypatch):
    await waiting_upload(client, user, monkeypatch)
    async with app.router.lifespan_context(app):
        for _ in range(50):                                       # the read runs as its own task
            if (await rows())[0].status == "done":
                break
            await asyncio.sleep(0.1)
    assert [row.status for row in await rows()] == ["done"]
