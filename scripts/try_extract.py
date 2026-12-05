"""
Try the extractor on screenshots with the local Ollama model.

    python scripts/try_extract.py card.png
    python scripts/try_extract.py post1.png post2.png    (one post, many screenshots)

Prints the checked result and the warnings, and saves the raw reply with the
model name and prompt version in ai-runs/ (kept out of git) to compare later.
"""
import base64
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # so "app" can be imported
from app.ai.extraction import PROMPT, PROMPT_VERSION, Extraction, check

OLLAMA = "http://localhost:11434/api/generate"
MODEL = "qwen2.5vl:3b"


def main(paths: list[str]) -> None:
    images = [base64.b64encode(Path(p).read_bytes()).decode() for p in paths]
    body = {
        "model": MODEL,
        "system": PROMPT,
        "prompt": f"Here are {len(images)} screenshot(s) of the same card or post.",
        "images": images,
        "format": Extraction.model_json_schema(),   # the model can only write this shape
        "options": {"temperature": 0, "seed": 42},  # same input, same answer
        "stream": False,
    }
    started = time.time()
    reply = httpx.post(OLLAMA, json=body, timeout=600).json()
    seconds = round(time.time() - started, 1)

    raw = reply["response"]
    result, warnings = check(raw)

    print(result.model_dump_json(indent=2))
    print("warnings:", warnings or "none")
    print(f"{reply['prompt_eval_count']} tokens in, {reply['eval_count']} out, {seconds} s")

    # Keep the raw reply for audit and for comparing models and prompts later
    Path("ai-runs").mkdir(exist_ok=True)
    saved = Path("ai-runs") / f"{datetime.now():%Y%m%d-%H%M%S}.json"
    saved.write_text(json.dumps({
        "model": MODEL, "prompt_version": PROMPT_VERSION, "images": paths,
        "seconds": seconds, "raw": raw, "warnings": warnings,
    }, indent=2))
    print("saved", saved)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Usage: python scripts/try_extract.py IMAGE [IMAGE ...]")
    main(sys.argv[1:])
