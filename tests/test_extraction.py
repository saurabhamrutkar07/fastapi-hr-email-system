"""
The AI extractor's checks (app/ai/extraction.py) and the try script.

No model runs here: each test hands check() the kind of JSON a small model
writes, good and bad, and checks what comes out. The try script test swaps
the call to Ollama for a fake and checks what would be sent and saved.
"""
import base64
import importlib.util
import json
import runpy
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.ai.extraction import PROMPT, PROMPT_VERSION, Contact, Extraction, check


def reply(company="Orbit Analytics", contacts=None, job="default"):
    """A model reply as JSON text; every key is there, like the schema demands."""
    if contacts is None:
        contacts = [person()]
    if job == "default":
        job = {"title": "Python Backend Developer", "location": "Pune (Hybrid)",
               "experience": "2-4 years", "skills": ["Python", "FastAPI"], "description": "We're hiring!"}
    return json.dumps({"company": company, "contacts": contacts, "job": job})


def person(name="Rahul Mehta", job_title="HR Business Partner", email="rahul@example.org", phone=None):
    return {"name": name, "job_title": job_title, "email": email, "phone": phone}


def one_contact(**fields):
    result, warnings = check(reply(contacts=[person(**fields)]))
    return result.contacts[0] if result.contacts else None, warnings


# ---------------------------------------------------------------- the schema sent to the model
def test_schema_makes_every_field_required_but_lets_values_be_null():
    schema = Extraction.model_json_schema()
    contact, job = schema["$defs"]["Contact"], schema["$defs"]["Job"]

    # Required: the model must write every key, it can't quietly leave one out
    assert set(schema["required"]) == {"company", "contacts", "job"}
    assert set(contact["required"]) == {"name", "job_title", "email", "phone"}
    assert set(job["required"]) == {"title", "location", "experience", "skills", "description"}

    # Nullable: "not shown" is written as null
    for field in ["name", "job_title", "email", "phone"]:
        assert {"type": "null"} in contact["properties"][field]["anyOf"]
    # Lists are always lists: [] when empty, never null
    assert schema["properties"]["contacts"]["type"] == "array"
    assert job["properties"]["skills"]["type"] == "array"
    assert job["properties"]["skills"]["items"] == {"type": "string"}


def test_every_field_tells_the_model_what_to_write():
    schema = Extraction.model_json_schema()
    for part in [schema, *schema["$defs"].values()]:
        for name, field in part["properties"].items():
            assert field.get("description"), f"{name} has no description"
    assert "null for a visiting card" in schema["properties"]["job"]["description"]


def test_prompt_has_its_version_and_spaces_between_sentences():
    assert PROMPT_VERSION == "extract-v2"
    assert "card is not a job opening" in PROMPT
    # Strings side by side are glued together; a missing space would read "written.If"
    assert ".I" not in PROMPT and ".A" not in PROMPT


# ---------------------------------------------------------------- good replies
def test_a_clean_job_post_passes_unchanged():
    result, warnings = check(reply())
    assert warnings == []
    assert result.company == "Orbit Analytics"
    assert result.contacts == [Contact(**person())]
    assert result.job.title == "Python Backend Developer"
    assert result.job.skills == ["Python", "FastAPI"]


def test_a_visiting_card_has_no_job_and_a_post_may_have_no_contacts():
    card, warnings = check(reply(job=None))
    assert card.job is None and warnings == []
    post, warnings = check(reply(contacts=[]))
    assert post.contacts == [] and warnings == []


def test_several_hrs_on_one_post_are_all_kept():
    result, _ = check(reply(contacts=[person(), person(name="Priya Nair", email="priya@example.com")]))
    assert [c.name for c in result.contacts] == ["Rahul Mehta", "Priya Nair"]


# ---------------------------------------------------------------- empty words and spaces
@pytest.mark.parametrize("empty", ["", "   ", "null", "NULL", "None", "N/A", "n/a", "NA", "-", "Not mentioned", " not available "])
def test_words_for_missing_become_null(empty):
    result, warnings = check(reply(company=empty))
    assert result.company is None
    assert warnings == []           # not a fix, the model just said "nothing here"


def test_text_is_trimmed():
    contact, _ = one_contact(name="  Rahul Mehta \n", job_title=" HR ")
    assert contact.name == "Rahul Mehta" and contact.job_title == "HR"


def test_a_real_word_that_contains_an_empty_word_stays():
    result, _ = check(reply(company="NAVA Infotech"))      # starts with "na", is not "na"
    assert result.company == "NAVA Infotech"


# ---------------------------------------------------------------- emails
def test_email_is_saved_in_lowercase_like_the_rest_of_the_app():
    contact, warnings = one_contact(email="  Priya.Nair@Example.COM ")
    assert contact.email == "priya.nair@example.com" and warnings == []


@pytest.mark.parametrize("bad", ["priya@zoho", "priya.zoho.com", "priya@", "@zoho.com", "priya nair@zoho.com", "not shown on card"])
def test_a_bad_email_is_removed_and_the_warning_shows_what_the_model_wrote(bad):
    contact, warnings = one_contact(name="Priya", email=bad)
    assert contact.email is None
    assert contact.name == "Priya"                # the rest of the contact is kept
    assert warnings == [f"email {bad.strip()!r} doesn't look valid, removed"]


# ---------------------------------------------------------------- phones
@pytest.mark.parametrize("written", [
    "9876543210", "98765 43210", "98765-43210", "(98765) 43210",
    "+91 98765 43210", "+91-9876543210", "+919876543210", "919876543210",
    "09876543210", "Ph: +91 98765 43210",
])
def test_indian_numbers_become_10_digits(written):
    contact, warnings = one_contact(phone=written)
    assert contact.phone == "9876543210" and warnings == []


@pytest.mark.parametrize("bad", [
    "12345",                 # too short
    "98765432101",           # 11 digits, no 0 in front
    "+1 415 555 0123",       # US
    "+44 20 7946 0958",      # UK
    "9876543210 / 9123456789",   # two numbers in one field
    "call me",               # no digits
])
def test_other_numbers_are_removed_and_the_warning_shows_them(bad):
    contact, warnings = one_contact(phone=bad)
    assert contact.phone is None
    assert warnings == [f"phone {bad!r} is not a 10-digit number, removed"]


# ---------------------------------------------------------------- empty parts are dropped
def test_a_contact_left_with_nothing_is_dropped_with_a_warning():
    # Bad email and bad phone are removed, no name: nothing is left of this contact
    result, warnings = check(reply(contacts=[person(), person(name=None, job_title=None, email="x@y", phone="123")]))
    assert [c.name for c in result.contacts] == ["Rahul Mehta"]
    assert warnings[-1] == "1 empty contact(s) removed"
    assert len(warnings) == 3                     # the email, the phone, the dropped contact


def test_a_contact_with_only_one_detail_is_kept():
    for only in [{"email": None, "phone": None}, {"name": None, "phone": None}, {"name": None, "email": None, "phone": "9876543210"}]:
        result, warnings = check(reply(contacts=[person(**only)]))
        assert len(result.contacts) == 1 and warnings == []


def test_a_job_with_no_title_and_no_description_is_dropped():
    empty_job = {"title": "N/A", "location": "Pune", "experience": None, "skills": [], "description": ""}
    result, warnings = check(reply(job=empty_job))
    assert result.job is None
    assert warnings == ["job had no title or description, removed"]


def test_a_job_with_a_title_or_a_description_is_kept():
    for job in [{"title": "QA Engineer", "description": None}, {"title": None, "description": "Hiring testers"}]:
        result, warnings = check(reply(job={"location": None, "experience": None, "skills": [], **job}))
        assert result.job is not None and warnings == []


# ---------------------------------------------------------------- wrong shape
@pytest.mark.parametrize("broken", [
    "not json at all",
    '{"company": "Zoho", "contacts": []}',                                   # job key missing
    reply(contacts=[{"name": "Rahul", "job_title": None, "email": None}]),   # phone key missing
    reply(contacts=person()),                                                # one contact as an object, not a list
    reply(job={"title": "QA", "location": None, "experience": None, "skills": None, "description": None}),  # skills null
    reply(job={"title": "QA", "location": None, "experience": None, "skills": "Python, SQL", "description": None}),
])
def test_a_reply_in_the_wrong_shape_is_refused(broken):
    with pytest.raises(ValidationError):
        check(broken)


def test_warnings_from_one_reply_do_not_carry_into_the_next():
    _, first = check(reply(contacts=[person(email="bad@")]))
    _, second = check(reply())
    assert len(first) == 1 and second == []


def test_validating_without_a_warnings_list_still_cleans():
    # Code that validates directly (no context) gets the clean value, just no warnings
    contact = Contact.model_validate(person(email="bad@", phone="+91 98765 43210"))
    assert contact.email is None and contact.phone == "9876543210"


# ---------------------------------------------------------------- the try script
def load_try_script():
    path = Path(__file__).resolve().parent.parent / "scripts" / "try_extract.py"
    spec = importlib.util.spec_from_file_location("try_extract", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_try_script_sends_the_schema_and_saves_the_raw_reply(tmp_path, monkeypatch, capsys):
    script = load_try_script()
    image = tmp_path / "card.png"
    image.write_bytes(b"\x89PNG fake image")
    model_reply = reply(job=None, contacts=[person(phone="+91 98765 43210", email="Bad@")])
    sent = {}

    class FakeResponse:
        def json(self):
            return {"response": model_reply, "prompt_eval_count": 1125, "eval_count": 88}

    def fake_post(url, json, timeout):
        sent.update(url=url, body=json, timeout=timeout)
        return FakeResponse()

    monkeypatch.setattr(script.httpx, "post", fake_post)
    monkeypatch.chdir(tmp_path)
    script.main([str(image)])

    # What goes to Ollama: misspelled keys would be ignored by Ollama without an error
    body = sent["body"]
    assert sent["url"] == "http://localhost:11434/api/generate"
    assert sent["timeout"] >= 300                      # a laptop needs 1-2 minutes per image
    assert body["model"] == "qwen2.5vl:3b"
    assert body["system"] == PROMPT
    assert body["format"] == Extraction.model_json_schema()
    assert body["options"] == {"temperature": 0, "seed": 42}
    assert body["stream"] is False
    assert body["images"] == [base64.b64encode(b"\x89PNG fake image").decode()]
    assert body["prompt"] == "Here are 1 screenshot(s) of the same card or post."

    # What is printed: the cleaned result and the warning
    out = capsys.readouterr().out
    assert '"phone": "9876543210"' in out and "doesn't look valid" in out and "1125 tokens in, 88 out" in out

    # What is saved: the raw reply, untouched, with the model and prompt version
    [saved] = (tmp_path / "ai-runs").glob("*.json")
    record = json.loads(saved.read_text())
    assert record["raw"] == model_reply
    assert record["model"] == "qwen2.5vl:3b" and record["prompt_version"] == PROMPT_VERSION
    assert record["images"] == [str(image)]
    assert record["warnings"] == ["email 'Bad@' doesn't look valid, removed"]


def test_try_script_needs_at_least_one_image(monkeypatch):
    script_path = Path(__file__).resolve().parent.parent / "scripts" / "try_extract.py"
    monkeypatch.setattr("sys.argv", ["try_extract.py"])
    with pytest.raises(SystemExit) as stop:
        runpy.run_path(str(script_path), run_name="__main__")
    assert "Usage" in str(stop.value)
