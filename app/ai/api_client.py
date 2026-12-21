"""
A small client for ColdReach's own API, used by tools that run on the laptop
(the review script, and the laptop worker that reads uploads).

It goes through the same API as the website, so every rule still applies:
login, email checks, merging duplicates, linking companies.
"""
from typing import Optional

import httpx

LOCAL_URL = "http://localhost:8000"
LIVE_URL = "https://saurabhamrutkar.com/api"


class APIError(Exception):
    """Something the person running the tool can read and act on."""


def reason(response: httpx.Response) -> str:
    """FastAPI's error detail in plain words: a string, or the first field error."""
    try:
        detail = response.json().get("detail")
    except ValueError:
        detail = None
    if isinstance(detail, list) and detail:
        field = ".".join(str(part) for part in detail[0].get("loc", [])[1:])
        return f"{field}: {detail[0].get('msg')}" if field else str(detail[0].get("msg"))
    return str(detail) if detail else f"HTTP {response.status_code}"


class ColdReachAPI:
    def __init__(self, base_url: str = LOCAL_URL, client: Optional[httpx.Client] = None):
        self.base_url = base_url.rstrip("/")
        self.client = client or httpx.Client(base_url=self.base_url, timeout=30)

    def request(self, method: str, path: str, **kwargs) -> dict:
        try:
            response = self.client.request(method, path, **kwargs)
        except httpx.HTTPError:
            raise APIError(f"Can't reach {self.base_url}. Is the backend (or the server) running?")
        if response.status_code == 429:
            raise APIError("Too many tries. Wait a minute and try again.")
        if response.status_code >= 400:
            raise APIError(reason(response))
        return response.json() if response.content else None   # 204 = nothing to send back

    def login(self, email: str, password: str) -> dict:
        """Signs in and keeps the access token in memory only. Returns who signed in."""
        #print(email, password)
        try:
            token = self.request("POST", "/auth/login", json={"email": email, "password": password})["access_token"]
        except APIError as error:
            raise APIError(f"Login failed: {error}")
        self.client.headers["Authorization"] = f"Bearer {token}"
        return self.request("GET", "/users/me")

    def add_contact(self, payload: dict) -> dict:
        """Adds one HR contact; the reply says whether it was new or merged into an existing one."""
        return self.request("POST", "/hr-contacts/v2/add", json=payload)


class WorkerAPI(ColdReachAPI):
    """The laptop worker's side of /worker/*: it signs in with its own worker token, not a user's login."""

    def __init__(self, base_url: str, token: str, client: Optional[httpx.Client] = None):
        super().__init__(base_url, client)
        self.client.headers["Authorization"] = f"Bearer {token}"

    def claim(self) -> Optional[dict]:
        """The next upload to read, or None when there is nothing to do."""
        return self.request("POST", "/worker/claim")

    def renew(self, job_id: int) -> dict:
        return self.request("POST", f"/worker/jobs/{job_id}/renew")

    def result(self, job_id: int, payload: dict) -> dict:
        return self.request("POST", f"/worker/jobs/{job_id}/result", json=payload)

    def fail(self, job_id: int, error: str) -> dict:
        return self.request("POST", f"/worker/jobs/{job_id}/fail", json={"error": error[:500]})

    def embeddings_todo(self) -> list[dict]:
        """Jobs that need a JD vector (up to 20): [{job_id, text}, ...]."""
        return self.request("GET", "/worker/embeddings/todo")

    def save_embeddings(self, items:list[dict]) -> dict:
        """The vectors made for them; the reply says how many the server saved."""
        return self.request("POST", "/worker/embeddings", json={"items": items})

    def chunks_todo(self) -> list[dict]:
        """Resume and JD chunks that need a vector (up to 20): [{chunk_id, text}, ...]."""
        return self.request("GET", "/worker/chunks/todo")

    def save_chunks(self, items: list[dict]) -> dict:
        """The vectors made for them; the reply says how many the server saved."""
        return self.request("POST", "/worker/chunks", json={"items": items})
    
    def claim_draft(self) -> Optional[dict]:
        """The next AI email draft to write (Step 20), or None: {id, title, company, jd, pieces}."""
        return self.request("POST", "/worker/drafts/claim")

    def draft_result(self, draft_id: int, payload: dict) -> dict:
        return self.request("POST", f"/worker/drafts/{draft_id}/result", json=payload)

    def draft_fail(self, draft_id: int, error: str) -> dict:
        return self.request("POST", f"/worker/drafts/{draft_id}/fail", json={"error": error[:500]})

    def download(self, url: str) -> bytes:
        """A file from its private S3 link (straight from S3, not through our server)."""
        try:
            response = httpx.get(url, timeout=60)
            response.raise_for_status()
        except httpx.HTTPError:
            raise APIError("Couldn't download the uploaded file (its link may have run out).")
        return response.content
