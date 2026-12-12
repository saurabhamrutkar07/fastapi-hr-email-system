"""
Make, list and revoke laptop worker tokens. Run it where the database is:

    python -m app.cli.worker_tokens make saurabh-laptop      (prints the token once)
    python -m app.cli.worker_tokens list
    python -m app.cli.worker_tokens revoke saurabh-laptop

On the server, inside the app's container:
    docker compose exec -T api python -m app.cli.worker_tokens make saurabh-laptop

Only the token's SHA-256 is saved; copy the token when it is shown.
"""
import argparse
import asyncio
import sys
from datetime import datetime, timezone

from sqlalchemy import select

from app.core.worker_auth import hash_token, new_token
from app.database.database import AsyncSessionLocal, engine
from app.models.models import WorkerToken


async def make(name: str) -> str:
    async with AsyncSessionLocal() as session:
        if (await session.execute(select(WorkerToken).where(WorkerToken.name == name))).scalar_one_or_none():
            raise SystemExit(f"A worker called {name!r} already exists. Revoke it first, or pick another name.")
        token = new_token()
        session.add(WorkerToken(name=name, token_hash=hash_token(token)))
        await session.commit()
        return token


async def revoke(name: str) -> None:
    async with AsyncSessionLocal() as session:
        worker = (await session.execute(select(WorkerToken).where(WorkerToken.name == name))).scalar_one_or_none()
        if worker is None:
            raise SystemExit(f"No worker called {name!r}.")
        worker.revoked_at = datetime.now(timezone.utc)
        # a revoked name is freed, so the same laptop can get a new token
        worker.name = f"{name} (revoked {worker.revoked_at:%Y-%m-%d %H:%M})"
        await session.commit()


async def listing() -> list[WorkerToken]:
    async with AsyncSessionLocal() as session:
        return (await session.execute(select(WorkerToken).order_by(WorkerToken.id))).scalars().all()


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(description="Laptop worker tokens")
    parser.add_argument("action", choices=["make", "list", "revoke"])
    parser.add_argument("name", nargs="?", help="the worker's name, e.g. saurabh-laptop")
    args = parser.parse_args(argv)
    if args.action != "list" and not args.name:
        parser.error(f"{args.action} needs the worker's name")

    async def run():
        try:
            if args.action == "make":
                token = await make(args.name)
                print(f"Token for {args.name} (copy it now, it is shown only once):\n{token}")
            elif args.action == "revoke":
                await revoke(args.name)
                print(f"{args.name} can no longer read uploads.")
            else:
                for w in await listing():
                    state = "revoked" if w.revoked_at else f"last used {w.last_used_at or 'never'}"
                    print(f"{w.name}: made {w.created_at:%Y-%m-%d}, {state}")
        finally:
            await engine.dispose()

    asyncio.run(run())


if __name__ == "__main__":
    main(sys.argv[1:])
