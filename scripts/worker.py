"""
The laptop worker: reads AI uploads with the local model and sends back what it found.
Vectors and email drafts are made on the server now (Voyage and Gemini, Step 20 t8).

    $env:WORKER_TOKEN = "wk_..."        (from: python -m app.cli.worker_tokens make saurabh-laptop)
    python scripts/worker.py            (the local backend)
    python scripts/worker.py --live     (saurabhamrutkar.com; the server must be on)

It asks for work every 10 seconds; the server never connects to the laptop.
While the AI reads, a second thread renews the job's lease every minute.
Ctrl+C stops it; an upload it was reading goes back to the queue within 5 minutes.
"""
import argparse
import os
import sys
import threading
import time
from pathlib import Path

import httpx
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # so "app" can be imported
from app.ai.api_client import LIVE_URL, LOCAL_URL, APIError, WorkerAPI
from app.ai.extractor import extract
from app.ai.inputs import from_files, from_text
from app.core.config import OLLAMA_URL

IDLE_SECONDS = 10           # how often to ask when there is nothing to do
MAX_WAIT_SECONDS = 120      # the longest pause after errors (10, 20, 40, 80, 120...)
RENEW_SECONDS = 60          # well inside the server's 5-minute lease


def ai_is_up() -> bool:
    """Don't take a job while Ollama is off: a job would fail for the laptop's fault, not the upload's."""
    try:
        return httpx.get(f"{OLLAMA_URL.rstrip('/')}/api/tags", timeout=5).status_code == 200
    except httpx.HTTPError:
        return False


def keep_renewing(api: WorkerAPI, job_id: int, stop: threading.Event) -> None:
    """Runs in its own thread: every minute, until told to stop, tell the server we are still reading."""
    while not stop.wait(RENEW_SECONDS):
        try:
            api.renew(job_id)
        except APIError as error:
            print(f"  couldn't renew upload #{job_id}: {error}")


def read(api: WorkerAPI, job: dict) -> dict:
    """The upload through the Step 16 extractor; returns what the server's result route expects."""
    if job["text"]:
        source = from_text(job["text"])
    else:
        source = from_files([(f["name"], api.download(f["url"])) for f in job["files"]])
    result = extract(source)
    return {"raw": result.raw, "model": result.model, "prompt_version": result.prompt_version,
            "source_kind": result.source_kind, "tokens_in": result.tokens_in,
            "tokens_out": result.tokens_out, "seconds": result.seconds,
            "source_text": result.text if result.source_kind == "pdf-text" else None}


def work_on(api: WorkerAPI, job: dict) -> None:
    stop = threading.Event()
    renewer = threading.Thread(target=keep_renewing, args=(api, job["id"], stop), daemon=True)
    renewer.start()
    try:
        payload = read(api, job)
    except (ValueError, ValidationError, APIError, httpx.HTTPError) as error:
        print(f"  couldn't read upload #{job['id']}: {error}")
        api.fail(job["id"], f"Couldn't read it: {error}")
        return
    finally:
        stop.set()
        renewer.join()
    api.result(job["id"], payload)
    print(f"  upload #{job['id']} done in {payload['seconds']} s")


def main(argv: list[str], sleep=time.sleep, rounds=None) -> None:
    """rounds: stop after that many loops (for tests); None = run until Ctrl+C."""
    parser = argparse.ArgumentParser(description="Read AI uploads with the local model")
    parser.add_argument("--live", action="store_true", help="work for saurabhamrutkar.com instead of the local backend")
    args = parser.parse_args(argv)
    token = os.environ.get("WORKER_TOKEN", "")
    if not token:
        sys.exit("Set WORKER_TOKEN first (make one with: python -m app.cli.worker_tokens make <name>).")

    url = LIVE_URL if args.live else LOCAL_URL
    api = WorkerAPI(url, token)
    print(f"Worker started for {url}. Ctrl+C to stop.")
    wait = IDLE_SECONDS
    try:
        while rounds is None or rounds > 0:
            rounds = None if rounds is None else rounds - 1
            if not ai_is_up():
                print(f"Ollama isn't running at {OLLAMA_URL}; waiting.")
                sleep(wait)
                continue
            try:
                job = api.claim()
            except APIError as error:
                print(f"Server: {error} (trying again in {wait} s)")
                sleep(wait)
                wait = min(wait * 2, MAX_WAIT_SECONDS)
                continue
            wait = IDLE_SECONDS
            if job is None:
                sleep(IDLE_SECONDS)                                  # nothing to read
                continue

            what = f"{len(job['files'])} file(s)" if job["files"] else "text"
            print(f"Reading upload #{job['id']} ({what})...")
            try:
                work_on(api, job)
            except APIError as error:
                print(f"  couldn't send the result for #{job['id']}: {error}")
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main(sys.argv[1:])
