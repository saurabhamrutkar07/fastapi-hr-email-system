"""
Takes contact details out of text before it goes to an outside AI (Step 20 t8, C2).

Gemini (free) writes the drafts and Voyage (free) makes the vectors; on free
tiers both may keep what we send. The email body never needs a phone, an
email address or a link (the signature template adds mine from my profile),
so the AI gets only the resume content: skills, work, projects, companies.

One-way: nothing is put back. A vector can't be turned back into text, and
the draft gets my details from the template, not from the model.
"""
import re

# Order matters: emails first, because "me@gmail.com" also looks like a domain.
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")

# A link: starts with http(s):// or www., or is a domain with a path (github.com/me),
# or is a bare company site (zoho.com, tcs.co.in). "Node.js", "ASP.NET" and
# "socket.io" are tech names, so .js/.net/.io without a path are not links.
URL = re.compile(r"(?:https?://|www\.)\S+"
                 r"|\b[\w-]+(?:\.[\w-]+)*\.(?:com|in|io|dev|me|app|org|co)/\S*"
                 r"|\b[\w-]+(?:\.[\w-]+)*\.(?:com|in|org|co)\b", re.IGNORECASE)

# Something that might be a phone: digits with spaces, dashes, dots or brackets between them.
# "2019 - 2023" also looks like this, so the digits are counted before it is removed.
PHONE = re.compile(r"(?<!\w)\+?\(?\d[\d\s().-]{8,}\d(?!\w)")
PHONE_DIGITS = range(10, 14)        # 10 digits, or 11-13 with a country code (+91 ...)


def _phone_or_keep(match: re.Match) -> str:
    """Removes the match if it has a phone's number of digits; keeps "2019 - 2023"."""
    digits = sum(ch.isdigit() for ch in match.group())
    return "" if digits in PHONE_DIGITS else match.group()


def scrub(text: str, names: list[str] = ()) -> str:
    """
    The text without emails, links, phone numbers or the given names
    (my full name and each part of it, as whole words, any case).
    """
    text = EMAIL.sub("", text)
    text = URL.sub("", text)
    text = PHONE.sub(_phone_or_keep, text)

    for name in names:
        parts = [name] + name.split()                     # "Asha Rao" -> "Asha Rao", "Asha", "Rao"
        for part in parts:
            if len(part) >= 3:                             # skip initials like "K."
                text = re.sub(rf"\b{re.escape(part)}\b", "", text, flags=re.IGNORECASE)

    return re.sub(r"[ \t]{2,}", " ", text).strip()        # tidy the gaps left behind
