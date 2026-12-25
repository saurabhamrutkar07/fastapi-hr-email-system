"""
Makes the vectors that are missing (Step 20 t8): for jobs and chunks saved before
Voyage, or while Voyage was busy. Runs in rounds until a round has nothing to do.
Safe to run again: anything that already has a current vector is skipped.
Run it where the database is, after `python -m app.cli.chunks`:

    python -m app.cli.vectors                                       (laptop)
    docker compose exec -T api python -m app.cli.vectors            (server)
"""

import asyncio

import httpx

from app.database.database import AsyncSessionLocal, engine
from app.services.embedding_service import embed_missing

ROUND = 40      # items per round: 40 chunks stay well under Voyage's free 10K tokens a minute
PAUSE = 30      # seconds between rounds: free Voyage allows about 3 requests a minute


async def backfill(pause: float = PAUSE) -> dict:
    """Runs embed_missing until a round saves nothing. Returns the totals."""
    total = {"jobs": 0, "chunks": 0}
    async with AsyncSessionLocal() as db:
        while True:
            try:
                saved = await embed_missing(db, limit=ROUND)
            except (httpx.HTTPError, ValueError) as error:
                print(f"Stopped, Voyage said no: {error}. Run it again later; nothing is lost.")
                break
            print(f"round: {saved['jobs']} job(s), {saved['chunks']} chunk(s)")
            total["jobs"] += saved["jobs"]
            total["chunks"] += saved["chunks"]
            if saved["jobs"] + saved["chunks"] == 0:
                break
            await asyncio.sleep(pause)
    print(f"Done: {total['jobs']} job vector(s), {total['chunks']} chunk vector(s) made.")
    return total


async def main() -> None:
    await backfill()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
