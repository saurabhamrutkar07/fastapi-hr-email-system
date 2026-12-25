"""The AI switch (app/api/ai.py)."""
from pydantic import BaseModel


class AIStatus(BaseModel):
    enabled: bool               # false = no AI drafts (and no new vectors) until an admin turns it on
