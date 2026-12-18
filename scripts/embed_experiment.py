"""Experiment: do embeddings spot the same company or the same job better than plain text cleaning?"""
# Findings (2026-12-17, nomic-embed-text, no prefix):
# 1. Companies: clean() is enough for "Pvt. Ltd." style changes (7/12 right). Embeddings miss a simple typo
#    (Accenture vs Acenture 0.499) and raise false alarms on a shared word (Tech Mahindra vs Mahindra
#    Logistics 0.801). Short forms (TCS 0.558, HUL 0.453) are missed by both. Letter matching (difflib) gets the typo (0.94).
# 2. Jobs: embeddings measure "same topic", not "same job". An unrelated job is clearly lower (HR recruiter 0.417),
#    but city (Pune vs Bangalore 0.980), experience (senior vs junior 0.821) and "no Java" (0.758) all score
#    higher than two real same-job pairs (0.754, 0.743). No single threshold works.
# 3. Step 19 plan: letter/trigram matching (pg_trgm) for company names, embeddings (pgvector) only to shortlist
#    similar JDs, then compare location and experience columns, and an admin makes the final call. Never auto-merge.

import re

from scripts.try_embed import cosine, embed

# (text 1, text 2, are they really the same?)
COMPANY_PAIRS = [
    ("Acme Robotics", "ACME Robotics Pvt. Ltd.", True),
    ("Tata Consultancy Services", "TCS", True),
    ("Acme Robotics", "Acme Foods", False),
    ("Infosys", "Infosys Limited", True),
    ("Zoho", "Zomato", False),
    ("Google", "Alphabet", False),   # parent company, but not the same name for our HR list
    ("Accenture", "Acenture", True),                       # typo
    ("Wipro Technologies", "Wipro Tech", True),            # short word
    ("Hindustan Unilever", "HUL", True),                   # short form
    ("Swiggy", "Zomato", False),                           # same sector, different company
    ("Tech Mahindra", "Mahindra Logistics", False),        # common word
    ("Flipkart", "Flipkart Internet Private Limited", True),  # long legal name
]

JOB_PAIRS = [
    # 1. same job, different words (embeddings should WIN here)
    ("Backend developer to build REST APIs in Python with FastAPI and PostgreSQL.",
     "Python engineer to create web services using FastAPI, SQL databases and async code.", True),
    # 2. same job, short title vs full description
    ("Python Developer",
     "We are hiring a Python developer to build backend APIs with FastAPI and PostgreSQL.", True),
    # 3. same language, different role
    ("Python developer to build data pipelines with Pandas, Spark and Airflow.",
     "Python developer to build REST APIs with Django and PostgreSQL.", False),
    # 4. experience: senior vs fresher
    ("Senior backend developer, 10+ years, Python and FastAPI, will lead a team of 8.",
     "Junior backend developer, 0-1 years, Python and FastAPI, freshers welcome.", False),
    # 5. negation
    ("Backend developer, Java and Spring Boot required.",
     "Backend developer, no Java needed, Python and FastAPI only.", False),
    # 6. same job, different city
    ("Python backend developer in Pune, FastAPI and PostgreSQL, 2-5 years.",
     "Python backend developer in Bangalore, FastAPI and PostgreSQL, 2-5 years.", False),
    # 7. totally different job
    ("Python backend developer with FastAPI and PostgreSQL.",
     "HR recruiter to hire engineers and manage onboarding.", False),
]


def clean(name: str) -> str:
    """Plain text cleaning, no AI: lowercase, drop dots/commas, drop words like pvt, ltd, limited."""
    name = name.lower()
    name = name.replace(".","").replace(",","") # "acme robotics pvt ltd"
    name = re.sub(r"\b(pvt|private|ltd|limited|inc)\b", "", name)         #"acme robotics  " (extra spaces bache)
    return " ".join(name.split())


def compare(title: str, pairs: list[tuple[str, str, bool]]) -> None:
    """Embed both sides of every pair and print the score next to the real answer."""
    print(f"\n== {title} ==")
    left = embed([a for a, b, same in pairs])
    right = embed([b for a, b, same in pairs])
    for (a, b, same), va, vb in zip(pairs, left, right):
        score = cosine(va, vb)
        print(f"{score:.3f}  real:{same!s:<5}  {a[:45]}  <->  {b[:45]}")


if __name__ == "__main__":
    print(repr(clean("ACME Robotics Pvt. Ltd.")))   # expected 'acme robotics'
    print(repr(clean("Infosys Limited")))           # expected 'infosys'
    print(repr(clean("Incredible Tech Inc")))       # expected 'incredible tech'  ← \b ka test

    compare("Companies", COMPANY_PAIRS)
    compare("Jobs", JOB_PAIRS)