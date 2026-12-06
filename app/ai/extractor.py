"""
One call from any input to checked JSON:

    source = from_files([("card.png", data)])   or   from_text(pasted)
    result = extract(source)

Source -> the provider (whichever model .env picks) -> check() -> the
grounding check -> Result with everything needed to review and to audit it.
"""
import re
import time
from dataclasses import dataclass
from typing import Optional

from app.ai.extraction import PROMPT, PROMPT_VERSION, Extraction, check
from app.ai.inputs import Source
from app.ai.providers import VisionProvider, get_provider


@dataclass
class Result:
    extraction: Extraction
    warnings: list[str]
    raw: str                # kept as the model wrote it, for audit and for comparing models
    model: str
    prompt_version: str
    source_kind: str
    tokens_in: int
    tokens_out: int
    seconds: float


def describe(source: Source) -> str:
    """The user message: what the model is looking at."""
    if source.kind == "images":
        return f"Here are {len(source.images)} screenshot(s) of the same card or post."
    if source.kind == "pdf-scan":
        return f"Here are {len(source.images)} page(s) of a PDF."
    return f"Here is the text of a card or post:\n\n{source.text}"


def not_in_text(extraction: Extraction, text: str) -> list[str]:
    """Grounding check: with text input, every email, phone and name must be in that text."""
    words = " ".join(text.lower().split())        # one space between words, lowercase
    digits = re.sub(r"\D", "", text)
    warnings = []
    for contact in extraction.contacts:
        if contact.email and contact.email not in words:
            warnings.append(f"email {contact.email!r} is not in the text, check it")
        if contact.phone and contact.phone not in digits:
            warnings.append(f"phone {contact.phone!r} is not in the text, check it")
        if contact.name and " ".join(contact.name.lower().split()) not in words:
            warnings.append(f"name {contact.name!r} is not in the text, check it")
    return warnings


def extract(source: Source, provider: Optional[VisionProvider] = None) -> Result:
    provider = provider or get_provider()
    started = time.monotonic()
    reply = provider.read(PROMPT, describe(source), source.images, Extraction.model_json_schema())
    seconds = round(time.monotonic() - started, 1)

    extraction, warnings = check(reply.raw)       # raises ValidationError if the shape is wrong
    if source.text:
        warnings += not_in_text(extraction, source.text)

    return Result(extraction=extraction, warnings=warnings, raw=reply.raw, model=reply.model,
                  prompt_version=PROMPT_VERSION, source_kind=source.kind,
                  tokens_in=reply.tokens_in, tokens_out=reply.tokens_out, seconds=seconds)
