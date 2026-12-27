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


@pytest.fixture(autouse=True)
def slept(monkeypatch):
    """No real waiting between retries: record the waits instead."""
    waits = []
    monkeypatch.setattr(providers.time, "sleep", waits.append)
    return waits


def fake_gemini_replies(monkeypatch, statuses):
    """httpx.post answers with these statuses in order (the last one repeats); returns the call count."""
    calls = []

    def fake_post(url, headers, json, timeout):
        status = statuses[min(len(calls), len(statuses) - 1)]
        calls.append(status)
        answer = GOOD if status == 200 else {"error": {"code": status}}
        return httpx.Response(status, json=answer, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", fake_post)
    return calls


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


def test_busy_gemini_is_tried_again_until_it_answers(monkeypatch, slept):
    calls = fake_gemini_replies(monkeypatch, [503, 503, 200])
    reply = GeminiProvider(api_key="k").read("p", "r", [], {})
    assert reply.raw == '{"ok": true}'
    assert calls == [503, 503, 200]
    assert slept == [5, 15]                     # waited before the 2nd and 3rd tries only


def test_still_busy_after_every_try_stops_with_503(monkeypatch, slept):
    calls = fake_gemini_replies(monkeypatch, [503])
    with pytest.raises(httpx.HTTPStatusError, match="503"):
        GeminiProvider(api_key="k").read("p", "r", [], {})
    assert len(calls) == 4                      # 1 try + 3 retries
    assert slept == [5, 15, 30]                 # no wait after the last try


@pytest.mark.parametrize("status", [400, 401, 403])
def test_our_own_mistakes_are_not_tried_again(monkeypatch, slept, status):
    calls = fake_gemini_replies(monkeypatch, [status])
    with pytest.raises(httpx.HTTPStatusError, match=str(status)):
        GeminiProvider(api_key="k").read("p", "r", [], {})
    assert len(calls) == 1
    assert slept == []


def test_missing_token_counts_become_zero(monkeypatch):
    fake_gemini(monkeypatch, answer={"candidates": GOOD["candidates"]})
    reply = GeminiProvider(api_key="k").read("p", "r", [], {})
    assert reply.tokens_in == 0 and reply.tokens_out == 0


def test_images_go_first_as_inline_png_parts_then_the_text(monkeypatch):
    sent = fake_gemini(monkeypatch)
    GeminiProvider(api_key="k").read("p", "the request", ["aW1nMQ==", "aW1nMg=="], {})
    assert sent["body"]["contents"] == [{"role": "user", "parts": [
        {"inline_data": {"mime_type": "image/png", "data": "aW1nMQ=="}},
        {"inline_data": {"mime_type": "image/png", "data": "aW1nMg=="}},
        {"text": "the request"},
    ]}]


def test_no_images_sends_only_the_text(monkeypatch):
    sent = fake_gemini(monkeypatch)
    GeminiProvider(api_key="k").read("p", "the request", [], {})
    assert sent["body"]["contents"] == [{"role": "user", "parts": [{"text": "the request"}]}]


def test_no_key_is_a_clear_error(monkeypatch):
    monkeypatch.setattr(providers, "GEMINI_API_KEY", "")
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        GeminiProvider()


def test_get_provider_knows_gemini(monkeypatch):
    monkeypatch.setattr(providers, "GEMINI_API_KEY", "from-env")
    provider = get_provider(" Gemini ")
    assert isinstance(provider, GeminiProvider) and provider.api_key == "from-env"
