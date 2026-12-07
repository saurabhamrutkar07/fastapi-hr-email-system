"""
The measuring script (scripts/eval_extract.py): if it scored wrong, every
decision made from its numbers (crop the screenshot, keep prompt v3, use
the 7b model) would be wrong too. No model runs here: the AI is faked.
"""
import importlib.util
import json
import runpy
from pathlib import Path

import pytest

import app.ai.extractor as extractor_module
from app.ai.extraction import check
from app.ai.providers import Reply


def load_script():
    path = Path(__file__).resolve().parent.parent / "scripts" / "eval_extract.py"
    spec = importlib.util.spec_from_file_location("eval_extract", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ev = load_script()

ANSWER = {"company": "Catalyst IT",
          "contacts": [{"name": "Anjali Nagapure", "email": "anjali@catalystinfotechs.com", "phone": "8624914672"}],
          "job": {"title": "IT Recruiter", "location": "Baner, Pune", "experience": "1-2 years"}}


def reply(company="Catalyst IT", contacts=None, job="default"):
    if contacts is None:
        contacts = [{"name": "Anjali Nagapure", "job_title": "TA Executive",
                     "email": "anjali@catalystinfotechs.com", "phone": "+91 86249 14672"}]
    if job == "default":
        job = {"title": "IT Recruiter", "location": "Baner, Pune", "experience": "1–2 Years",
               "skills": [], "description": None}
    extraction, _ = check(json.dumps({"company": company, "contacts": contacts, "job": job}))
    return extraction


def bad(marks):
    return [field for field, _, _, ok in marks["checks"] if not ok]


# ---------------------------------------------------------------- loose matching
@pytest.mark.parametrize("expected, found", [
    ("1-2 years", "1–2 Years"),                  # en dash and capitals
    ("Baner, Pune", "baner pune"),
    ("Skedgroup Innovations Pvt ltd", "Skedgroup Innovations Pvt Ltd"),
    ("Full stack dev", "Full Stack Developer"),  # the answer is part of what was found
    ("Indore (Work From Office)", "Indore"),     # what was found is part of the answer
])
def test_same_ignores_case_spaces_and_dashes(expected, found):
    assert ev.same(expected, found)


@pytest.mark.parametrize("expected, found", [
    ("IT Recruiter", None), ("IT Recruiter", ""), ("Pune", "Mumbai"), (None, "Linkageit"),
])
def test_same_catches_a_wrong_or_missing_value(expected, found):
    assert not ev.same(expected, found)


def test_nothing_expected_and_nothing_found_is_right():
    assert ev.same(None, None) and ev.same(None, "")


# ---------------------------------------------------------------- scoring one sample
def test_a_perfect_reply_scores_every_field():
    marks = ev.score(ANSWER, reply())
    assert len(marks["checks"]) == 7 and bad(marks) == [] and marks["extra"] == []


def test_an_email_off_by_one_letter_is_wrong():
    contacts = [{"name": "Anjali Nagapure", "job_title": None, "email": "anjali@catalystinfotech.com", "phone": None}]
    assert bad(ev.score(ANSWER, reply(contacts=contacts))) == ["Anjali Nagapure: email", "Anjali Nagapure: phone"]


def test_emails_must_match_exactly_not_loosely():
    # Loosely, "...infotechs.co" sits inside "...infotechs.com"; as an address it is wrong
    contacts = [{"name": "Anjali Nagapure", "job_title": None, "email": "anjali@catalystinfotechs.co",
                 "phone": "8624914672"}]
    assert bad(ev.score(ANSWER, reply(contacts=contacts))) == ["Anjali Nagapure: email"]


def test_a_missing_job_costs_all_three_job_fields():
    assert bad(ev.score(ANSWER, reply(job=None))) == ["job title", "job location", "job experience"]


def test_a_made_up_job_is_wrong_when_none_is_expected():
    marks = ev.score({**ANSWER, "job": None}, reply())
    assert marks["checks"][-1] == ("job", None, "IT Recruiter", False)


def test_people_who_are_not_hrs_of_the_post_are_extra():
    contacts = [{"name": "Saurabh Amrut", "job_title": None, "email": None, "phone": None},
                {"name": "Anjali Nagapure", "job_title": None, "email": "anjali@catalystinfotechs.com",
                 "phone": "8624914672"}]
    marks = ev.score(ANSWER, reply(contacts=contacts))
    assert bad(marks) == [] and marks["extra"] == ["Saurabh Amrut"]


def test_the_hr_is_matched_by_email_before_name():
    # A tagged person got Anjali's email: matched by the email, so the name is wrong
    contacts = [{"name": "Darshana Ghangal", "job_title": None, "email": "anjali@catalystinfotechs.com",
                 "phone": "8624914672"}]
    marks = ev.score(ANSWER, reply(contacts=contacts))
    assert bad(marks) == ["Anjali Nagapure: name"] and marks["extra"] == []


def test_an_hr_with_no_name_is_found_by_email():
    answer = {**ANSWER, "contacts": [{"name": None, "email": "pragya@infocusp.com", "phone": None}]}
    contacts = [{"name": None, "job_title": None, "email": "pragya@infocusp.com", "phone": None}]
    assert bad(ev.score(answer, reply(contacts=contacts))) == []


def test_a_missed_hr_costs_all_its_fields():
    assert bad(ev.score(ANSWER, reply(contacts=[]))) == [
        "Anjali Nagapure: name", "Anjali Nagapure: email", "Anjali Nagapure: phone"]


def test_a_post_with_no_hr_scores_only_company_and_job():
    marks = ev.score({**ANSWER, "contacts": []}, reply(contacts=[]))
    assert len(marks["checks"]) == 4 and bad(marks) == []


# ---------------------------------------------------------------- the whole run
class FakeAI:
    def __init__(self, raw):
        self.raw = raw

    def read(self, prompt, request, images, schema):
        return Reply(raw=self.raw, model="fake-model", tokens_in=100, tokens_out=50)


def test_a_run_prints_the_score_and_saves_the_report_next_to_the_samples(tmp_path, monkeypatch, capsys):
    (tmp_path / "post.txt").write_text("We are hiring an IT Recruiter at Catalyst IT ...", encoding="utf-8")
    (tmp_path / "answers.json").write_text(json.dumps({"post": {**ANSWER, "text": "post.txt"}}), encoding="utf-8")
    raw = reply().model_dump_json()
    monkeypatch.setattr(extractor_module, "get_provider", lambda: FakeAI(raw))
    monkeypatch.chdir(tmp_path)

    ev.main(tmp_path)

    out = capsys.readouterr().out
    assert "== post (text)" in out and "Total: 7/7 fields right (100%), 0 extra contacts" in out
    [saved] = tmp_path.glob("eval-*.json")
    report = json.loads(saved.read_text())
    assert (report["model"], report["right"], report["total"]) == ("fake-model", 7, 7)
    assert report["samples"][0]["raw"] == raw


def test_the_total_adds_up_every_sample(tmp_path, monkeypatch, capsys):
    (tmp_path / "a.txt").write_text("post a", encoding="utf-8")
    (tmp_path / "b.txt").write_text("post b", encoding="utf-8")
    answers = {"a": {**ANSWER, "text": "a.txt"}, "b": {**ANSWER, "job": None, "text": "b.txt"}}
    (tmp_path / "answers.json").write_text(json.dumps(answers), encoding="utf-8")
    monkeypatch.setattr(extractor_module, "get_provider", lambda: FakeAI(reply().model_dump_json()))
    monkeypatch.chdir(tmp_path)

    ev.main(tmp_path)

    # a: 7 of 7; b: the job was made up, so 4 of 5
    assert "Total: 11/12 fields right (91%), 0 extra contacts" in capsys.readouterr().out
    [saved] = tmp_path.glob("eval-*.json")
    assert [(s["right"], s["of"]) for s in json.loads(saved.read_text())["samples"]] == [(7, 7), (4, 5)]


def test_the_folder_is_required(monkeypatch):
    monkeypatch.setattr("sys.argv", ["eval_extract.py"])
    with pytest.raises(SystemExit, match="Usage"):
        runpy.run_path(str(Path(__file__).resolve().parent.parent / "scripts" / "eval_extract.py"), run_name="__main__")
