"""
The AI model behind one small interface (the adapter pattern).

The rest of the code calls provider.read(...) and gets a Reply back. It never
knows which model ran. VISION_PROVIDER in .env picks the provider; a cloud
model for the server is added later as one new class in PROVIDERS.
"""
from dataclasses import dataclass
from typing import Protocol

import httpx
from pydantic import BaseModel, ConfigDict

from app.core.config import OLLAMA_MODEL, OLLAMA_URL, VISION_PROVIDER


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


# Name in .env -> the class that talks to it
PROVIDERS = {"ollama": OllamaProvider}


def get_provider(name: str = VISION_PROVIDER) -> VisionProvider:
    key = name.strip().lower()
    if key not in PROVIDERS:
        raise ValueError(f"VISION_PROVIDER {name!r} is not set up. Choose one of: {', '.join(PROVIDERS)}")
    return PROVIDERS[key]()
