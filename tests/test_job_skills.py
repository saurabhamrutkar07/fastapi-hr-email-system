"""
Job skills read by the AI (Step 21, skill extraction): saved on the job, cleared when
the JD changes so the next run reads it again, and read in the background after a job is
added, edited or approved from an AI Upload. The AI is faked: no Gemini call.
"""
import json

import httpx
import pytest

from app.ai import skill_extraction
from app.ai.providers import Reply
from app.ai.skill_extraction import PROMPT_VERSION, SkillsReply, checked, in_text, read_skills, shown_name
from app.database.database import AsyncSessionLocal
from app.models.models import Job
from app.services import skills_service
from app.services.skills_service import jobs_to_read, read_missing_skills, read_missing_skills_quietly, save_skills
from tests.helpers import headers_for
from tests.test_ai_switch import switch
from tests.test_jobs import JOB, add_job
from tests.test_upload_review import edit, post, submitted

SKILLS = {"required": ["Python", "Spark"], "bonus": ["Kubernetes"]}
TAG = f"fake-model/{PROMPT_VERSION}"      # read by the current prompt: never read again


async def saved(job_id):
    """The job's skills and the model tag that read them, as stored."""
    async with AsyncSessionLocal() as session:
        job = await session.get(Job, job_id)
        return job.skills, job.skills_model


async def set_skills(job_id, skills=SKILLS, model=f"fake/{PROMPT_VERSION}"):
    async with AsyncSessionLocal() as session:
        job = await session.get(Job, job_id)
        job.skills, job.skills_model = skills, model
        await session.commit()


async def test_skills_are_saved_as_json(client, admin):
    job = await add_job(client, admin)
    assert await saved(job["id"]) == (None, None)            # not read yet
    await set_skills(job["id"])
    assert await saved(job["id"]) == (SKILLS, f"fake/{PROMPT_VERSION}")


async def test_editing_the_title_or_jd_clears_the_skills_but_other_edits_keep_them(client, admin):
    job = await add_job(client, admin)
    await set_skills(job["id"])
    url = f"/jobs/{job['id']}"
    await client.put(url, headers=headers_for(admin), json={**JOB, "location": "Pune"})
    assert (await saved(job["id"]))[0] == SKILLS             # location isn't read for skills
    await client.put(url, headers=headers_for(admin), json={**JOB, "location": "Pune",
                                                           "description": "Python, Spark and Airflow."})
    assert await saved(job["id"]) == (None, None)            # the next run reads the new JD


# ---------------------------------------------------------------- E2: reading and checking the skills
JD = "Python, Postgres and Spark (PySpark). Nice to have: Kubernetes. Mail jobs@acme.example.com or call +91 98200 11223."


class FakeProvider:
    """Records what it was sent and answers with the given skills."""
    def __init__(self, required, bonus=()):
        self.answer, self.sent = {"required": list(required), "bonus": list(bonus)}, None

    def read(self, prompt, request, images, schema):
        self.sent = request
        return Reply(raw=json.dumps(self.answer), model="fake-model", tokens_in=1, tokens_out=1)


def test_a_made_up_skill_is_dropped_and_a_known_one_gets_the_lists_name():
    reply = SkillsReply(required=["Python", "postgres", "Spark", "React"], bonus=["Kubernetes", "Python"])
    assert checked(reply, JD) == {"required": ["Python", "PostgreSQL", "Spark"],   # React isn't in the JD
                                  "bonus": ["Kubernetes"]}                          # Python stays required


def test_empty_too_long_and_repeated_skills_are_dropped():
    long = "Python and every framework you can think of"                           # 43 characters: a sentence
    reply = SkillsReply(required=[" ", "Spark", "spark", "SPARK ", long], bonus=[])
    assert checked(reply, "Spark and " + long) == {"required": ["Spark", "Python"], "bonus": []}   # Python: from the list


def test_no_more_than_max_skills_are_kept(monkeypatch):
    monkeypatch.setattr(skill_extraction, "MAX_SKILLS", 2)
    reply = SkillsReply(required=["Python", "Spark"], bonus=["Kubernetes"])
    assert checked(reply, JD) == {"required": ["Python", "Spark"], "bonus": []}


@pytest.mark.parametrize("skill, text, found", [
    ("Java", "JavaScript and TypeScript", False),       # not inside a longer word
    ("C++", "Modern C++ and Rust", True),                # + is part of the skill
    ("ASP.NET Core", "C#, ASP.NET Core Web API", True),
    ("go", "Write services in Go.", True),               # any case: the model saw "Go" in the JD, so it counts
    ("Spark", "sparkling water", False),
])
def test_in_text_is_whole_words_any_case(skill, text, found):
    assert in_text(skill, text) is found


def test_shown_name_uses_the_lists_name_only_for_skills_it_knows():
    assert shown_name("postgres") == "PostgreSQL" and shown_name("k8s") == "Kubernetes"
    assert shown_name("Airflow") == "Airflow"            # not in the list: kept as written


def test_read_skills_scrubs_the_jd_and_tags_the_model():
    provider = FakeProvider(["Python", "Spark", "Snowflake"], ["Kubernetes"])
    result = read_skills("Data Engineer", JD, provider=provider)
    assert result == {"skills": {"required": ["Python", "Spark", "PostgreSQL"],     # Snowflake made up; Postgres from the list
                                 "bonus": ["Kubernetes"]},
                      "model": TAG}
    assert "Data Engineer" in provider.sent and "Spark" in provider.sent
    assert "jobs@acme" not in provider.sent and "98200" not in provider.sent             # HR details stay here


def test_a_skill_written_only_in_the_title_counts():
    provider = FakeProvider(["Go", "gRPC"])
    result = read_skills("Backend Developer (Go)", "gRPC services for video.", provider=provider)
    assert result["skills"]["required"] == ["Golang", "gRPC"]          # "Go" is saved as the list's Golang



# ---------------------------------------------------------------- E5 fix round (prompt v2)

def test_the_list_adds_what_the_ai_left_out_as_required():
    reply = SkillsReply(required=["Python"], bonus=["Kafka"])
    jd = "Build RESTful services in Python with CI/CD and unit tests. Nice to have: Kafka."
    assert checked(reply, jd) == {"required": ["Python", "CI/CD", "REST APIs", "Unit testing"], "bonus": ["Kafka"]}


def test_a_skill_the_ai_put_in_bonus_is_not_added_again_by_the_list():
    reply = SkillsReply(required=["Python", "Spark"], bonus=["kubernetes"])
    assert checked(reply, JD)["bonus"] == ["Kubernetes"] and "Kubernetes" not in checked(reply, JD)["required"]


@pytest.mark.parametrize("skill, name", [
    ("HTML5", "HTML"), ("CSS3", "CSS"), ("Java 11+", "Java"), ("Python 3.12", "Python"), ("Vue 3", "Vue"),
    ("ES6", "JavaScript"), ("S3", "AWS"),            # known other names win before the version is cut
    ("Go", "Golang"), ("go", "Golang"),               # never "go" as written: it is in every English sentence
    ("Web3", "Web3"), ("OpenTelemetry", "OpenTelemetry"),   # not in the list: as written
])
def test_shown_name_cuts_a_version_and_maps_go(skill, name):
    assert shown_name(skill) == name


def test_go_from_the_ai_doesnt_match_the_word_go_in_a_resume():
    from app.ai.skills import match_skills
    skills = checked(SkillsReply(required=["Go", "gRPC", "Kafka"], bonus=[]), "Go, gRPC and Kafka")
    result = match_skills("", "I go the extra mile. gRPC and Kafka.", skills)
    assert result["missing"] == ["Golang"]


# ---------------------------------------------------------------- E3: reading them in the background
READ = {"required": ["FastAPI", "PostgreSQL"], "bonus": []}


@pytest.fixture
def gemini(monkeypatch):
    """A fake read_skills(): records each (title, jd) it was asked; .down = True fails like a busy Gemini."""
    class Fake:
        down = False

    fake = Fake()
    fake.asked = []

    def fake_read(title, jd, provider=None):
        if fake.down:
            raise httpx.HTTPStatusError("429 Too Many Requests", request=httpx.Request("POST", "https://x"),
                                        response=httpx.Response(429))
        fake.asked.append((title, jd))
        return {"skills": READ, "model": TAG}

    monkeypatch.setattr(skills_service, "read_skills", fake_read)
    return fake


async def test_jobs_to_read_skips_rejected_jobs_jobs_without_a_jd_and_jobs_read_by_this_prompt(client, user, admin):
    todo = await add_job(client, admin)
    old_prompt = await add_job(client, admin, title="Data Engineer")
    current = await add_job(client, admin, title="QA Engineer")
    await add_job(client, admin, title="Office Manager", description="")
    rejected = await add_job(client, user, title="Java Developer")
    await client.post(f"/jobs/{rejected['id']}/reject", headers=headers_for(admin), json={"reason": "Duplicate post"})
    await set_skills(old_prompt["id"], model="fake-model/skills-v0")     # an older prompt
    await set_skills(current["id"], model=TAG)
    async with AsyncSessionLocal() as db:
        found = await jobs_to_read(db)
    assert [j["job_id"] for j in found] == [todo["id"], old_prompt["id"]]


async def test_read_missing_skills_saves_them_and_a_second_run_has_nothing_to_do(client, admin, gemini):
    await switch(client, admin, False)                       # so adding the job doesn't read it already
    job = await add_job(client, admin)
    await switch(client, admin, True)
    async with AsyncSessionLocal() as db:
        assert await read_missing_skills(db) == 1
        assert await read_missing_skills(db) == 0
    assert await saved(job["id"]) == (READ, TAG)
    assert gemini.asked == [("Python Developer", "FastAPI, PostgreSQL")]   # one call, title and JD


async def test_skills_read_from_an_old_jd_are_not_saved():
    async with AsyncSessionLocal() as db:
        assert await save_skills(db, [{"job_id": 999999, "title": "x", "jd": "y", "skills": READ, "model": "m"}]) == 0


async def test_skills_read_before_an_edit_are_not_saved(client, admin):
    job = await add_job(client, admin)
    item = {"job_id": job["id"], "title": JOB["title"], "jd": "an older JD", "skills": READ, "model": "m"}
    async with AsyncSessionLocal() as db:
        assert await save_skills(db, [item]) == 0
    assert await saved(job["id"]) == (None, None)


async def test_a_busy_gemini_raises_but_keeps_the_jobs_read_before(client, admin, monkeypatch):
    await switch(client, admin, False)
    first = await add_job(client, admin)
    second = await add_job(client, admin, title="Senior Python Developer")
    await switch(client, admin, True)
    calls = []

    def fails_second_time(title, jd, provider=None):
        calls.append(title)
        if len(calls) == 2:
            raise httpx.ConnectError("down")
        return {"skills": READ, "model": TAG}

    monkeypatch.setattr(skills_service, "read_skills", fails_second_time)
    async with AsyncSessionLocal() as db:
        with pytest.raises(httpx.ConnectError):
            await read_missing_skills(db)
    assert (await saved(first["id"]))[0] == READ and await saved(second["id"]) == (None, None)


async def test_the_quiet_version_logs_and_the_next_run_catches_up(client, admin, gemini):
    gemini.down = True
    job = await add_job(client, admin)                       # the request still succeeds (201)
    await read_missing_skills_quietly()                      # no exception either
    assert await saved(job["id"]) == (None, None)
    gemini.down = False
    await read_missing_skills_quietly()
    assert (await saved(job["id"]))[0] == READ


async def test_with_the_ai_switched_off_nothing_is_read(client, admin, gemini):
    await switch(client, admin, False)
    job = await add_job(client, admin)
    await read_missing_skills_quietly()
    assert gemini.asked == [] and await saved(job["id"]) == (None, None)


async def test_with_gemini_off_adding_a_job_still_works_and_skills_stay_empty(client, admin):
    job = await add_job(client, admin)                       # no gemini fixture: the conftest fake is "off"
    assert await saved(job["id"]) == (None, None)


# ---------------------------------------------------------------- what starts it

async def test_adding_a_job_reads_its_skills_after_the_response(client, admin, gemini):
    job = await add_job(client, admin)
    assert (await saved(job["id"]))[0] == READ


async def test_editing_the_jd_reads_the_skills_again(client, admin, gemini):
    job = await add_job(client, admin)
    gemini.asked.clear()
    r = await client.put(f"/jobs/{job['id']}", headers=headers_for(admin), json={**JOB, "description": "Django, Redis"})
    assert r.status_code == 200, r.text
    assert gemini.asked == [("Python Developer", "Django, Redis")]
    assert (await saved(job["id"]))[0] == READ


async def test_approving_an_ai_upload_reads_the_new_jobs_skills(client, user, admin, gemini):
    upload = await submitted(client, user, edit(job={"title": "Python Developer", "location": "Pune",
                                                     "experience": "2-4 years", "skills": ["Python"],
                                                     "description": "Build APIs."}))
    r = await post(client, admin, upload, "approve")
    assert r.status_code == 200, r.text
    assert (await saved(r.json()["job_id"]))[0] == READ


# ---------------------------------------------------------------- the backfill CLI

async def test_the_backfill_runs_rounds_until_nothing_is_left(client, admin, gemini, monkeypatch, capsys):
    from app.cli import skills as cli
    await switch(client, admin, False)
    for title in ("Python Developer", "Data Engineer", "QA Engineer"):
        await add_job(client, admin, title=title)
    monkeypatch.setattr(cli, "ROUND", 2)
    assert await cli.backfill(pause=0) == 3                  # rounds of 2 + 1, then an empty one
    assert len(gemini.asked) == 3 and "Done: skills read for 3 job(s)." in capsys.readouterr().out


async def test_the_backfill_stops_politely_when_gemini_says_no(client, admin, gemini, capsys):
    from app.cli import skills as cli
    gemini.down = True
    await add_job(client, admin)
    assert await cli.backfill(pause=0) == 0
    assert "Run it again later" in capsys.readouterr().out
