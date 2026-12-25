"""
GeminiProvider (Step 20 t8, C3) against a fake Gemini: no network, no real key.
"""
import httpx
import pytest

from app.ai import providers
from app.ai.providers import GeminiProvider, Reply, get_provider

GOOD = {
    "candidates": [{"content": {"parts": [{"text": '{"ok": '}, {"text": "true}"}]}, "finishReason": "STOP"}],
    "usageMetadata": {"promptTokenCount": 314, "candidatesTokenCount": 285, "totalTokenCount": 599},
}


def fake_gemini(monkeypatch, status=200, answer=None):
    """Swap httpx.post for a fake Gemini; returns what was sent."""
    sent = {}

    def fake_post(url, headers, json, timeout):
        sent.update(url=url, headers=headers, body=json, timeout=timeout)
        return httpx.Response(status, json=answer if answer is not None else GOOD, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", fake_post)
    return sent


def test_gemini_gets_exactly_the_right_request(monkeypatch):
    sent = fake_gemini(monkeypatch)
    reply = GeminiProvider(api_key="test-key").read("the rules", "the request", [], {"type": "object"})

    assert sent["url"] == ("https://generativelanguage.googleapis.com/v1beta/models/"
                           "gemini-3.5-flash-lite:generateContent")
    assert sent["headers"] == {"x-goog-api-key": "test-key"}
    assert sent["body"] == {
        "systemInstruction": {"parts": [{"text": "the rules"}]},
        "contents": [{"role": "user", "parts": [{"text": "the request"}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseJsonSchema": {"type": "object"},
            "maxOutputTokens": 2048,
            "temperature": 0,
            "thinkingConfig": {"thinkingLevel": "MINIMAL"},
        },
    }
    assert reply == Reply(raw='{"ok": true}', model="gemini-3.5-flash-lite", tokens_in=314, tokens_out=285)


def test_the_key_never_goes_in_the_url(monkeypatch):
    sent = fake_gemini(monkeypatch)
    GeminiProvider(api_key="secret-123").read("p", "r", [], {})
    assert "secret-123" not in sent["url"]


def test_a_reply_cut_off_by_the_token_cap_is_an_error(monkeypatch):
    cut = {"candidates": [{"content": {"parts": [{"text": '{"subj'}]}, "finishReason": "MAX_TOKENS"}]}
    fake_gemini(monkeypatch, answer=cut)
    with pytest.raises(ValueError, match="MAX_TOKENS"):
        GeminiProvider(api_key="k").read("p", "r", [], {})


def test_free_limit_used_up_stops_with_429(monkeypatch):
    fake_gemini(monkeypatch, status=429, answer={"error": {"code": 429, "status": "RESOURCE_EXHAUSTED"}})
    with pytest.raises(httpx.HTTPStatusError, match="429"):
        GeminiProvider(api_key="k").read("p", "r", [], {})


def test_missing_token_counts_become_zero(monkeypatch):
    fake_gemini(monkeypatch, answer={"candidates": GOOD["candidates"]})
    reply = GeminiProvider(api_key="k").read("p", "r", [], {})
    assert reply.tokens_in == 0 and reply.tokens_out == 0


def test_images_are_refused_for_now(monkeypatch):
    fake_gemini(monkeypatch)
    with pytest.raises(ValueError, match="text only"):
        GeminiProvider(api_key="k").read("p", "r", ["aW1n"], {})


def test_no_key_is_a_clear_error(monkeypatch):
    monkeypatch.setattr(providers, "GEMINI_API_KEY", "")
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        GeminiProvider()


def test_get_provider_knows_gemini(monkeypatch):
    monkeypatch.setattr(providers, "GEMINI_API_KEY", "from-env")
    provider = get_provider(" Gemini ")
    assert isinstance(provider, GeminiProvider) and provider.api_key == "from-env"
