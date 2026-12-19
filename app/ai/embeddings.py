"""
Turns job descriptions into embeddings (768 numbers) with the local Ollama model.

Used by the laptop worker (scripts/worker.py); the server has no Ollama.
Every vector is made with the same model and prefix (MODEL_TAG is saved
next to it), because vectors from different models can't be compared.
"""

import httpx

from app.core.config import OLLAMA_URL

MODEL = "nomic-embed-text"          # Ollama model name; ~274 MB on the laptop
PREFIX = "search_document: "        # JDs are stored documents, so both sides use the document prefix
DIMENSIONS = 768                    # numbers per vector; must match Vector(768) in models.py
MODEL_TAG = f"{MODEL}/{PREFIX.rstrip(': ')}"   # saved in jobs.embedding_model; built from MODEL + PREFIX so they can't disagree

def job_text(title: str, description: str | None) -> str:
    """The text we embed for a job: title, a blank line, then the JD (title alone if there's no JD)."""
    if description and description.strip():
        return f"{title.strip()}\n\n{description.strip()}"
    return title.strip()


def embed(texts: list[str]) -> list[list[float]]:
    """Adds the document prefix, sends the texts to Ollama, returns one 768-number vector per text (ValueError if a count or size is wrong)."""
    if not texts:
        return []
    body = {"model": MODEL, "input": [PREFIX + t for t in texts]}
    response = httpx.post(
        f"{OLLAMA_URL}/api/embed",
        json=body,
        timeout=60)

    response.raise_for_status()
    vectors = response.json()["embeddings"]

    if len(vectors) != len(texts):
        raise ValueError(
            f"Sent {len(texts)} texts, got {len(vectors)} vectors"
        )


    for v in vectors:
        if len(v) != DIMENSIONS:
            raise ValueError(
                f"Expected {DIMENSIONS} dimensions, got {len(v)}"
            )
    return vectors 