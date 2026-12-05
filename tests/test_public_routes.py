"""
Deny by default: every route needs a signed-in user, except the few on PUBLIC.

The test finds the routes itself, so a new route that forgets
Depends(get_current_user) fails here, even before anyone writes a test for it.
(OWASP Top 10, A01 Broken Access Control.)
"""
import re

from fastapi.routing import APIRoute

from app.main import app

# The only routes a signed-out person may call. Add to this list on purpose, never by accident.
PUBLIC = {
    "GET /health",
    "POST /auth/signup", "POST /auth/verify-otp", "POST /auth/set-password",
    "POST /auth/login", "POST /auth/refresh", "POST /auth/logout",
    "POST /auth/forgot-password", "POST /auth/reset-password",
    "GET /auth/google/login", "GET /auth/google/callback", "POST /auth/google/exchange",
}


def all_routes() -> list[tuple[str, str]]:
    """(method, path) for every API route, e.g. ("PUT", "/jobs/{job_id}")."""
    return [(method, route.path) for route in app.routes if isinstance(route, APIRoute)
            for method in sorted(route.methods)]


def with_ids(path: str) -> str:
    """/jobs/{job_id}/close -> /jobs/1/close, so the route can be called."""
    return re.sub(r"\{[^}]+\}", "1", path)


async def test_every_other_route_refuses_signed_out_people(client):
    let_in = []
    for method, path in all_routes():
        if f"{method} {path}" in PUBLIC:
            continue
        r = await client.request(method, with_ids(path))
        if r.status_code not in (401, 403):
            let_in.append(f"{method} {path} -> {r.status_code}")
    assert let_in == [], "These routes answer without a login:\n" + "\n".join(let_in)


async def test_the_public_list_names_only_real_routes(client):
    # A renamed or removed route must leave the list too, so the list stays the truth
    real = {f"{method} {path}" for method, path in all_routes()}
    assert PUBLIC - real == set()
