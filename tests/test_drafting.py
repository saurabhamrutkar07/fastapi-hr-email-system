"""
The draft prompt and the checks on what the model writes (Step 20 t4).
Pure text in, text out: no model, no database, so these run in milliseconds.
Resume pieces are made up (example data only).
"""
from app.ai.drafting import (CLOSE, MAX_WORDS, MIN_WORDS, SUPPORT_MIN, DraftReply, build_request,
                             check_draft, cite, clean, tidy, with_marks)

PIECES = [
    {"heading": "Professional summary", "text": "Backend engineer with 2.5 years of Python, FastAPI and PostgreSQL."},
    {"heading": "Professional experience", "text": "Built async REST APIs with Redis caching and cut query time by 30%."},
    {"heading": None, "text": "Priya Test, priya.test@example.com"},
]

FILLER = ("I enjoy building small, well-tested services and I would be glad to talk about "
          "how I could help your team ship reliable features for the people who use them. ")


def good_body() -> str:
    """A draft that follows every rule: cited facts, numbers from the cited piece, 80-200 words."""
    return ("I am a backend engineer with 2.5 years of Python and FastAPI [c1]. "
            "I built async REST APIs with Redis caching and cut query time by 30% [c2]. " + FILLER * 3).strip()


# ------------------------------------------------------------------ the prompt

def test_the_job_goes_inside_job_tags_and_the_pieces_are_numbered_from_c1():
    request = build_request("Python Developer", "Example Co", "  Build APIs.  ", PIECES)
    assert request.startswith("<job>\nTitle: Python Developer\n")
    assert "Build APIs.\n</job>" in request                     # the JD is trimmed and closed off
    assert "[c1] (Professional summary) Backend engineer" in request
    assert "[c2] (Professional experience) Built async" in request
    assert "[c3] (Header) Priya Test" in request                 # a piece with no heading
    assert "[c0]" not in request and "[c4]" not in request


# ------------------------------------------------------------------ the checks

def test_a_draft_that_follows_the_rules_has_no_problems():
    assert check_draft(good_body(), PIECES) == []


def test_a_citation_to_a_piece_it_was_not_given_is_caught():
    body = good_body().replace("[c2]", "[c9]")
    problems = check_draft(body, PIECES)
    assert "cites pieces it wasn't given: [c9]" in problems


def test_a_draft_built_on_fewer_than_two_pieces_is_caught():
    body = good_body().replace("[c2]", "[c1]")
    assert "cites fewer than 2 resume pieces" in check_draft(body, PIECES)


def test_a_made_up_number_is_caught():
    body = good_body().replace("30%", "40%")
    assert check_draft(body, PIECES) == ["'40' isn't in the pieces this sentence cites"]


def test_a_real_number_from_another_piece_still_needs_that_piece_cited():
    body = good_body().replace("2.5 years of Python and FastAPI [c1]", "2.5 years of Python and FastAPI [c2] [c1]")
    assert check_draft(body, PIECES) == []                       # cites both: fine
    body = good_body().replace("30% [c2]", "30% [c1] [c2]").replace("FastAPI [c1]", "FastAPI [c2]")
    assert check_draft(body, PIECES) == ["'2.5' isn't in the pieces this sentence cites"]


def test_a_number_in_an_uncited_sentence_is_caught():
    body = good_body() + " I have led 5 projects."
    assert "'5' isn't in the pieces this sentence cites" in check_draft(body, PIECES)


def test_too_short_or_too_long_is_caught():
    short = "I know FastAPI [c1]. I used Redis [c2]."
    assert check_draft(short, PIECES) == [f"6 words (keep it {MIN_WORDS}-{MAX_WORDS})"]
    long = good_body() + " " + FILLER * 10
    assert any(p.endswith(f"words (keep it {MIN_WORDS}-{MAX_WORDS})") for p in check_draft(long, PIECES))


# ------------------------------------------------------------------ tidy and clean

def test_a_citation_after_the_full_stop_is_moved_before_it():
    assert tidy("I know FastAPI. [c1] I used Redis. [c2] [c1]") == "I know FastAPI [c1]. I used Redis [c2] [c1]."
    body = good_body().replace("FastAPI [c1].", "FastAPI. [c1]")  # the model put it after the full stop
    assert check_draft(body, PIECES) == []                       # still counts for its own sentence


def test_hr_gets_the_draft_without_its_citation_marks():
    assert clean("I know FastAPI [c1]. I used Redis [c2] [c1].") == "I know FastAPI. I used Redis."


# ------------------------------------------------------------------ citations by code

def reply(*sentences) -> DraftReply:
    """A model reply: (text, states_fact) pairs."""
    return DraftReply(subject="Python Developer",
                      sentences=[{"text": t, "states_fact": f} for t, f in sentences])


def test_a_fact_sentence_cites_its_closest_piece_and_a_polite_one_cites_nothing():
    draft = reply(("I have 2.5 years of Python.", True), ("I would be glad to talk.", False))
    scores = [[0.81, 0.70, 0.40],           # sentence 1 vs pieces 1, 2, 3
              [0.30, 0.20, 0.10]]           # sentence 2: no fact, so its scores don't matter
    assert cite(draft, scores) == ([[1], []], [])


def test_a_second_piece_within_close_of_the_best_is_cited_too_but_never_a_third():
    draft = reply(("I built async APIs with Redis.", True))
    near = 0.80 - CLOSE / 2
    assert cite(draft, [[0.70, 0.80, near, near]]) == ([[2, 3]], [])       # two near ties: only the first is kept
    assert cite(draft, [[0.70, 0.80, 0.80 - 2 * CLOSE]]) == ([[2]], [])    # not close enough


def test_a_weak_match_keeps_its_closest_piece_and_gets_a_warning():
    draft = reply(("I have led teams of 20 engineers.", True))
    low = SUPPORT_MIN - 0.05
    assert cite(draft, [[low - 0.1, low]]) == ([[2]], [f"sentence 1: weak match ({low:.2f}), check it against c2"])


def test_the_code_s_citations_go_before_each_full_stop_and_pass_the_checks():
    draft = reply(("I have 2.5 years of Python and FastAPI.", True),
                  ("I cut query time by 30%!", True),
                  ("I would be glad to talk", False))
    body = with_marks(draft, [[1], [2, 1], []])
    assert body == "I have 2.5 years of Python and FastAPI [c1]. I cut query time by 30% [c2] [c1]! I would be glad to talk"
    assert check_draft(body + " " + FILLER * 3, PIECES) == []


# ------------------------------------------------------------------ write() (Step 20 t8: on the server, scrubbed)

import json  # noqa: E402

import pytest  # noqa: E402

import app.ai.drafting as drafting  # noqa: E402
from app.ai.providers import Reply  # noqa: E402

REPLY = {"subject": "Python Developer", "sentences": [
    {"text": "I build async REST APIs with Redis caching.", "states_fact": True},
    {"text": "I would be glad to talk.", "states_fact": False}]}


class FakeProvider:
    """Records what it was sent and answers with REPLY."""
    def __init__(self):
        self.sent = None

    def read(self, prompt, request, images, schema):
        self.sent = request
        return Reply(raw=json.dumps(REPLY), model="fake-model", tokens_in=1, tokens_out=1)


@pytest.fixture
def embedded(monkeypatch):
    """A fake embed(): sentence 1 matches piece 2 best. Records every text it was given."""
    seen = []

    def fake_embed(texts, names=()):
        seen.extend(texts)
        def vec(t):
            return [1.0, 0.0] if ("Redis" in t) else [0.0, 1.0]
        return [vec(t) for t in texts]
    monkeypatch.setattr(drafting, "embed", fake_embed)
    return seen


def test_write_sends_no_name_email_phone_or_link_to_the_model_or_voyage(embedded):
    provider = FakeProvider()
    jd = "Build APIs. Send your CV to hr@zoho.example.com or call +91 98765 43210."
    drafting.write("Python Developer", "Zoho", jd, PIECES, provider=provider, names=["Priya Test"])
    everything = provider.sent + " ".join(embedded)
    for secret in ["Priya", "priya.test@example.com", "hr@zoho.example.com", "98765"]:
        assert secret not in everything
    assert "Redis caching" in provider.sent                          # the resume content still goes


def test_a_piece_that_was_only_contact_details_keeps_its_number(embedded):
    provider = FakeProvider()
    drafting.write("Python Developer", "Zoho", "Build APIs.", PIECES, provider=provider, names=["Priya Test"])
    assert f"[c3] (Header) {drafting.REMOVED}" in provider.sent       # c3 is still piece 3, so citations line up


def test_write_cites_by_embedding_and_returns_what_the_server_saves(embedded):
    result = drafting.write("Python Developer", "Zoho", "Build APIs.", PIECES, provider=FakeProvider())
    assert result["subject"] == "Python Developer" and result["model"] == "fake-model"
    assert result["sources"] == [[2], []]                             # the fact cites piece 2; the polite line cites nothing
    assert result["weak"] == []


def test_without_a_provider_it_uses_the_draft_provider_setting(embedded, monkeypatch):
    asked = []
    monkeypatch.setattr(drafting, "get_provider", lambda name: asked.append(name) or FakeProvider())
    drafting.write("Python Developer", "Zoho", "Build APIs.", PIECES)
    assert asked == [drafting.DRAFT_PROVIDER]


# ------------------------------------------------------------------ t8 C8b: digits inside names aren't numbers

def test_digits_inside_names_like_s3_or_ec2_are_not_numbers_to_check():
    pieces = [{"heading": "Experience", "text": "Software Engineer at a fintech company."},
              {"heading": "Projects", "text": "Deployed on AWS EC2 with backups to S3."}]
    body = ("I am a Software Engineer at 1Silverbullet Pvt. Ltd. [c1]. "
            "I deployed apps on EC2 and kept backups in S3 [c2]. " + FILLER * 3).strip()
    assert not [p for p in check_draft(body, pieces) if "isn't in the pieces" in p]


def test_a_real_made_up_number_is_still_caught_next_to_a_name():
    body = ("I cut AWS EC2 costs by 40% [c2]. I am a backend engineer [c1]. " + FILLER * 3).strip()
    assert "'40' isn't in the pieces this sentence cites" in check_draft(body, PIECES)


# ------------------------------------------------------------------ Step 21 t1: no number from the middle of p95 or 800ms

def test_the_end_of_p95_is_not_a_number_so_a_made_up_5_is_caught():
    pieces = [{"heading": "Experience", "text": "Cut p95 latency from 800 ms to 250 ms."},
              {"heading": "Skills", "text": "Python, FastAPI"}]
    body = ("I handled 5 million events a day [c1]. I work with Python [c2]. " + FILLER * 3).strip()
    assert "'5' isn't in the pieces this sentence cites" in check_draft(body, pieces)


def test_a_number_glued_to_its_unit_is_not_cut_short():
    pieces = [{"heading": "Experience", "text": "Cut latency from 800 ms to 250 ms."},
              {"heading": "Skills", "text": "Python, FastAPI"}]
    body = ("I cut latency from 800ms to 250ms [c1]. I work with Python [c2]. " + FILLER * 3).strip()
    assert not [p for p in check_draft(body, pieces) if "isn't in the pieces" in p]    # it used to see "80" and "25"


def test_the_prompt_says_not_to_split_sentences_at_abbreviations():
    from app.ai.drafting import SYSTEM
    assert "Pvt. Ltd." in SYSTEM
