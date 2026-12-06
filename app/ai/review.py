"""
Turns the AI's result into HR contacts the app can save, and says what stops
one from being saved, so the reviewer can fix it first.

The AI only fills the form; a person checks it and presses save.
"""
from dataclasses import asdict, dataclass
from typing import Optional

from app.ai.extraction import Contact, Extraction

# What the reviewer can change, and the name of each in the app's API
FIELDS = {"name": "name", "email": "email", "title": "title", "company": "company_name", "phone": "contact_number"}


@dataclass
class Draft:
    """One HR contact on its way to POST /hr-contacts/v2/add."""
    name: Optional[str]
    email: Optional[str]
    title: Optional[str]
    company: Optional[str]
    phone: Optional[str]

    def problems(self) -> list[str]:
        """What the app would refuse; empty means it can be saved."""
        problems = []
        if not self.name or len(self.name) < 2:
            problems.append("no name (the app needs one)")
        if not self.email:
            problems.append("no email (the app needs one)")
        return problems

    def payload(self) -> dict:
        """The JSON body for the API, without empty fields."""
        return {FIELDS[key]: value for key, value in asdict(self).items() if value is not None}


def drafts(extraction: Extraction) -> list[Draft]:
    return [Draft(name=c.name, email=c.email, title=c.job_title, company=extraction.company, phone=c.phone)
            for c in extraction.contacts]


def edit(draft: Draft, field: str, value: str) -> list[str]:
    """Change one field with the same cleaning the AI's answer gets; returns any warnings."""
    if field not in FIELDS:
        raise ValueError(f"Choose one of: {', '.join(FIELDS)}")
    if field == "company":
        draft.company = value.strip() or None
        return []
    # Email, phone, name and title go through the Contact rules (valid email, 10-digit phone, "N/A" = empty)
    fields = {"name": draft.name, "job_title": draft.title, "email": draft.email, "phone": draft.phone}
    fields["job_title" if field == "title" else field] = value
    context = {"warnings": []}
    cleaned = Contact.model_validate(fields, context=context)
    draft.name, draft.title, draft.email, draft.phone = cleaned.name, cleaned.job_title, cleaned.email, cleaned.phone
    return context["warnings"]
