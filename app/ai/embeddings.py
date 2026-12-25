"""
Turns text into embeddings (1024 numbers) with Voyage AI (Step 20 t8, C4).

Runs on the server, so vectors get made with the laptop off. Was Ollama's
nomic-embed-text (768) on the laptop until t8. Every vector is made with the
same model and input type (MODEL_TAG is saved next to it), because vectors
from different models can't be compared.

Voyage free tier: it may keep what we send, so every text is scrubbed first
(app/ai/scrub.py). Without a card the limit is a few requests a minute, so
texts go in batches and a 429 waits and tries again.

C4 probe (fake data): 1024 numbers, length 1.0 (so a dot product is the cosine),
a close pair 0.838 vs a far one 0.604 (nomic's spread was 0.08).
"""
import time

import httpx

from app.ai.scrub import scrub
from app.core.config import VOYAGE_API_KEY

URL = "https://api.voyageai.com/v1/embeddings"
MODEL = "voyage-4"
INPUT_TYPE = "document"             # JDs, resume pieces and draft sentences are all stored text, so one type for all
DIMENSIONS = 1024                   # Voyage's default; must match Vector(1024) in models.py
MODEL_TAG = f"{MODEL}/{INPUT_TYPE}"  # saved next to each vector; built from MODEL + INPUT_TYPE so they can't disagree
BATCH = 128                         # texts per request (Voyage allows 1,000; smaller keeps each request light)
WAITS = (5, 20, 40)                 # seconds to wait after a 429/5xx; 65 s in all covers a per-minute limit
RETRY = {429, 500, 502, 503, 504}   # busy or briefly down: worth another try. 400/401 are our fault: stop.


def job_text(title: str, description: str | None) -> str:
    """The text we embed for a job: title, a blank line, then the JD (title alone if there's no JD)."""
    if description and description.strip():
        return f"{title.strip()}\n\n{description.strip()}"
    return title.strip()


def _post(texts: list[str]) -> httpx.Response:
    """One request to Voyage, waiting and trying again while it says busy (429) or is briefly down."""
    if not VOYAGE_API_KEY:
        raise ValueError("VOYAGE_API_KEY is not set")
    body = {"input": texts, "model": MODEL, "input_type": INPUT_TYPE}
    headers = {"Authorization": f"Bearer {VOYAGE_API_KEY}"}
    for wait in (*WAITS, None):                     # 3 waits, then a last try with nothing after it
        response = httpx.post(URL, headers=headers, json=body, timeout=60)
        if response.status_code not in RETRY or wait is None:
            break
        time.sleep(wait)
    response.raise_for_status()                     # still 429 after ~65 s, or a 400/401: stop with the status
    return response


def embed(texts: list[str], names: list[str] = ()) -> list[list[float]]:
    """
    One 1024-number vector per text, in the same order. Each text is scrubbed
    first (contact details and the given names out). ValueError if a count or
    size is wrong.
    """
    vectors: list[list[float]] = []
    for start in range(0, len(texts), BATCH):
        batch = [scrub(t, names) for t in texts[start:start + BATCH]]
        data = _post(batch).json()["data"]
        data.sort(key=lambda item: item["index"])
        vectors += [item["embedding"] for item in data]

    if len(vectors) != len(texts):
        raise ValueError(f"Sent {len(texts)} texts, got {len(vectors)} vectors")
    for v in vectors:
        if len(v) != DIMENSIONS:
            raise ValueError(f"Expected {DIMENSIONS} dimensions, got {len(v)}")
    return vectors
