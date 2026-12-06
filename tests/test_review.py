"""
Reviewing the AI's contacts and saving them through ColdReach's API:
app/ai/review.py, app/ai/api_client.py and scripts/review_extract.py.

No model, backend or password is needed: the AI is a fake provider, the
API is httpx's MockTransport or a fake class, and the keyboard is a list
of typed answers.
"""
import importlib.util
import json
from pathlib import Path

import httpx
import pytest

import app.ai.extractor as extractor_module
from app.ai.api_client import LIVE_URL, LOCAL_URL, APIError, ColdReachAPI, reason
from app.ai.extraction import check
from app.ai.providers import Reply
from app.ai.review import FIELDS, Draft, drafts, edit

PRIYA = {"name": "Priya Nair", "job_title": "Talent Acquisition Manager",
         "email": "priya.nair@example.com", "phone": "+91 98765 43210"}


def extraction(*contacts, company="Sunrise Softlabs", job=None):
    result, _ = check(json.dumps({"company": company, "contacts": list(contacts), "job": job}))
    return result


def draft(**fields):
    return Draft(**{"name": "Priya Nair", "email": "priya.nair@example.com", "title": "TA Manager",
                    "company": "Sunrise Softlabs", "phone": "9876543210", **fields})


# ---------------------------------------------------------------- drafts from the AI's result
def test_each_contact_becomes_a_draft_with_the_company_of_the_post():
    rahul = {"name": "Rahul Mehta", "job_title": None, "email": "rahul@example.org", "phone": None}
    first, second = drafts(extraction(PRIYA, rahul))
    assert first == Draft(name="Priya Nair", email="priya.nair@example.com", title="Talent Acquisition Manager",
                          company="Sunrise Softlabs", phone="9876543210")
    assert second.name == "Rahul Mehta" and second.company == "Sunrise Softlabs"


def test_no_contacts_means_no_drafts():
    assert drafts(extraction()) == []


def test_a_complete_draft_has_no_problems():
    assert draft().problems() == []


@pytest.mark.parametrize("fields, problems", [
    ({"email": None}, ["no email (the app needs one)"]),
    ({"name": None}, ["no name (the app needs one)"]),
    ({"name": "P"}, ["no name (the app needs one)"]),              # the API wants at least 2 letters
    ({"name": None, "email": None}, ["no name (the app needs one)", "no email (the app needs one)"]),
])
def test_what_the_app_would_refuse_is_named_before_saving(fields, problems):
    assert draft(**fields).problems() == problems


def test_the_payload_uses_the_apis_names_and_leaves_out_empty_fields():
    assert draft().payload() == {"name": "Priya Nair", "email": "priya.nair@example.com", "title": "TA Manager",
                                 "company_name": "Sunrise Softlabs", "contact_number": "9876543210"}
    assert draft(title=None, phone=None, company=None).payload() == {"name": "Priya Nair", "email": "priya.nair@example.com"}


def test_every_field_the_reviewer_can_edit_has_an_api_name():
    assert FIELDS == {"name": "name", "email": "email", "title": "title", "company": "company_name", "phone": "contact_number"}


# ---------------------------------------------------------------- edits get the same cleaning as the AI's answer
def test_an_edited_email_is_checked_and_lowercased():
    d = draft(email=None)
    assert edit(d, "email", "  Priya.Nair@Example.COM ") == []
    assert d.email == "priya.nair@example.com"


def test_a_bad_edited_email_is_refused_with_a_warning():
    d = draft()
    assert edit(d, "email", "priya@zoho") == ["email 'priya@zoho' doesn't look valid, removed"]
    assert d.email is None and d.problems() == ["no email (the app needs one)"]


def test_an_edited_phone_becomes_10_digits_or_is_removed():
    d = draft(phone=None)
    assert edit(d, "phone", "+91 91234-56780") == [] and d.phone == "9123456780"
    assert edit(d, "phone", "+1 415 555 0123") == ["phone '+1 415 555 0123' is not a 10-digit number, removed"]
    assert d.phone is None


def test_editing_one_field_keeps_the_others():
    d = draft()
    edit(d, "title", "Recruiter")
    assert d == draft(title="Recruiter")


@pytest.mark.parametrize("empty", ["", "  ", "N/A", "none"])
def test_an_empty_edit_clears_the_field(empty):
    d = draft()
    edit(d, "title", empty)
    assert d.title is None


def test_the_company_is_trimmed_and_can_be_cleared():
    d = draft()
    edit(d, "company", "  SUNRISE SOFTLABS ")
    assert d.company == "SUNRISE SOFTLABS"
    edit(d, "company", "   ")
    assert d.company is None


def test_an_unknown_field_is_refused():
    with pytest.raises(ValueError, match="Choose one of: name, email, title, company, phone"):
        edit(draft(), "mobile", "9876543210")


# ---------------------------------------------------------------- the API client
def test_the_two_addresses():
    assert LOCAL_URL == "http://localhost:8000"
    assert LIVE_URL == "https://saurabhamrutkar.com/api"     # one wrong letter would send the password elsewhere


def fake_backend(handler):
    """A ColdReachAPI whose requests go to `handler` instead of the network."""
    return ColdReachAPI(LOCAL_URL, client=httpx.Client(base_url=LOCAL_URL, transport=httpx.MockTransport(handler)))


def test_login_keeps_the_token_and_returns_who_signed_in():
    seen = []

    def backend(request):
        seen.append((request.method, request.url.path, request.headers.get("authorization"), request.content))
        if request.url.path == "/auth/login":
            return httpx.Response(200, json={"access_token": "tok-123", "token_type": "bearer"})
        return httpx.Response(200, json={"name": "Saurabh", "role": "admin"})

    api = fake_backend(backend)
    assert api.login("me@example.com", "secret-pass") == {"name": "Saurabh", "role": "admin"}
    (method, path, auth, body), (me_method, me_path, me_auth, _) = seen
    assert (method, path, auth) == ("POST", "/auth/login", None)
    assert json.loads(body) == {"email": "me@example.com", "password": "secret-pass"}
    assert (me_method, me_path, me_auth) == ("GET", "/users/me", "Bearer tok-123")


def test_login_never_prints_the_password(capsys):
    api = fake_backend(lambda request: httpx.Response(200, json={"access_token": "tok", "name": "S", "role": "admin"}))
    api.login("me@example.com", "secret-pass")
    out = capsys.readouterr()
    assert "secret-pass" not in out.out + out.err


def test_a_wrong_password_says_login_failed():
    api = fake_backend(lambda request: httpx.Response(401, json={"detail": "Invalid email or password."}))
    with pytest.raises(APIError, match="^Login failed: Invalid email or password.$"):
        api.login("me@example.com", "wrong-pass")
    assert "authorization" not in api.client.headers


def test_add_contact_posts_the_payload_and_returns_the_reply():
    sent = []

    def backend(request):
        sent.append((request.method, request.url.path, json.loads(request.content)))
        return httpx.Response(201, json={"contact_id": 139, "merged": True})

    assert fake_backend(backend).add_contact({"name": "Priya Nair"}) == {"contact_id": 139, "merged": True}
    assert sent == [("POST", "/hr-contacts/v2/add", {"name": "Priya Nair"})]


@pytest.mark.parametrize("status, body, message", [
    (403, {"detail": "Not authenticated"}, "Not authenticated"),
    (422, {"detail": [{"loc": ["body", "email"], "msg": "value is not a valid email address"}]},
     "email: value is not a valid email address"),
    (422, {"detail": [{"loc": ["body"], "msg": "Field required"}]}, "Field required"),
    (429, {"detail": "Rate limit exceeded"}, "Too many tries. Wait a minute and try again."),
    (502, None, "HTTP 502"),                                   # an HTML error page from nginx, not JSON
])
def test_errors_come_back_in_plain_words(status, body, message):
    def backend(request):
        if body is None:
            return httpx.Response(status, text="<html>Bad Gateway</html>")
        return httpx.Response(status, json=body)

    with pytest.raises(APIError) as error:
        fake_backend(backend).add_contact({})
    assert str(error.value) == message


def test_a_backend_that_is_not_running_is_explained():
    def backend(request):
        raise httpx.ConnectError("connection refused")

    with pytest.raises(APIError, match="Can't reach http://localhost:8000. Is the backend"):
        fake_backend(backend).add_contact({})


def test_reason_handles_an_empty_detail():
    assert reason(httpx.Response(400, json={"detail": None})) == "HTTP 400"


def test_a_slash_at_the_end_of_the_address_is_fine():
    assert ColdReachAPI("https://saurabhamrutkar.com/api/").base_url == LIVE_URL


# ---------------------------------------------------------------- the review script
def load_script():
    path = Path(__file__).resolve().parent.parent / "scripts" / "review_extract.py"
    spec = importlib.util.spec_from_file_location("review_extract", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeAI:
    def __init__(self, contacts, job=None):
        self.raw = json.dumps({"company": "Sunrise Softlabs", "contacts": contacts, "job": job})

    def read(self, prompt, request, images, schema):
        return Reply(raw=self.raw, model="fake-model", tokens_in=100, tokens_out=50)


class FakeAPI:
    """Records what the script does with the API; set `refuse` to make a contact fail."""
    made = []

    def __init__(self, url):
        self.url, self.logins, self.added, self.refuse = url, [], [], set()
        FakeAPI.made.append(self)

    def login(self, email, password):
        if password == "wrong":
            raise APIError("Login failed: Invalid email or password.")
        self.logins.append((email, password))
        return {"name": "Saurabh", "role": "admin"}

    def add_contact(self, payload):
        if payload["name"] in self.refuse:
            raise APIError("email: value is not a valid email address")
        self.added.append(payload)
        return {"contact_id": 139, "merged": payload["name"] == "Rahul Mehta"}


def keyboard(*answers):
    """Typed answers, in order; fails if the script asks more than expected."""
    left = list(answers)
    ASKED.clear()

    def ask(question):
        ASKED.append(question)
        assert left, f"the script asked one question too many: {question!r}"
        return left.pop(0)
    ask.left = left
    return ask


ASKED = []      # every question the script asked in the last run


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)                       # ai-runs/ is made here
    FakeAPI.made = []
    script = load_script()

    def run_script(contacts, answers, argv=("--text", "Priya Nair, priya.nair@example.com"), job=None,
                   password="secret-pass"):
        monkeypatch.setattr(extractor_module, "get_provider", lambda: FakeAI(contacts, job))
        ask = keyboard(*answers)
        script.main(list(argv), ask=ask, secret=lambda question: password, api_class=FakeAPI)
        assert ask.left == [], f"answers not used: {ask.left}"
        return FakeAPI.made[0] if FakeAPI.made else None
    return run_script


def test_save_signs_in_once_and_adds_the_contact(run, capsys):
    api = run([PRIYA], ["s", "me@example.com"])
    assert api.url == LOCAL_URL
    assert not any("LIVE" in question for question in ASKED)      # local needs no "yes"
    assert api.logins == [("me@example.com", "secret-pass")]
    assert api.added == [{"name": "Priya Nair", "email": "priya.nair@example.com",
                          "title": "Talent Acquisition Manager", "company_name": "Sunrise Softlabs",
                          "contact_number": "9876543210"}]
    out = capsys.readouterr().out
    assert "Signed in as Saurabh (admin)" in out and "+ Priya Nair: added" in out
    assert "Saved 1 of 1 to http://localhost:8000" in out
    assert "secret-pass" not in out                    # the password is never printed


def test_an_edit_is_what_gets_saved(run):
    api = run([PRIYA], ["e", "title", "Recruiter", "e", "phone", "", "s", "me@example.com"])
    assert api.added[0]["title"] == "Recruiter"
    assert "contact_number" not in api.added[0]


def test_skipping_everything_never_asks_for_the_password(run, capsys):
    assert run([PRIYA], ["k"]) is None                 # no API object was even made
    assert "Nothing to save." in capsys.readouterr().out


def test_a_contact_with_a_problem_cannot_be_saved_until_it_is_fixed(run, capsys):
    api = run([{**PRIYA, "email": None}], ["s", "e", "email", "priya@example.com", "s", "me@example.com"])
    assert "Fix the problems first" in capsys.readouterr().out
    assert api.added[0]["email"] == "priya@example.com"


def test_an_unknown_choice_or_field_asks_again(run, capsys):
    api = run([PRIYA], ["x", "e", "mobile", "s", "me@example.com"])
    assert "Choose one of: name, email, title, company, phone" in capsys.readouterr().out
    assert len(api.added) == 1


def test_choices_ignore_spaces_and_capitals(run):
    api = run([PRIYA], [" S ", "me@example.com"])
    assert len(api.added) == 1


def test_each_contact_is_reviewed_and_only_approved_ones_are_saved(run, capsys):
    rahul = {"name": "Rahul Mehta", "job_title": None, "email": "rahul@example.org", "phone": None}
    neha = {"name": "Neha Kulkarni", "job_title": None, "email": "neha.k@example.com", "phone": None}
    api = run([PRIYA, rahul, neha], ["s", "k", "s", "me@example.com"])
    assert [p["name"] for p in api.added] == ["Priya Nair", "Neha Kulkarni"]
    out = capsys.readouterr().out
    assert "HR 1 of 3" in out and "HR 3 of 3" in out


def test_the_reply_says_new_or_merged(run, capsys):
    rahul = {"name": "Rahul Mehta", "job_title": None, "email": "rahul@example.org", "phone": None}
    run([PRIYA, rahul], ["s", "s", "me@example.com"])
    out = capsys.readouterr().out
    assert "+ Priya Nair: added" in out and "+ Rahul Mehta: merged into existing contact #139" in out


def test_one_refused_contact_does_not_stop_the_rest(run, capsys, monkeypatch):
    rahul = {"name": "Rahul Mehta", "job_title": None, "email": "rahul@example.org", "phone": None}
    original_init = FakeAPI.__init__

    def refusing_init(self, url):
        original_init(self, url)
        self.refuse = {"Priya Nair"}
    monkeypatch.setattr(FakeAPI, "__init__", refusing_init)

    api = run([PRIYA, rahul], ["s", "s", "me@example.com"])
    out = capsys.readouterr().out
    assert "x Priya Nair: email: value is not a valid email address" in out
    assert [p["name"] for p in api.added] == ["Rahul Mehta"]
    assert "Saved 1 of 2" in out


def test_a_wrong_password_stops_with_the_reason(run):
    with pytest.raises(SystemExit, match="Login failed: Invalid email or password."):
        run([PRIYA], ["s", "me@example.com"], password="wrong")
    assert FakeAPI.made[0].added == []


def test_live_needs_yes_typed_in_full(run, capsys):
    for answer in ["y", "", "YES please"]:
        FakeAPI.made = []
        assert run([PRIYA], ["s", answer], argv=("--text", "Priya", "--live")) is None
        assert "Nothing saved." in capsys.readouterr().out


def test_live_saves_to_the_live_site_after_yes(run, capsys):
    api = run([PRIYA], ["s", "yes", "me@example.com"], argv=("--text", "Priya", "--live"))
    assert api.url == LIVE_URL and len(api.added) == 1
    assert "\nAdd 1 contact(s) to the LIVE site (https://saurabhamrutkar.com/api)? Type yes: " in ASKED
    assert "\nColdReach email (https://saurabhamrutkar.com/api): " in ASKED
    assert "Saved 1 of 1 to https://saurabhamrutkar.com/api" in capsys.readouterr().out


def test_the_job_is_shown_but_not_saved(run, capsys):
    job = {"title": "Data Analyst", "location": "Mumbai", "experience": "1-3 years",
           "skills": ["SQL", "Python"], "description": "Dashboards"}
    run([], [], job=job)
    out = capsys.readouterr().out
    assert "Job in this post (not saved here; add it on the Jobs page): Data Analyst, Mumbai, 1-3 years, skills: SQL, Python" in out
    assert "Nothing to save." in out


def test_ai_warnings_are_shown(run, capsys):
    run([{**PRIYA, "email": "priya@zoho"}], ["k"])
    assert "! email 'priya@zoho' doesn't look valid, removed" in capsys.readouterr().out


def test_the_run_is_saved_for_audit(run, tmp_path):
    run([PRIYA], ["k"])
    [saved] = (tmp_path / "ai-runs").glob("*.json")
    record = json.loads(saved.read_text())
    assert record["model"] == "fake-model" and record["input"] == "text"


@pytest.mark.parametrize("argv", [[], ["--text", "hi", "card.png"]])
def test_files_or_text_but_not_both(argv, capsys):
    with pytest.raises(SystemExit):
        load_script().main(argv)
    assert "give files or --text, not both" in capsys.readouterr().err


def test_a_missing_file_is_explained(tmp_path):
    with pytest.raises(SystemExit, match="Can't read the input"):
        load_script().main([str(tmp_path / "missing.png")])
