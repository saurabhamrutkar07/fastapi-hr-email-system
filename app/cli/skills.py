"""
Reads the skills of jobs saved before skill extraction (Step 21), or while Gemini
was busy. Runs in rounds until a round has nothing to do. Safe to run again: a job
whose skills were read by the current prompt is skipped. Each job is one Gemini call.

    python -m app.cli.skills                                        (laptop)
    docker compose exec -T api python -m app.cli.skills             (server)
"""

import asyncio

import httpx

from app.database.database import AsyncSessionLocal, engine
from app.services.skills_service import ROUND, read_missing_skills

PAUSE = 10      # seconds between rounds, so the free Gemini plan isn't hit all at once


async def backfill(pause: float = PAUSE) -> int:
    """Runs read_missing_skills until a round saves nothing. Returns the total."""
    total = 0
    async with AsyncSessionLocal() as db:
        while True:
            try:
                saved = await read_missing_skills(db, limit=ROUND)
            except (httpx.HTTPError, ValueError) as error:
                print(f"Stopped, Gemini said no: {error}. Run it again later; nothing is lost.")
                break
            print(f"round: {saved} job(s)")
            total += saved
            if saved == 0:
                break
            await asyncio.sleep(pause)
    print(f"Done: skills read for {total} job(s).")
    return total


async def main() -> None:
    await backfill()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
