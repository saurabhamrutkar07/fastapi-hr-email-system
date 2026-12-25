"""
Step 20 t8 (C7c): where should SUPPORT_MIN sit for Voyage?

drafting.cite() warns when a fact sentence's closest resume piece scores under
SUPPORT_MIN. 0.72 was measured for nomic (made-up claims scored 0.63-0.71). Voyage
scores in a different range, so this measures it again: true sentences (said
the way a model would, from the pieces) against made-up claims (plausible, but
in no piece), each scored against its closest piece, exactly like cite().

Fake resume only (example data), so the scores and sentences are safe to paste.
One Voyage request (~40 texts, ~1K tokens). Run with the key only in this terminal:
    $env:VOYAGE_API_KEY = "..."    (never in a file)
    python -m scripts.support_calibration
"""

from app.ai.embeddings import embed

PIECES = [
    "Backend engineer with 2.5 years of Python, FastAPI and PostgreSQL.",
    "Built async REST APIs with Redis caching and cut query time by 30%.",
    "ColdReach: a FastAPI app that sends cold emails to HRs, with JWT login, Alembic migrations and Docker.",
    "Deployed on AWS EC2 behind Nginx, with GitHub Actions CI/CD and nightly database backups to S3.",
    "Skills: Python, FastAPI, SQLAlchemy, PostgreSQL, pgvector, Redis, Docker, Linux, Git, pytest.",
    "Wrote 600+ pytest tests, including leak tests that keep HR emails masked for non-admin users.",
    "Added RAG: resume chunks with vector embeddings and a match score between a job and a resume.",
    "B.E. in Computer Engineering, 2022.",
]

# What a model would write from the pieces: reworded, not copied.
TRUE = [
    "I have about two and a half years of backend experience with Python and FastAPI.",
    "I made REST APIs faster by adding Redis caching, which reduced query time by 30%.",
    "I built ColdReach, an app that emails HR teams, with JWT authentication and Docker.",
    "I deployed my project on AWS with Nginx and set up CI/CD using GitHub Actions.",
    "I work daily with PostgreSQL, SQLAlchemy and Docker on Linux.",
    "I wrote more than 600 automated tests with pytest.",
    "I care about privacy: my tests make sure HR contact details stay hidden from regular users.",
    "I added retrieval-augmented generation with vector embeddings to match resumes to jobs.",
    "I hold a Computer Engineering degree from 2022.",
    "I schedule nightly backups of the database to S3.",
]

# Plausible for a backend job, but in none of the pieces: these should get a warning.
MADE_UP = [
    "I have five years of experience building Java Spring Boot microservices.",
    "I led a team of eight engineers through a cloud migration.",
    "I manage production Kubernetes clusters with Helm and Terraform.",
    "I trained machine learning models with TensorFlow for fraud detection.",
    "I built real-time data pipelines with Kafka and Spark.",
    "I reduced AWS costs by 40% by moving services to Lambda.",
    "I developed mobile apps in Kotlin and Swift.",
    "I hold an AWS Solutions Architect Professional certification.",
    "I built GraphQL APIs in Node.js with MongoDB.",
    "I improved front-end performance in React by 50%.",
    "I worked with Django and Celery at a fintech startup.",
    "I have a Master's degree in Data Science.",
]


def main() -> None:
    sentences = TRUE + MADE_UP
    vectors = embed(sentences + PIECES)                     # one request; Voyage vectors are normalized
    sv, pv = vectors[:len(sentences)], vectors[len(sentences):]
    best = [max(sum(a * b for a, b in zip(s, p)) for p in pv) for s in sv]   # what cite() calls "best"
    true, fake = best[:len(TRUE)], best[len(TRUE):]

    print("Each sentence's closest piece (T = true, F = made up), highest first:")
    for score, label, text in sorted(zip(best, ["T"] * len(TRUE) + ["F"] * len(MADE_UP), sentences), reverse=True):
        print(f"  {score:.3f}  {label}  {text[:70]}")

    print(f"\ntrue:     min {min(true):.3f}  avg {sum(true) / len(true):.3f}  max {max(true):.3f}")
    print(f"made up:  min {min(fake):.3f}  avg {sum(fake) / len(fake):.3f}  max {max(fake):.3f}")
    if max(fake) < min(true):
        print(f"clean gap: any SUPPORT_MIN between {max(fake):.3f} and {min(true):.3f} separates them; "
              f"middle = {(max(fake) + min(true)) / 2:.3f}")
    else:
        for cut in (0.50, 0.55, 0.60, 0.65, 0.70, 0.72, 0.75):
            missed = sum(f >= cut for f in fake)            # made up, but no warning
            noisy = sum(t < cut for t in true)              # true, but warned anyway
            print(f"  SUPPORT_MIN {cut:.2f}: {missed} made-up not warned, {noisy} true warned")


if __name__ == "__main__":
    main()
