"""
Reads AI uploads on the server with Gemini (Step 21 t8), so the laptop can be off.

Right after an upload, a background task takes every waiting upload from the
same queue the laptop worker uses (worker_service: claim, save_result, fail),
reads it with the provider in VISION_PROVIDER, and saves the answer. The upload
is then "done" in about 5 seconds instead of minutes.

VISION_PROVIDER "ollama" (the default, and on the laptop): this does nothing and
the laptop worker reads uploads, as before. The server's .env sets "gemini".
The AI switch off: nothing is read; turning it on again reads what waited.
The app starting (after a deploy or a restart) also reads what waited, so an upload
queued while the server was down doesn't wait for the next upload.
"""
import asyncio
from types import SimpleNamespace

import httpx
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import ValidationError

from app.ai.extractor import Result, extract
from app.ai.inputs import from_files, from_text
from app.ai.providers import GeminiProvider
from app.core.config import VISION_PROVIDER
from app.core.s3_storage import s3_storage
from app.database.database import AsyncSessionLocal
from app.models.models import ExtractionJob
from app.schemas.worker import WorkerResult
from app.services import worker_service
from app.services.settings_service import ai_enabled
from common.Logger import Logger

logger = Logger.get_logger()

SERVER = SimpleNamespace(name="server")     # stands in for a worker token: the queue only needs a name


SOMETHING_WRONG = "Something went wrong on our side while reading it. Upload it again in a few minutes."


def reads_on_server() -> bool:
    return VISION_PROVIDER.strip().lower() != "ollama"


def reason(error: Exception) -> str:
    """What the uploader reads when it failed. Busy or briefly down (429/5xx): no Google URL."""
    if isinstance(error, httpx.HTTPStatusError) and error.response.status_code in GeminiProvider.RETRY:
        return "The AI is busy right now. Upload it again in a few minutes."
    if isinstance(error, httpx.TimeoutException):
        return "The AI took too long to answer. Upload it again in a few minutes."
    return f"Couldn't read it: {error}"[:500]


def read(text: str | None, names: list[str], keys: list[str]) -> Result:
    """The same as the laptop worker's read(), but the files come straight from S3."""
    if text:
        source = from_text(text)
    else:
        source = from_files([(name, s3_storage.download_file(key)) for name, key in zip(names, keys)])
    return extract(source)


async def read_waiting_uploads() -> None:
    """Background task after an upload: reads every waiting upload, oldest first, then stops."""
    if not reads_on_server():
        return
    async with AsyncSessionLocal() as db:
        if not await ai_enabled(db):
            return
        while (claimed := await worker_service.claim(db, SERVER)) is not None:
            job = await db.get(ExtractionJob, claimed["id"])
            try:
                # extract() waits on Gemini for seconds; in a thread, the server keeps answering others
                result = await asyncio.to_thread(read, job.text, job.file_names, job.file_keys)
                # The same checks as the laptop worker's result (lengths, allowed source kinds)
                payload = WorkerResult(raw=result.raw, model=result.model, prompt_version=result.prompt_version,
                                       source_kind=result.source_kind, tokens_in=result.tokens_in,
                                       tokens_out=result.tokens_out, seconds=result.seconds,
                                       source_text=result.text if result.source_kind == "pdf-text" else None)
            except (ValueError, ValidationError, httpx.HTTPError, BotoCoreError, ClientError) as error:
                await worker_service.fail(db, job.id, SERVER, reason(error))              # back in the queue, or failed after 3 tries
                continue
            except Exception:                                                   # anything else: never leave it stuck
                logger.exception(f"Reading upload #{claimed['id']} on the server failed")
                await db.rollback()                                             # the session may be broken; job is expired now
                await worker_service.fail(db, claimed["id"], SERVER, SOMETHING_WRONG)
                continue
            await worker_service.save_result(db, job.id, SERVER, payload)
