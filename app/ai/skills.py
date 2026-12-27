"""
Which skills a job asks for and which of them a resume shows (Step 20 t5).

The match score is built from skills, not from vectors: in t5a the vector score
put a Python backend job at 0.815 and an Android job (no Android on the resume)
at 0.736, so a bad fit looked like 74%. Skills are honest and explainable:
"4 of 5: Python, FastAPI, Docker, AWS; missing Kubernetes".

Plain matching, no AI: the same text always gives the same answer, and it runs
on the server. Since Step 21 the AI reads each job's skills once (skill_extraction.py);
this list is then the fallback, and gives known skills their other names.
A skill is found only as a whole word, so "Java" is not found in "JavaScript"
and "React" is not found in "Reactive".
"""

import re

from app.ai.chunking import sections

# The skill as shown -> the other ways people write it (all matched without caring about case).
# No plain English words as names: "Go", "rest", "express", "node" would match "go above", "the rest"...
SKILLS = {
    # languages
    "Python": [], "Java": [], "JavaScript": ["js", "es6"], "TypeScript": ["ts"], "Kotlin": [],
    "Swift": [], "C++": ["cpp"], "C#": ["csharp", ".net"], "Golang": ["go lang"], "Ruby": [], "PHP": [],
    "SQL": [], "Dart": [],
    # backend
    "FastAPI": [], "Django": [], "Flask": [], "Spring Boot": [], "Node.js": ["nodejs"],
    "Express.js": ["expressjs"], "REST APIs": ["rest api", "rest apis", "restful"], "GraphQL": [],
    "Microservices": ["microservice"], "asyncio": ["async python", "asynchronous programming"],
    "Celery": [], "Kafka": [], "RabbitMQ": [],
    # data
    "PostgreSQL": ["postgres"], "MySQL": [], "MongoDB": ["mongo"], "Redis": [], "SQLAlchemy": [],
    "Alembic": [], "Elasticsearch": [],
    # frontend
    "React": ["react.js", "reactjs"], "Next.js": ["nextjs"], "Angular": [], "Vue": ["vue.js"],
    "HTML": [], "CSS": [], "Tailwind CSS": ["tailwind"], "Redux": [],
    # mobile
    "Android": ["android sdk"], "Jetpack Compose": [], "iOS": [], "Flutter": [], "React Native": [],
    # cloud and tools
    "AWS": ["amazon web services", "ec2", "s3"], "GCP": ["google cloud"], "Azure": [],
    "Docker": [], "Kubernetes": ["k8s"], "Terraform": [], "Linux": [], "Git": ["github", "gitlab"],
    "GitHub Actions": [], "CI/CD": ["ci", "continuous integration"], "Nginx": [],
    # practices and AI
    "pytest": [], "Unit testing": ["unit tests", "unit testing"], "JWT": [], "OAuth": [],
    "LLM": ["llms", "large language models"], "RAG": [], "Embeddings": ["embedding", "vector search"],
    "Machine Learning": ["ml"],
}


# Where a skill's name ends: a version written right after it still counts ("HTML5", "CSS3",
# "Python3", "Vue3", "PHP8.2+": E5, the check dropped HTML for "HTML5"), any other letter or
# digit doesn't ("Java" is not in "JavaScript", "Spark" is not in "Sparkling").
END = r"(?:\d+(?:\.\d+)*\+?)?(?![\w+#])"


def pattern(name: str) -> re.Pattern:
    """A whole-word match for a skill and its other names: not inside a longer word ("Java" in "JavaScript")."""
    names = sorted([name, *SKILLS[name]], key=len, reverse=True)      # longest first: "react native" before "react"
    words = "|".join(re.escape(n) for n in names)
    return re.compile(rf"(?<![\w+#.])(?:{words}){END}", re.IGNORECASE)


PATTERNS = {name: pattern(name) for name in SKILLS}                   # built once, when the module loads
MIN_JD_SKILLS = 3                   # fewer = the JD says too little to score ("Backend Developer, FastAPI")
STRONG, MEDIUM = 0.7, 0.4           # share of the JD's required skills the resume shows
# JD sections whose skills are a bonus, not required (t5b: "Nice to have: RAG, LLM" pulled a good fit down to medium)
OPTIONAL = {"Nice to have", "Good to have", "Bonus", "Bonus points", "Preferred qualifications"}


def find_skills(text: str) -> set[str]:
    """The skills named in a text, by their shown names."""
    return {name for name, regex in PATTERNS.items() if regex.search(text)}


def in_text(skill: str, text: str) -> bool:
    """The skill is written in the text as whole words, any case, maybe with a version: "HTML" is in "HTML5", "Java" is not in "JavaScript"."""
    return re.search(rf"(?<![\w+#.]){re.escape(skill)}{END}", text, re.IGNORECASE) is not None


def has_skill(name: str, resume: str) -> bool:
    """
    Does the resume show this skill? One the list knows is found under any of its names
    ("PostgreSQL" also as "postgres"); any other (Spark, Jenkins, from the AI) as written.
    """
    if name in PATTERNS:
        return PATTERNS[name].search(resume) is not None
    return in_text(name, resume)


def match_skills(jd: str, resume: str, skills: dict | None = None) -> dict:
    """
    How well a resume fits a job, from skills. The level counts only the JD's
    required skills; "Nice to have" ones are listed as a bonus.
    skills: the job's skills read by the AI ({"required": [...], "bonus": [...]},
    Step 21). Without them (not read yet, AI off) the plain list finds them in the JD.
    "unknown" when the JD names fewer than MIN_JD_SKILLS required skills.
    Known limit: "FastAPI or Django" counts both, so one of them shows as missing.
    """
    if skills:
        wanted, bonus, source = set(skills["required"]), set(skills["bonus"]), "ai"
    else:
        parts = sections(jd.replace("\r\n", "\n"))
        wanted = find_skills("\n".join(body for heading, body in parts if heading not in OPTIONAL))
        bonus = find_skills("\n".join(body for heading, body in parts if heading in OPTIONAL))
        source = "list"
    bonus -= wanted
    matched = sorted(s for s in wanted if has_skill(s, resume))
    missing = sorted(wanted - set(matched))
    bonus_matched = sorted(s for s in bonus if has_skill(s, resume))

    if len(wanted) < MIN_JD_SKILLS:
        level = "unknown"
    else:
        share = len(matched) / len(wanted)
        level = "strong" if share >= STRONG else "medium" if share >= MEDIUM else "weak"
    return {"level": level, "matched": matched, "missing": missing, "wanted": len(wanted),
            "bonus_matched": bonus_matched, "bonus_missing": sorted(bonus - set(bonus_matched)),
            "source": source}
