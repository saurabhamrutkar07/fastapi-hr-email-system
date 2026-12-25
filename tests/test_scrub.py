"""
scrub(): contact details out, resume content in (Step 20 t8, C2). Pure tests, no DB.
"""
from app.ai.scrub import scrub


def test_removes_an_email_address():
    assert scrub("Mail me at asha.rao+jobs@gmail.com today") == "Mail me at today"


def test_removes_links_with_and_without_https():
    text = "See https://asha.dev/work and www.example.com and github.com/asharao and linkedin.com/in/asha-rao"
    assert scrub(text) == "See and and and"


def test_removes_bare_company_sites():
    assert scrub("Worked at Zoho (zoho.com) and TCS, tcs.co.in") == "Worked at Zoho () and TCS,"


def test_keeps_tech_names_that_look_like_domains():
    text = "Built APIs with Node.js, ASP.NET, Vue.js and socket.io"
    assert scrub(text) == text


def test_removes_indian_phone_numbers_in_common_shapes():
    for phone in ["9876543210", "+91 98765 43210", "+91-98765-43210", "(022) 2345 6789"]:
        assert scrub(f"Call {phone} now") == "Call now", phone


def test_keeps_years_dates_and_short_numbers():
    text = "Zoho, 2019 - 2023. Cut latency by 30% across 12 services in 2.5 years"
    assert scrub(text) == text


def test_removes_my_full_name_and_its_parts_in_any_case():
    text = "ASHA RAO | Backend Developer. Asha built the API; Rao's team shipped it"
    assert scrub(text, ["Asha Rao"]) == "| Backend Developer. built the API; 's team shipped it"


def test_skips_name_parts_shorter_than_three_letters():
    assert scrub("Asha K. uses K8s", ["K. Asha Rao"]) == "K. uses K8s"


def test_name_is_matched_as_a_whole_word_only():
    assert scrub("Rao and Raoul worked on Raoware", ["Rao"]) == "and Raoul worked on Raoware"


def test_keeps_the_resume_content_untouched():
    text = "Skills: Python, FastAPI, PostgreSQL, Docker\nBuilt a payment API at Zoho"
    assert scrub(text, ["Asha Rao"]) == text


def test_no_names_and_empty_text_are_fine():
    assert scrub("") == ""
    assert scrub("Python developer") == "Python developer"
