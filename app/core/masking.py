"""
Hide HR contact details from everyone except admins.

HR contacts are a shared list that admins upload. Users only need a
contact's name, title and company to choose whom to email; sending works
by contact_id, so HR emails and phone numbers never have to leave the
server. Following data minimisation, API responses show them only to
admins, and everyone else gets MASK in their place.

Only responses change: the database always keeps the real values.
"""

import re

# Fixed length, so the stars do not reveal how long the real value is
MASK = "**********"


def can_see_contact_details(user) -> bool:
    """Only admins see HR emails and phone numbers. Any other role,
    including one added later, sees the mask (fail closed)."""
    return user.role == "admin"


def mask(value: str | None, show: bool) -> str | None:
    """The real value when `show` is True, otherwise MASK.
    None stays None, so the UI can still tell "no phone" from "hidden"."""
    if value is None:
        return None
    return value if show else MASK


def hide_in_text(text: str | None, secret: str | None, show: bool) -> str | None:
    """`text` with every copy of `secret` replaced by MASK, ignoring case.
    For messages that quote an address, like an SMTP error
    "{'priya@acme.com': (550, b'No such user')}"."""
    if show or not text or not secret:
        return text
    return re.sub(re.escape(secret), MASK, text, flags=re.IGNORECASE)
