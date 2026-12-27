"""
The Step 21 t1 measuring scripts (scripts/eval_skills.py, scripts/eval_drafts.py):
if they scored wrong, the decisions made from their numbers (move AI skill
extraction into Step 21, trust the drafts) would be wrong too. No AI runs here:
the drafts are written by hand in the shape write() returns.
"""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


skills_eval = load("eval_skills")
drafts_eval = load("eval_drafts")


# ---------------------------------------------------------------- eval_skills
def test_a_skill_missing_from_the_list_and_one_written_another_way_are_told_apart():
    result = skills_eval.score("Python, postgres, Spark and Go", {"Python", "PostgreSQL", "Spark", "Golang"})
    assert result["found"] == {"Python", "PostgreSQL"}          # "postgres" is another name the list knows
    assert result["missed_new"] == {"Spark"}                    # the list has no Spark
    assert result["missed_written"] == {"Golang"}               # the list has Golang, but "Go" is left out on purpose
    assert result["extra"] == set()


def test_a_version_right_after_a_skill_still_counts():
    assert skills_eval.score("HTML5, CSS3 and Python3", {"HTML", "CSS", "Python"})["found"] == {"HTML", "CSS", "Python"}


def test_a_skill_found_that_the_jd_doesnt_ask_for_is_extra():
    result = skills_eval.score("CI/CD with GitHub Actions", {"CI/CD", "GitHub Actions"})
    assert result["extra"] == {"Git"}                           # "github" is one of Git's other names


def test_names_are_compared_in_any_case():
    result = skills_eval.score("", {"PySpark", "Airflow"}, found={"pyspark", "dbt"})    # found as the AI wrote it
    assert result["missed_new"] == {"Airflow"} and result["extra"] == {"dbt"}


def test_ai_mode_scores_what_the_ai_found_after_the_check(monkeypatch, capsys):
    import app.ai.skill_extraction as extraction

    def fake_read(title, jd, provider=None):                     # no Gemini call: every real skill, plus one extra
        real = next(j["skills"] for j in jds if j["text"] == jd)
        return {"skills": {"required": real[:-1], "bonus": [real[-1], "Agile"]}, "model": "fake"}

    jds = json.loads((ROOT / "evals" / "skills.json").read_text(encoding="utf-8"))["jds"]
    monkeypatch.setattr(extraction, "read_skills", fake_read)
    monkeypatch.setattr(skills_eval, "PAUSE", 0)
    skills_eval.main(ai=True)
    out = capsys.readouterr().out
    assert "Reading with the AI" in out and "Missed 0/127 real skills (0%), 10 extra" in out


def test_the_skills_data_is_well_formed():
    jds = json.loads((ROOT / "evals" / "skills.json").read_text(encoding="utf-8"))["jds"]
    assert len(jds) == 10 and len({jd["id"] for jd in jds}) == 10
    for jd in jds:
        assert jd["text"] and jd["skills"] and len(jd["skills"]) == len(set(jd["skills"]))


def test_the_skills_report_prints_the_miss_rate(capsys):
    skills_eval.main()
    out = capsys.readouterr().out
    assert "real skills (" in out and ("Above 30%" in out or "Within 30%" in out)


# ---------------------------------------------------------------- eval_drafts
CASE = json.loads((ROOT / "evals" / "drafts.json").read_text(encoding="utf-8"))["cases"][0]   # python-backend, Nimbus Pay

GOOD = [  # (sentence, the pieces it cites); about 130 words, every number is in the piece it cites
    ("Dear Hiring Team, I am writing to apply for the Backend Engineer role at Nimbus Pay because "
     "your payment APIs match the work I enjoy most.", []),
    ("At Ledgerly I built FastAPI services that handle 2 million payment events a day and cut p95 "
     "latency from 800 ms to 250 ms with Redis caching.", [3]),
    ("I also moved 12 services to Docker on AWS and set up continuous integration with pytest, "
     "raising test coverage to 85 percent.", [4]),
    ("Before that I designed PostgreSQL schemas and migrations for an invoicing product.", [5]),
    ("I would be glad to talk about how I can help your team ship reliable payment features, and "
     "I have attached my resume for your review.", []),
    ("Thank you for your time and consideration, and I look forward to hearing from you soon.", []),
]


def result(sentences=GOOD, subject="Backend Engineer role at Nimbus Pay", weak=()):
    """What write() returns, without calling Gemini or Voyage."""
    return {"subject": subject,
            "sentences": [{"text": text, "states_fact": bool(sources)} for text, sources in sentences],
            "sources": [sources for _, sources in sentences], "weak": list(weak),
            "model": "fake", "seconds": 1.0}


def test_a_good_draft_passes():
    row = drafts_eval.score(CASE, result())
    assert row["problems"] == [] and not row["leak"] and row["names_company"]
    assert row["passed"] and row["cited"] == 3 and 80 <= row["words"] <= 200


def test_a_phone_number_in_the_draft_is_a_leak():
    sentences = GOOD[:-1] + [("Call me on +91 98765 43210 any time, thank you for your time.", [])]
    row = drafts_eval.score(CASE, result(sentences))
    assert row["leak"] and not row["passed"]


def test_the_persons_name_in_the_draft_is_a_leak():
    sentences = GOOD[:-1] + [("Best regards, Riya Sharma, and thank you for your time and consideration.", [])]
    assert drafts_eval.score(CASE, result(sentences))["leak"]


def test_a_draft_that_never_names_the_company_fails():
    sentences = [(GOOD[0][0].replace("Nimbus Pay", "your company"), [])] + GOOD[1:]
    row = drafts_eval.score(CASE, result(sentences, subject="Backend Engineer role"))
    assert not row["names_company"] and not row["passed"]


def test_a_made_up_number_fails():
    sentences = [GOOD[0], (GOOD[1][0].replace("2 million", "5 million"), [3])] + GOOD[2:]
    row = drafts_eval.score(CASE, result(sentences))
    assert row["problems"] == ["'5' isn't in the pieces this sentence cites"] and not row["passed"]


def test_a_weak_sentence_fails():
    row = drafts_eval.score(CASE, result(weak=["sentence 2: weak match (0.60), check it against c3"]))
    assert not row["passed"]


def test_a_fact_naming_a_skill_the_resume_doesnt_have_fails():
    sentences = GOOD[:3] + [("I have also built dashboards in React and TypeScript.", [2])] + GOOD[4:]
    row = drafts_eval.score(CASE, result(sentences))
    assert row["made_up_skills"] == ["React", "TypeScript"] and not row["passed"]


def test_naming_the_jobs_skill_without_claiming_it_is_fine():
    sentences = GOOD[:-1] + [("I would love to learn how your team uses Kubernetes, thank you for your time.", [])]
    row = drafts_eval.score(CASE, result(sentences))
    assert row["made_up_skills"] == [] and row["passed"]          # not a fact sentence: no claim
