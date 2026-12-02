"""
Turn a company name into the key used to match companies.

"TCS", " tcs ", "TCS Pvt. Ltd." and "Tcs Private Limited" all become "tcs",
so they are saved as one company (companies.name_key). A company written
in different words ("Tata Consultancy Services") still needs an admin merge.
"""
import re

# Legal endings that don't tell companies apart. Removed from the end one
# at a time, so "pvt ltd" and "private limited" go too.
LEGAL_ENDINGS = ("limited", "ltd", "private", "pvt", "inc", "llp", "llc")

# Same limit as the company field on contacts (app/schemas/fresh_contacts.py)
MAX_LENGTH = 150


def clean_company_name(name: str | None) -> str | None:
    """The name as typed, with extra spaces removed; None when blank."""
    if name is None:
        return None
    name = " ".join(name.split())
    return name[:MAX_LENGTH] or None


def company_key(name: str) -> str:
    """
    The matching key: lower case, "&" as "and", no punctuation, single
    spaces, legal endings removed. Empty when nothing is left.

        company_key("TCS Pvt. Ltd.")        -> "tcs"
        company_key("Johnson & Johnson")    -> "johnson and johnson"
    """
    key = name.lower().replace("&", " and ")
    key = re.sub(r"[^\w\s]", " ", key)      # dots, commas, brackets become spaces
    words = key.split()

    # Keep at least one word, so a company really called "Limited" keeps its name
    while len(words) > 1 and words[-1] in LEGAL_ENDINGS:
        words.pop()

    return " ".join(words)[:MAX_LENGTH]
