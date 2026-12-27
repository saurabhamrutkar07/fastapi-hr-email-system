"""
The AI model behind one small interface (the adapter pattern).

The rest of the code calls provider.read(...) and gets a Reply back. It never
knows which model ran. VISION_PROVIDER in .env picks the provider; the
cloud one (GeminiProvider, Step 20 t8) was added as one new class in PROVIDERS.
"""
import time
from dataclasses import dataclass
from typing import Protocol

import httpx
from pydantic import BaseModel, ConfigDict

from app.core.config import GEMINI_API_KEY, GEMINI_MODEL, OLLAMA_MODEL, OLLAMA_URL, VISION_PROVIDER


@dataclass
class Reply:
    """What every provider gives back, whatever its own API looks like."""
    raw: str            # the model's JSON text, before any checks
    model: str
    tokens_in: int
    tokens_out: int


class VisionProvider(Protocol):
    """The one method every provider has."""

    def read(self, prompt: str, request: str, images: list[str], schema: dict) -> Reply: ...


class OllamaOptions(BaseModel):
    """Ollama ignores option names it doesn't know, so a typo here is an error instead."""
    model_config = ConfigDict(extra="forbid")

    temperature: float = 0      # always the most likely word: extraction, not creativity
    seed: int = 42              # same input, same answer


class OllamaProvider:
    def __init__(self, url: str = OLLAMA_URL, model: str = OLLAMA_MODEL, timeout: float = 600):
        self.url = url.rstrip("/") + "/api/generate"
        self.model = model
        self.timeout = timeout      # a laptop needs 3-4 minutes per screenshot

    def read(self, prompt: str, request: str, images: list[str], schema: dict) -> Reply:
        body = {
            "model": self.model,
            "system": prompt,
            "prompt": request,
            "images": images,
            "format": schema,                       # the model can only write this shape
            "options": OllamaOptions().model_dump(),
            "stream": False,
        }
        response = httpx.post(self.url, json=body, timeout=self.timeout)
        response.raise_for_status()                 # 404 = model not pulled, 500 = Ollama failed
        data = response.json()
        return Reply(raw=data["response"], model=self.model,
                     tokens_in=data.get("prompt_eval_count", 0), tokens_out=data.get("eval_count", 0))


class GeminiProvider:
    """
    Google's Gemini over plain REST (Step 20 t8). Runs on the server, so drafts
    work with the laptop off. Free tier: Google may keep what we send, so callers
    scrub the text first (app/ai/scrub.py). Images (base64 PNGs) are sent as
    inline parts; in the app only the laptop worker reads screenshots (Ollama),
    so Gemini sees one only in scripts/eval_extract.py (Step 21 t2).
    """
    BASE = "https://generativelanguage.googleapis.com/v1beta"
    WAITS = (5, 15, 30)                 # seconds between tries; 50 s in all stays under the 3-minute STUCK restart
    RETRY = {429, 500, 502, 503, 504}   # busy or briefly down: worth another try. 400/401 are our fault: stop.

    def __init__(self, api_key: str | None = None, model: str = GEMINI_MODEL,
                 timeout: float = 60, max_tokens: int = 2048):
        self.api_key = api_key if api_key is not None else GEMINI_API_KEY   # read now, so tests can swap it
        if not self.api_key:
            raise ValueError("GEMINI_API_KEY is not set")
        self.model = model
        self.url = f"{self.BASE}/models/{model}:generateContent"
        self.timeout = timeout          # the probe took 2.2 s; 60 s covers a slow day
        self.max_tokens = max_tokens    # a hard cap on the reply; a draft used 285

    def read(self, prompt: str, request: str, images: list[str], schema: dict) -> Reply:
        # One inline picture part per screenshot (inputs.py makes them base64 PNG), then the request text
        parts = [{"inline_data": {"mime_type": "image/png", "data": image}} for image in images]
        parts.append({"text": request})
        body = {
            "systemInstruction": {"parts": [{"text": prompt}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseJsonSchema": schema,
                "maxOutputTokens": self.max_tokens,
                "temperature": 0,                                   # 3.5 still honours it (3.6+ ignores it)
                "thinkingConfig": {"thinkingLevel": "MINIMAL"},     # no paid-for "thinking" tokens
            },
        }
        # The key goes in a header, not ?key= in the URL, so it never shows up in an error or a log
        for wait in (*self.WAITS, None):
            response = httpx.post(self.url, headers={"x-goog-api-key": self.api_key}, json=body, timeout=self.timeout)
            if response.status_code not in self.RETRY or wait is None:
                break
            time.sleep(wait)
        response.raise_for_status()             # still busy after ~50 s, or a 400/401/403: stop with the status
        data = response.json()

        candidate = data["candidates"][0]
        if candidate.get("finishReason") != "STOP":
            raise ValueError(f"Gemini stopped early: {candidate.get('finishReason')}")    # MAX_TOKENS = cut off mid-JSON
        usage = data.get("usageMetadata", {})
        return Reply(raw="".join(part.get("text", "") for part in candidate["content"]["parts"]),
                     model=self.model,
                     tokens_in=usage.get("promptTokenCount", 0),
                     tokens_out=usage.get("candidatesTokenCount", 0))


# Name in .env -> the class that talks to it
PROVIDERS = {"ollama": OllamaProvider, "gemini": GeminiProvider}


def get_provider(name: str = VISION_PROVIDER) -> VisionProvider:
    key = name.strip().lower()
    if key not in PROVIDERS:
        raise ValueError(f"VISION_PROVIDER {name!r} is not set up. Choose one of: {', '.join(PROVIDERS)}")
    return PROVIDERS[key]()
