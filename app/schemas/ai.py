"""The AI switch and the AI consent (app/api/ai.py)."""
from datetime import datetime
from typing import Optional

from pydantic import BaseModel


class AIStatus(BaseModel):
    enabled: bool               # false = no AI drafts (and no new vectors) until an admin turns it on


class AIConsentStatus(BaseModel):
    granted: bool                         # true = yes to the current terms: AI drafts, AI Upload and resume vectors allowed
    terms_version: str                    # the current terms ("v1"); new terms need a new yes
    answered_at: Optional[datetime] = None    # when the user last said yes or no (None = never)
