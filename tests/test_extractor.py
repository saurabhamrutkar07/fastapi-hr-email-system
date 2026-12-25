"""
The AI extractor around the checks: the providers (app/ai/providers.py), the
inputs (app/ai/inputs.py), extract() with its grounding check
(app/ai/extractor.py) and the try script.

No model runs here. Ollama is replaced by a fake httpx.post or a fake
provider; PDFs and images are made inside the tests.
"""
import base64
import importlib.util
import io
import json
from pathlib import Path

import httpx
import pypdfium2 as pdfium
import pytest
from PIL import Image
from pydantic import ValidationError

import app.ai.extractor as extractor_module
from app.ai.extraction import PROMPT, PROMPT_VERSION, Extraction
from app.ai.extractor import describe, extract, not_in_text
from app.ai.inputs import (MAX_IMAGES, MAX_PDF_PAGES, MAX_PIXELS, MAX_TEXT, Source,
                           from_files, from_images, from_pdf, from_text)
from app.ai.providers import OllamaOptions, OllamaProvider, Reply, get_provider

JOB_LINES = ["Brightpath Systems - We are hiring!", "Role: Data Analyst", "Location: Mumbai (On-site)",
             "Contact: Neha Kulkarni, Talent Acquisition Lead", "Email: neha.k@example.com",
             "Phone: +91 91234 56780"]


# ---------------------------------------------------------------- files made in the tests
def png(width=200, height=100, mode="RGB") -> bytes:
    buffer = io.BytesIO()
    Image.new(mode, (width, height), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def text_pdf(lines=JOB_LINES) -> bytes:
    """A one-page PDF with real text inside (like one saved from Word)."""
    def escape(line):
        return line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    content = "BT /F1 12 Tf 60 780 Td 16 TL " + " ".join(f"({escape(line)}) Tj T*" for line in lines) + " ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
    ]
    out, offsets = "%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n"
    table = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{table}\n%%EOF\n"
    return out.encode("latin-1")


def scanned_pdf(pages=1) -> bytes:
    """A PDF of pictures only, like a phone scan: no text inside."""
    images = [Image.new("RGB", (620, 877), "white") for _ in range(pages)]
    buffer = io.BytesIO()
    images[0].save(buffer, format="PDF", save_all=True, append_images=images[1:])
    return buffer.getvalue()


def decoded(image_b64: str) -> Image.Image:
    return Image.open(io.BytesIO(base64.b64decode(image_b64)))


# ---------------------------------------------------------------- providers
def test_the_default_provider_is_the_local_ollama():
    provider = get_provider()
    assert isinstance(provider, OllamaProvider)
    assert provider.url == "http://localhost:11434/api/generate"
    assert provider.model == "qwen2.5vl:7b"


def test_the_provider_name_ignores_spaces_and_capitals():
    assert isinstance(get_provider("  Ollama "), OllamaProvider)


def test_an_unknown_provider_says_which_ones_exist():
    with pytest.raises(ValueError, match="'openai' is not set up. Choose one of: ollama, gemini"):
        get_provider("openai")


def test_ollama_options_refuse_a_misspelled_name():
    assert OllamaOptions().model_dump() == {"temperature": 0, "seed": 42}
    with pytest.raises(ValidationError):
        OllamaOptions(temprature=0)


def test_a_slash_at_the_end_of_the_url_is_fine():
    assert OllamaProvider(url="http://gpu-box:11434/").url == "http://gpu-box:11434/api/generate"


def fake_ollama(monkeypatch, status=200, answer=None):
    """Swap httpx.post for a fake Ollama; returns what was sent."""
    sent = {}
    answer = answer if answer is not None else {"response": '{"ok": true}', "prompt_eval_count": 1125, "eval_count": 88}

    def fake_post(url, json, timeout):
        sent.update(url=url, body=json, timeout=timeout)
        return httpx.Response(status, json=answer, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", fake_post)
    return sent


def test_ollama_gets_exactly_the_right_request(monkeypatch):
    sent = fake_ollama(monkeypatch)
    reply = OllamaProvider().read("the rules", "the request", ["aW1n"], {"type": "object"})

    # Ollama ignores keys it doesn't know, so a misspelled key would pass silently
    assert sent["body"] == {
        "model": "qwen2.5vl:7b", "system": "the rules", "prompt": "the request", "images": ["aW1n"],
        "format": {"type": "object"}, "options": {"temperature": 0, "seed": 42}, "stream": False,
    }
    assert sent["url"] == "http://localhost:11434/api/generate"
    assert sent["timeout"] >= 300                      # a laptop needs 3-4 minutes per screenshot
    assert reply == Reply(raw='{"ok": true}', model="qwen2.5vl:7b", tokens_in=1125, tokens_out=88)


def test_missing_token_counts_become_zero(monkeypatch):
    fake_ollama(monkeypatch, answer={"response": "{}"})
    reply = OllamaProvider().read("p", "r", [], {})
    assert reply.tokens_in == 0 and reply.tokens_out == 0


def test_an_ollama_error_stops_with_the_status(monkeypatch):
    fake_ollama(monkeypatch, status=404, answer={"error": "model 'qwen2.5vl:7b' not found"})
    with pytest.raises(httpx.HTTPStatusError, match="404"):
        OllamaProvider().read("p", "r", [], {})


# ---------------------------------------------------------------- text
def test_text_is_trimmed_and_capped():
    assert from_text("  hello  \n") == Source("text", text="hello")
    assert len(from_text("a" * (MAX_TEXT + 500)).text) == MAX_TEXT


@pytest.mark.parametrize("empty", ["", "   ", "\n\t"])
def test_empty_text_is_refused(empty):
    with pytest.raises(ValueError, match="The text is empty"):
        from_text(empty)


# ---------------------------------------------------------------- images
def test_every_screenshot_of_a_post_is_kept():
    source = from_images([("1.png", png()), ("2.png", png()), ("3.png", png())])
    assert source.kind == "images" and len(source.images) == 3 and source.text == ""


@pytest.mark.parametrize("count", [0, MAX_IMAGES + 1])
def test_too_few_or_too_many_screenshots_are_refused(count):
    with pytest.raises(ValueError, match=f"Send 1 to {MAX_IMAGES} screenshots"):
        from_images([(f"{i}.png", png()) for i in range(count)])


def test_a_file_that_is_not_an_image_is_named_in_the_error():
    with pytest.raises(ValueError, match="notes.png is not an image we can read"):
        from_images([("card.png", png()), ("notes.png", b"just some text")])


def test_a_tall_phone_screenshot_is_shrunk_and_keeps_its_shape():
    [image] = from_images([("phone.png", png(1080, 2400))]).images
    small = decoded(image)
    assert small.width * small.height <= MAX_PIXELS
    assert small.width * small.height > MAX_PIXELS * 0.99            # shrunk only as much as needed
    assert abs(small.height / small.width - 2400 / 1080) < 0.01      # not squashed


def test_a_small_image_keeps_its_size():
    assert decoded(from_images([("card.png", png(1000, 560))]).images[0]).size == (1000, 560)


@pytest.mark.parametrize("mode", ["RGBA", "P", "L"])
def test_transparent_and_grey_images_become_plain_pngs(mode):
    image = decoded(from_images([("x.png", png(mode=mode))]).images[0])
    assert image.format == "PNG" and image.mode == "RGB"


# ---------------------------------------------------------------- PDFs
def test_a_pdf_with_text_is_sent_as_text():
    source = from_pdf("jd.pdf", text_pdf())
    assert source.kind == "pdf-text" and source.images == []
    assert "neha.k@example.com" in source.text and "Data Analyst" in source.text


def test_a_scanned_pdf_is_sent_as_images():
    source = from_pdf("scan.pdf", scanned_pdf())
    assert source.kind == "pdf-scan" and source.text == ""
    assert len(source.images) == 1 and decoded(source.images[0]).format == "PNG"


def test_only_the_first_pages_of_a_long_scan_are_sent():
    assert len(from_pdf("scan.pdf", scanned_pdf(pages=5)).images) == MAX_PDF_PAGES


def test_a_pdf_with_almost_no_text_counts_as_scanned():
    assert from_pdf("short.pdf", text_pdf(["Page 1"])).kind == "pdf-scan"


def test_a_broken_pdf_is_refused():
    with pytest.raises(ValueError, match="broken.pdf is not a PDF we can open"):
        from_pdf("broken.pdf", b"%PDF-1.4 cut off")


def test_the_pdf_is_closed_whatever_happens(monkeypatch):
    closed = []
    original = pdfium.PdfDocument.close
    monkeypatch.setattr(pdfium.PdfDocument, "close", lambda self: (closed.append(True), original(self)))
    from_pdf("jd.pdf", text_pdf())               # returns early, as text
    from_pdf("scan.pdf", scanned_pdf())          # goes on to render the pages
    assert len(closed) == 2


# ---------------------------------------------------------------- choosing by file type
def test_files_are_routed_by_their_type_in_any_case():
    assert from_files([("JD.PDF", text_pdf())]).kind == "pdf-text"
    assert from_files([("Card.JPG", png()), ("post.webp", png())]).kind == "images"


@pytest.mark.parametrize("files, message", [
    ([("jd.pdf", b"x"), ("card.png", b"y")], "Send one PDF on its own"),
    ([("a.pdf", b"x"), ("b.pdf", b"y")], "Send one PDF on its own"),
    ([("resume.docx", b"x")], "resume.docx is not a PDF or an image"),
    ([("card.png", png()), ("notes.txt", b"x")], "notes.txt is not a PDF or an image"),
])
def test_wrong_file_mixes_are_refused(files, message):
    with pytest.raises(ValueError, match=message):
        from_files(files)


# ---------------------------------------------------------------- extract()
GOOD = {"company": "Orbit Analytics", "job": None, "contacts": [
    {"name": "Rahul Mehta", "job_title": "HR", "email": "careers.rahul@example.org", "phone": "9876511111"}]}
POSTED = "Share your resume with RAHUL  Mehta\n(careers.rahul@example.org, +91 98765 11111)"


class FakeProvider:
    def __init__(self, answer=GOOD):
        self.raw = answer if isinstance(answer, str) else json.dumps(answer)
        self.calls = []

    def read(self, prompt, request, images, schema):
        self.calls.append({"prompt": prompt, "request": request, "images": images, "schema": schema})
        return Reply(raw=self.raw, model="fake-model", tokens_in=165, tokens_out=90)


def with_contact(**fields):
    return {**GOOD, "contacts": [{**GOOD["contacts"][0], **fields}]}


def test_describe_tells_the_model_what_it_is_looking_at():
    assert describe(Source("images", images=["a", "b"])) == "Here are 2 screenshot(s) of the same card or post."
    assert describe(Source("pdf-scan", images=["a"])) == "Here are 1 page(s) of a PDF."
    assert describe(Source("text", text="We're hiring")) == "Here is the text of a card or post:\n\nWe're hiring"
    assert describe(Source("pdf-text", text="JD")).endswith("\n\nJD")


def test_extract_sends_the_rules_the_input_and_the_schema():
    provider = FakeProvider()
    extract(Source("images", images=["aW1n"]), provider)
    [call] = provider.calls
    assert call["prompt"] == PROMPT
    assert call["images"] == ["aW1n"]
    assert call["schema"] == Extraction.model_json_schema()


def test_extract_returns_everything_needed_to_review_and_audit():
    provider = FakeProvider()
    result = extract(from_text(POSTED), provider)
    assert result.extraction.contacts[0].email == "careers.rahul@example.org"
    assert result.warnings == []          # capitals, double spaces and +91 don't trip the grounding check
    assert result.raw == provider.raw
    assert (result.model, result.prompt_version, result.source_kind) == ("fake-model", PROMPT_VERSION, "text")
    assert (result.tokens_in, result.tokens_out) == (165, 90)
    assert isinstance(result.seconds, float)


def test_extract_uses_the_provider_from_settings_when_none_is_given(monkeypatch):
    provider = FakeProvider()
    monkeypatch.setattr(extractor_module, "get_provider", lambda: provider)
    extract(from_text(POSTED))
    assert len(provider.calls) == 1


def test_a_reply_in_the_wrong_shape_still_raises():
    with pytest.raises(ValidationError):
        extract(from_text(POSTED), FakeProvider('{"company": "Zoho"}'))


# ---------------------------------------------------------------- grounding check
@pytest.mark.parametrize("field, wrong, warning", [
    ("email", "rahul@exmple.org", "email 'rahul@exmple.org' is not in the text, check it"),
    ("phone", "9999911111", "phone '9999911111' is not in the text, check it"),
    ("name", "Rahul Sharma", "name 'Rahul Sharma' is not in the text, check it"),
])
def test_a_detail_that_is_not_in_the_text_is_flagged(field, wrong, warning):
    result = extract(from_text(POSTED), FakeProvider(with_contact(**{field: wrong})))
    assert result.warnings == [warning]
    assert getattr(result.extraction.contacts[0], field) == wrong     # flagged, not removed: a person decides


def test_check_warnings_come_first_then_grounding_warnings():
    result = extract(from_text(POSTED), FakeProvider(with_contact(email="bad@", name="Rahul Sharma")))
    assert result.warnings == ["email 'bad@' doesn't look valid, removed",
                               "name 'Rahul Sharma' is not in the text, check it"]


def test_grounding_runs_on_pdf_text_too():
    source = from_pdf("jd.pdf", text_pdf())
    result = extract(source, FakeProvider(with_contact(name="Neha Kulkarni", email="nehak@example.com", phone="9123456780")))
    assert result.warnings == ["email 'nehak@example.com' is not in the text, check it"]


def test_grounding_is_skipped_for_pictures():
    for source in [Source("images", images=["a"]), Source("pdf-scan", images=["a"])]:
        result = extract(source, FakeProvider(with_contact(name="Someone Else", phone="9999911111")))
        assert result.warnings == []


def test_grounding_checks_every_contact():
    extraction = Extraction.model_validate({**GOOD, "contacts": [
        GOOD["contacts"][0], {"name": "Priya Nair", "job_title": None, "email": None, "phone": None}]})
    assert not_in_text(extraction, POSTED) == ["name 'Priya Nair' is not in the text, check it"]


# ---------------------------------------------------------------- the try script
def load_try_script():
    path = Path(__file__).resolve().parent.parent / "scripts" / "try_extract.py"
    spec = importlib.util.spec_from_file_location("try_extract", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def script(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)                                    # ai-runs/ is made here
    monkeypatch.setattr(extractor_module, "get_provider", lambda: FakeProvider(with_contact(email="Bad@")))
    return load_try_script()


def saved_record(tmp_path):
    [saved] = (tmp_path / "ai-runs").glob("*.json")
    return json.loads(saved.read_text())


def test_try_script_reads_pasted_text_and_saves_the_raw_reply(script, tmp_path, capsys):
    script.main(["--text", POSTED])
    out = capsys.readouterr().out
    assert '"name": "Rahul Mehta"' in out
    assert "doesn't look valid" in out
    assert "text: 165 tokens in, 90 out" in out

    record = saved_record(tmp_path)
    assert record["raw"] == json.dumps(with_contact(email="Bad@"))        # untouched, as the model wrote it
    assert record["model"] == "fake-model" and record["prompt_version"] == PROMPT_VERSION
    assert record["input"] == "text" and record["source_kind"] == "text"
    assert record["warnings"] == ["email 'Bad@' doesn't look valid, removed"]


def test_try_script_reads_screenshots_and_pdfs(script, tmp_path, capsys):
    (tmp_path / "card.png").write_bytes(png())
    script.main([str(tmp_path / "card.png")])
    assert "images: 165 tokens in" in capsys.readouterr().out
    assert saved_record(tmp_path)["input"] == [str(tmp_path / "card.png")]

    for old in (tmp_path / "ai-runs").glob("*.json"):
        old.unlink()
    (tmp_path / "jd.pdf").write_bytes(text_pdf())
    script.main([str(tmp_path / "jd.pdf")])
    assert saved_record(tmp_path)["source_kind"] == "pdf-text"


@pytest.mark.parametrize("args", [[], ["--text", "hi", "card.png"]])
def test_try_script_needs_files_or_text_but_not_both(script, args, capsys):
    with pytest.raises(SystemExit):
        script.main(args)
    assert "give files or --text, not both" in capsys.readouterr().err


def test_try_script_explains_a_bad_input_instead_of_crashing(script, tmp_path):
    with pytest.raises(SystemExit, match="Can't read the input: .*No such file"):
        script.main([str(tmp_path / "missing.png")])
    (tmp_path / "resume.docx").write_bytes(b"x")
    with pytest.raises(SystemExit, match="resume.docx is not a PDF or an image"):
        script.main([str(tmp_path / "resume.docx")])
