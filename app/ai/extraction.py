"""
What the AI reads from a screenshot of a visiting card or a job post.

These Pydantic models are the one source for three jobs:
1. Extraction.model_json_schema() goes to the model as `format`, so it
   can only write JSON in this shape (structured outputs)
2. Extraction.model_validate_json() checks the reply
3. The validators fix what a small model gets wrong (a bad email, a phone
   with +91) and note each fix as a warning for the person reviewing it

Every field is required but may be null, so the model has to decide about
each one ("is there an email?") instead of quietly leaving it out.
"""
import re
from collections import Counter
from typing import Optional

from pydantic import (BaseModel, EmailStr, Field, TypeAdapter, ValidationError,
                      ValidationInfo, field_validator, model_validator)

# Saved with every result, so a wrong answer can be traced to the prompt that gave it.
# Change the prompt -> bump the version.
# v1 made up a job from a visiting card; v2 says a card has no job;
# v3 also reads pasted text and PDFs.
PROMPT_VERSION = "extract-v3"
PROMPT = (
    "You read visiting cards and job posts (screenshots or text) for a job seeker. "
    "Fill in the JSON. Copy names, emails and phone numbers exactly as written. "
    "If a value is not shown, use null. Never guess. "
    "A visiting card is not a job opening: set job to null unless it says they are hiring."
)

# Words a model writes when a value is missing; they all mean null
EMPTY = {"", "null", "none", "n/a", "na", "-", "not mentioned", "not available"}

email_check = TypeAdapter(EmailStr)


def warn(info: ValidationInfo, message: str) -> None:
    """Note a fix for the reviewer. The caller passes context={"warnings": []}."""
    if info.context is not None:
        info.context["warnings"].append(message)


class Cleaned(BaseModel):
    """Trims every text field and turns "", "N/A", "null"... into None."""

    @field_validator("*", mode="before")
    @classmethod
    def empty_is_none(cls, value):
        if isinstance(value, str):
            value = value.strip()
            if value.lower() in EMPTY:
                return None
        return value


class Contact(Cleaned):
    name: Optional[str] = Field(..., description="Full name of the HR or recruiter")
    job_title: Optional[str] = Field(..., description="Their role, e.g. Talent Acquisition Manager")
    email: Optional[str] = Field(..., description="Email address exactly as written")
    phone: Optional[str] = Field(..., description="Phone number exactly as written")

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: Optional[str], info: ValidationInfo) -> Optional[str]:
        if value is None:
            return None
        try:
            return str(email_check.validate_python(value)).lower()
        except ValidationError:
            warn(info, f"email {value!r} doesn't look valid, removed")
            return None

    @field_validator("phone")
    @classmethod
    def ten_digits(cls, value: Optional[str], info: ValidationInfo) -> Optional[str]:
        if value is None:
            return None
        digits = re.sub(r"\D", "", value)          # "+91 98765-43210" -> "919876543210"
        if len(digits) == 12 and digits.startswith("91"):
            digits = digits[2:]
        elif len(digits) == 11 and digits.startswith("0"):
            digits = digits[1:]
        if len(digits) == 10:
            return digits
        warn(info, f"phone {value!r} is not a 10-digit number, removed")
        return None


class Job(Cleaned):
    title: Optional[str] = Field(..., description="Job title, e.g. Python Backend Developer")
    location: Optional[str] = Field(..., description="City and work mode, e.g. Pune (Hybrid)")
    experience: Optional[str] = Field(..., description="Experience asked for, e.g. 2-4 years")
    skills: list[str] = Field(..., description="Skills asked for; [] if none are listed")
    description: Optional[str] = Field(..., description="Job description text copied from the post; null if none is written")


class Extraction(Cleaned):
    company: Optional[str] = Field(..., description="The company that is hiring or that the HR works for")
    contacts: list[Contact] = Field(..., description="Every HR or recruiter shown; [] if none")
    job: Optional[Job] = Field(..., description="The job opening if the post says they are hiring; null for a visiting card")

    @model_validator(mode="after")
    def drop_empty_parts(self, info: ValidationInfo) -> "Extraction":
        # One email on several contacts (e.g. people tagged in a post given the post's email)
        # belongs to the first of them only
        counts = Counter(c.email for c in self.contacts if c.email)
        for email, times in counts.items():
            if times > 1:
                warn(info, f"email {email!r} was on {times} contacts, kept on the first")
                for contact in [c for c in self.contacts if c.email == email][1:]:
                    contact.email = None

        # A contact left with no name, email or phone tells us nothing
        kept = [c for c in self.contacts if c.name or c.email or c.phone]
        if len(kept) < len(self.contacts):
            warn(info, f"{len(self.contacts) - len(kept)} empty contact(s) removed")
        self.contacts = kept
        if self.job and not (self.job.title or self.job.description):
            warn(info, "job had no title or description, removed")
            self.job = None
        return self


def check(reply: str) -> tuple[Extraction, list[str]]:
    """Check and clean the model's JSON reply. Raises ValidationError if the shape is wrong."""
    context = {"warnings": []}
    result = Extraction.model_validate_json(reply, context=context)
    return result, context["warnings"]
