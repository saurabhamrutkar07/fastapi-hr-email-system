"""Try embeddings: turn texts into vectors and compare them with cosine similarity."""
import math
import time

import httpx

from app.core.config import OLLAMA_URL

MODEL = "nomic-embed-text"
PREFIX = "search_query: "


def embed(texts: list[str]) -> list[list[float]]:
    """Send texts to Ollama, return one vector per text."""
    body = {"model": MODEL, "input": texts}
    response = httpx.post(
        f"{OLLAMA_URL}/api/embed",
        json=body,
        timeout=60)

    response.raise_for_status()
    return response.json()["embeddings"]


def cosine(a: list[float], b: list[float]) -> float:
    """Cosine similarity, written by hand (no numpy)."""
    dot = sum(x * y for x,y in zip(a,b))
    len_a =  math.sqrt(sum(x * x for x in a))
    len_b =  math.sqrt(sum(x * x for x in b))
    return dot / (len_a * len_b)


if __name__ == "__main__":
    texts = ["Python backend developer", "FastAPI engineer", "Graphic designer"]

    print(cosine([3, 0], [0, 5]))   # should print 0.0
    print(cosine([1, 2, 0], [2, 4, 0]))   # should print 1.0 (same direction)
    start = time.perf_counter()
    vectors = embed([PREFIX + t for t in texts])
    took = time.perf_counter() - start
    print(f"{len(vectors)} vectors of {len(vectors[0])} numbers in {took:.2f} s")

    for i, j in [(0, 1), (0, 2), (1, 2)]:
        score = cosine(vectors[i], vectors[j])
        left = texts[i]
        right = texts[j]
        print(f"{score:.3f}  {left}  <->  {right}")
