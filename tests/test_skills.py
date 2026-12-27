"""
The skills match (Step 20 t5): which skills a JD asks for and which a resume shows.
Pure text in, a dict out: no database, no AI.
"""
from app.ai.skills import find_skills, has_skill, match_skills

RESUME = "Backend engineer: Python, FastAPI, PostgreSQL, Redis, AWS S3. Some React and TypeScript."


def test_skills_are_found_by_any_of_their_names_and_in_any_case():
    assert find_skills("postgres, K8S, ReactJS, amazon web services") == {"PostgreSQL", "Kubernetes", "React", "AWS"}


def test_a_skill_is_only_found_as_a_whole_word():
    assert find_skills("JavaScript and Reactive streams") == {"JavaScript"}       # no Java, no React
    assert find_skills("C++ and C# and Node.js") == {"C++", "C#", "Node.js"}


def test_plain_english_words_are_not_skills():
    assert find_skills("Go above and beyond with the rest of the team; express ideas; node of a graph") == set()


def test_a_good_fit_is_strong_and_lists_what_matched_and_what_is_missing():
    jd = "Requirements\nPython, FastAPI, PostgreSQL, Redis and Docker."
    assert match_skills(jd, RESUME) == {"level": "strong", "matched": ["FastAPI", "PostgreSQL", "Python", "Redis"],
                                        "missing": ["Docker"], "wanted": 5, "bonus_matched": [], "bonus_missing": [],
                                        "source": "list"}


def test_the_levels_follow_the_share_of_required_skills():
    assert match_skills("Python, FastAPI, Kotlin, Swift, Dart", RESUME)["level"] == "medium"    # 2 of 5 = 40%
    assert match_skills("Python, Kotlin, Swift, Dart, Flutter", RESUME)["level"] == "weak"      # 1 of 5


def test_nice_to_have_skills_are_a_bonus_not_required():
    jd = "Requirements\nPython, FastAPI and PostgreSQL.\n\nNice to have\nReact, RAG and LLM experience."
    result = match_skills(jd, RESUME)
    assert (result["level"], result["wanted"], result["missing"]) == ("strong", 3, [])
    assert (result["bonus_matched"], result["bonus_missing"]) == (["React"], ["LLM", "RAG"])


def test_a_jd_that_names_too_few_skills_has_no_level():
    result = match_skills("Backend Developer (Python, FastAPI)", RESUME)
    assert (result["level"], result["matched"]) == ("unknown", ["FastAPI", "Python"])


# ---------------------------------------------------------------- Step 21: skills read by the AI
AI_SKILLS = {"required": ["Python", "PostgreSQL", "Spark", "Airflow"], "bonus": ["Kubernetes", "AWS"]}


def test_a_version_right_after_the_name_counts_but_other_letters_dont():
    assert find_skills("HTML5, CSS3, Python3, Vue3, PHP8.2+") == {"HTML", "CSS", "Python", "Vue", "PHP"}
    assert find_skills("JavaScript, HTML5x") == {"JavaScript"}          # no Java, and HTML5x isn't HTML
    assert has_skill("HTML", "Built pages in HTML5") and has_skill("Airflow", "Airflow2 DAGs")


def test_a_skill_the_list_knows_is_found_by_any_name_and_any_other_as_written():
    assert has_skill("PostgreSQL", "used postgres daily") and has_skill("Spark", "Built Spark jobs")
    assert not has_skill("Spark", "sparkling") and not has_skill("Java", "JavaScript only")


def test_the_ais_skills_are_used_when_the_job_has_them():
    resume = "Python, Postgres, Spark and AWS."
    assert match_skills("Python only", resume, AI_SKILLS) == {
        "level": "strong", "matched": ["PostgreSQL", "Python", "Spark"], "missing": ["Airflow"], "wanted": 4,
        "bonus_matched": ["AWS"], "bonus_missing": ["Kubernetes"], "source": "ai"}     # the JD text isn't read again


def test_a_bonus_skill_that_is_also_required_counts_once():
    skills = {"required": ["Python", "Spark", "Airflow"], "bonus": ["Spark"]}
    result = match_skills("", "Python and Spark", skills)
    assert result["wanted"] == 3 and result["bonus_matched"] == [] and result["bonus_missing"] == []


def test_too_few_ai_skills_has_no_level():
    assert match_skills("", "Python", {"required": ["Python", "Spark"], "bonus": []})["level"] == "unknown"


def test_without_ai_skills_the_list_is_the_fallback():
    jd = "Requirements\nPython, FastAPI, PostgreSQL, Redis and Docker."
    assert match_skills(jd, RESUME, None) == match_skills(jd, RESUME)
    assert match_skills(jd, RESUME, None)["source"] == "list"
