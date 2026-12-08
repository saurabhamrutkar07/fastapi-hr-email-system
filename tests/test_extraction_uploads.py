"""
Uploading for the AI (Step 17, task 2): POST/GET /extractions.

Files go to the fake S3 from conftest.py. Each test checks one rule:
what may be uploaded, the same upload twice, and who may see an upload
(only its uploader and admins: it will hold the AI's raw result).
"""
import pytest
from sqlalchemy import select

from app.database.database import AsyncSessionLocal
from app.models.models import ExtractionJob
from tests.helpers import create_user, headers_for

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 100
JPG = b"\xff\xd8\xff\xe0" + b"x" * 100
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"x" * 100
PDF = b"%PDF-1.4\n" + b"x" * 100
POST = "We're hiring a Python developer at Zoho, Pune. Mail priya@zoho.com"


async def upload(client, who, files=None, text=None):
    """files: list of (name, bytes). Sent the way a browser sends a form."""
    return await client.post("/extractions", headers=headers_for(who), data={"text": text} if text is not None else None,
                             files=[("files", (name, data)) for name, data in files] if files else None)


async def rows():
    async with AsyncSessionLocal() as session:
        return (await session.execute(select(ExtractionJob).order_by(ExtractionJob.id))).scalars().all()


async def set_status(upload_id, status):
    async with AsyncSessionLocal() as session:
        job = await session.get(ExtractionJob, upload_id)
        job.status = status
        await session.commit()


# ---------------------------------------------------------------- what may be uploaded
async def test_pasted_text_is_queued(client, user, fakes):
    r = await upload(client, user, text=f"  {POST}\n ")
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "queued" and body["text"] == POST and body["file_names"] == []
    assert body["uploaded_by"] == "Asha User" and body["uploaded_by_me"] is True
    [row] = await rows()
    assert row.file_keys is None and len(row.file_hash) == 64 and fakes.s3 == {}


async def test_screenshots_go_to_s3_in_order_under_a_random_folder(client, user, fakes):
    r = await upload(client, user, files=[("post top.png", PNG), ("post bottom.JPG", JPG)])
    assert r.status_code == 201 and r.json()["file_names"] == ["post top.png", "post bottom.JPG"]
    [row] = await rows()
    first, second = row.file_keys
    assert first.startswith(f"extractions/{user.id}/") and first.endswith("/1.png") and second.endswith("/2.jpg")
    assert len(first.split("/")[2]) == 32                       # a random folder, nobody can guess another's
    assert fakes.s3[first] == PNG and fakes.s3[second] == JPG
    assert row.text is None and row.status == "queued"


@pytest.mark.parametrize("name, data", [("card.webp", WEBP), ("jd.pdf", PDF), ("card.jpeg", JPG), ("CARD.PNG", PNG)])
async def test_each_kind_of_file_is_accepted(client, user, name, data):
    assert (await upload(client, user, files=[(name, data)])).status_code == 201


async def test_four_screenshots_are_the_most(client, user):
    assert (await upload(client, user, files=[(f"{n}.png", PNG + bytes([n])) for n in range(4)])).status_code == 201


@pytest.mark.parametrize("files, text, message", [
    (None, None, "Send screenshots or a PDF, or paste text: one of the two."),
    (None, "   ", "Send screenshots or a PDF, or paste text: one of the two."),
    ([("a.png", PNG)], POST, "Send screenshots or a PDF, or paste text: one of the two."),
    (None, "too short", "Paste 20 to 20,000 characters."),
    (None, "x" * 20_001, "Paste 20 to 20,000 characters."),
    ([("resume.docx", PNG)], None, "resume.docx is not a PDF or an image (png, jpg, webp)."),
    ([("noextension", PNG)], None, "noextension is not a PDF or an image (png, jpg, webp)."),
    ([("virus.png", b"MZ\x90\x00 an exe renamed")], None, "virus.png isn't a real PNG file."),
    ([("fake.pdf", PNG)], None, "fake.pdf isn't a real PDF file."),
    ([("fake.webp", b"RIFF\x00\x00\x00\x00WAVEfmt ")], None, "fake.webp isn't a real WEBP file."),
    ([("empty.png", b"")], None, "empty.png is empty."),
    ([("huge.png", PNG + b"x" * (5 * 1024 * 1024))], None, "huge.png is bigger than 5 MB."),
    ([("jd.pdf", PDF), ("card.png", PNG)], None, "Send one PDF on its own."),
    ([("a.pdf", PDF), ("b.pdf", PDF)], None, "Send one PDF on its own."),
    ([(f"{n}.png", PNG) for n in range(5)], None, "Send 1 to 4 screenshots of one post."),
])
async def test_a_wrong_upload_is_refused_and_nothing_is_saved(client, user, fakes, files, text, message):
    r = await upload(client, user, files=files, text=text)
    assert r.status_code == 400 and r.json()["detail"] == message
    assert await rows() == [] and fakes.s3 == {}


async def test_exactly_20_and_20000_characters_are_fine(client, user):
    assert (await upload(client, user, text="x" * 20)).status_code == 201
    assert (await upload(client, user, text="y" * 20_000)).status_code == 201


# ---------------------------------------------------------------- the same upload twice
async def test_the_same_text_twice_is_caught_with_the_first_upload_number(client, user):
    first = (await upload(client, user, text=POST)).json()
    r = await upload(client, user, text=f"\n{POST}  ")             # spaces around it don't make it new
    assert r.status_code == 409 and r.json()["detail"] == f"You already uploaded this (upload #{first['id']})."
    assert len(await rows()) == 1


async def test_the_same_files_twice_are_caught_but_another_order_is_new(client, user):
    assert (await upload(client, user, files=[("a.png", PNG), ("b.jpg", JPG)])).status_code == 201
    assert (await upload(client, user, files=[("renamed.png", PNG), ("other.jpg", JPG)])).status_code == 409
    assert (await upload(client, user, files=[("b.jpg", JPG), ("a.png", PNG)])).status_code == 201


@pytest.mark.parametrize("finished", ["failed", "discarded", "rejected"])
async def test_an_upload_that_ended_may_be_sent_again(client, user, finished):
    first = (await upload(client, user, text=POST)).json()
    await set_status(first["id"], finished)
    assert (await upload(client, user, text=POST)).status_code == 201


@pytest.mark.parametrize("still_open", ["processing", "done", "submitted", "approved"])
async def test_an_upload_still_in_progress_or_approved_is_a_repeat(client, user, still_open):
    first = (await upload(client, user, text=POST)).json()
    await set_status(first["id"], still_open)
    assert (await upload(client, user, text=POST)).status_code == 409


async def test_another_user_may_upload_the_same_post(client, user):
    other = await create_user("other@example.com", name="Other User")
    assert (await upload(client, user, text=POST)).status_code == 201
    assert (await upload(client, other, text=POST)).status_code == 201   # nobody learns someone else sent it


# ---------------------------------------------------------------- who sees an upload
async def test_a_user_sees_only_their_own_uploads_newest_first(client, user):
    other = await create_user("other@example.com", name="Other User")
    first = (await upload(client, user, text=POST)).json()
    await upload(client, other, text=POST + " (other)")
    second = (await upload(client, user, text=POST + " again")).json()
    listed = (await client.get("/extractions", headers=headers_for(user))).json()
    assert [u["id"] for u in listed] == [second["id"], first["id"]]


async def test_an_admin_sees_everyones_uploads_with_who_sent_them(client, user, admin):
    await upload(client, user, text=POST)
    await upload(client, admin, text=POST + " (admin)")
    listed = (await client.get("/extractions", headers=headers_for(admin))).json()
    assert [(u["uploaded_by"], u["uploaded_by_me"]) for u in listed] == [("Admin Person", True), ("Asha User", False)]


async def test_the_list_can_show_one_status(client, user):
    first = (await upload(client, user, text=POST)).json()
    await upload(client, user, text=POST + " two")
    await set_status(first["id"], "done")
    done = (await client.get("/extractions", headers=headers_for(user), params={"status": "done"})).json()
    assert [u["id"] for u in done] == [first["id"]]
    assert (await client.get("/extractions", headers=headers_for(user), params={"status": "pending"})).status_code == 422


async def test_one_upload_for_its_uploader_and_admins_only(client, user, admin):
    other = await create_user("other@example.com", name="Other User")
    mine = (await upload(client, user, text=POST)).json()
    url = f"/extractions/{mine['id']}"
    assert (await client.get(url, headers=headers_for(user))).json()["uploaded_by_me"] is True
    seen_by_admin = (await client.get(url, headers=headers_for(admin))).json()
    assert seen_by_admin["uploaded_by"] == "Asha User" and seen_by_admin["uploaded_by_me"] is False
    r = await client.get(url, headers=headers_for(other))
    assert r.status_code == 404 and r.json()["detail"] == "Upload not found."
    assert (await client.get("/extractions/9999", headers=headers_for(user))).status_code == 404


async def test_the_reply_never_shows_storage_keys_the_fingerprint_or_the_ai_output(client, user):
    body = (await upload(client, user, files=[("a.png", PNG)])).json()
    assert set(body) == {"id", "status", "file_names", "text", "uploaded_by", "uploaded_by_me",
                         "error", "reject_reason", "created_at", "finished_at"}


async def test_signed_out_people_get_nothing(client):
    for method, url in [("POST", "/extractions"), ("GET", "/extractions"), ("GET", "/extractions/1")]:
        assert (await client.request(method, url)).status_code == 403
