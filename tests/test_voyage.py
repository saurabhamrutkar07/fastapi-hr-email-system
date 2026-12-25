"""
embed() with Voyage (Step 20 t8, C4) against a fake Voyage: no network, no real key, no real waiting.
"""
import httpx
import pytest

from app.ai import embeddings
from app.ai.embeddings import DIMENSIONS, MODEL_TAG, embed


def vector(n: float) -> list[float]:
    return [n] + [0.0] * (DIMENSIONS - 1)


@pytest.fixture
def voyage(monkeypatch):
    """A fake Voyage. Set .statuses to answer with errors first; .calls and .waits record what happened."""
    class Fake:
        statuses: list[int] = []
        calls: list[dict] = []
        waits: list[float] = []

    fake = Fake()
    fake.statuses, fake.calls, fake.waits = [], [], []

    def fake_post(url, headers, json, timeout):
        fake.calls.append({"url": url, "headers": headers, "body": json})
        status = fake.statuses.pop(0) if fake.statuses else 200
        # answer in reverse order, like an API that doesn't promise order; "index" says where each belongs
        data = [{"object": "embedding", "embedding": vector(i), "index": i} for i in range(len(json["input"]))][::-1]
        answer = {"data": data, "usage": {"total_tokens": 7}} if status == 200 else {"detail": "busy"}
        return httpx.Response(status, json=answer, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr(embeddings.time, "sleep", fake.waits.append)
    monkeypatch.setattr(embeddings, "VOYAGE_API_KEY", "test-key")
    return fake


def test_sends_the_right_request(voyage):
    embed(["Python developer"])
    call = voyage.calls[0]
    assert call["url"] == "https://api.voyageai.com/v1/embeddings"
    assert call["headers"] == {"Authorization": "Bearer test-key"}
    assert call["body"] == {"input": ["Python developer"], "model": "voyage-4", "input_type": "document"}
    assert MODEL_TAG == "voyage-4/document"


def test_vectors_come_back_in_input_order(voyage):
    vectors = embed(["a", "b", "c"])
    assert [v[0] for v in vectors] == [0, 1, 2]


def test_texts_are_scrubbed_before_they_leave(voyage):
    embed(["Asha Rao, asha@gmail.com, +91 98765 43210, github.com/asha. Python, FastAPI"], names=["Asha Rao"])
    assert voyage.calls[0]["body"]["input"] == [", , , Python, FastAPI"]     # the link takes its full stop with it


def test_many_texts_go_in_batches(voyage, monkeypatch):
    monkeypatch.setattr(embeddings, "BATCH", 2)
    vectors = embed(["a", "b", "c", "d", "e"])
    assert [len(c["body"]["input"]) for c in voyage.calls] == [2, 2, 1]
    assert [v[0] for v in vectors] == [0, 1, 0, 1, 0]          # each batch back in its own order


def test_a_busy_answer_waits_and_tries_again(voyage):
    voyage.statuses = [429, 503]
    assert len(embed(["a"])) == 1
    assert voyage.waits == [5, 20]
    assert len(voyage.calls) == 3


def test_still_busy_after_every_wait_stops_with_429(voyage):
    voyage.statuses = [429, 429, 429, 429]
    with pytest.raises(httpx.HTTPStatusError, match="429"):
        embed(["a"])
    assert voyage.waits == [5, 20, 40]
    assert len(voyage.calls) == 4


def test_a_bad_key_stops_at_once_without_waiting(voyage):
    voyage.statuses = [401]
    with pytest.raises(httpx.HTTPStatusError, match="401"):
        embed(["a"])
    assert voyage.waits == [] and len(voyage.calls) == 1


def test_no_texts_means_no_request(voyage):
    assert embed([]) == []
    assert voyage.calls == []


def test_no_key_is_a_clear_error(voyage, monkeypatch):
    monkeypatch.setattr(embeddings, "VOYAGE_API_KEY", "")
    with pytest.raises(ValueError, match="VOYAGE_API_KEY"):
        embed(["a"])
