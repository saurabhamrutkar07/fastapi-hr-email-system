"""
Who may call /worker/*: a laptop worker with its own token, never a user.

A worker token looks like wk_<43 random characters> and opens only the
worker routes; a user's login token doesn't open them, and a worker token
doesn't open any user route (it isn't a valid login). The database keeps
only each token's SHA-256, so a leaked database leaks no working token.

Why SHA-256 and not bcrypt like passwords: a token is 256 random bits, so
it can't be guessed; bcrypt is slow on purpose because people choose
passwords that can be guessed.
"""
import hashlib
import secrets
from datetime import datetime, timezone

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.database import get_db
from app.models.models import WorkerToken

PREFIX = "wk_"
worker_bearer = HTTPBearer()


def new_token() -> str:
    return PREFIX + secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def get_current_worker(
    credentials: HTTPAuthorizationCredentials = Depends(worker_bearer),
    db: AsyncSession = Depends(get_db),
) -> WorkerToken:
    """The worker whose token was sent. Notes when it was last used."""
    refused = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not a valid worker token.")
    token = credentials.credentials
    if not token.startswith(PREFIX):            # a user's login token stops here
        raise refused
    worker = (await db.execute(
        select(WorkerToken).where(WorkerToken.token_hash == hash_token(token))
    )).scalar_one_or_none()
    if worker is None or worker.revoked_at is not None:
        raise refused
    worker.last_used_at = datetime.now(timezone.utc)
    await db.commit()
    return worker
