"""
Cutting a resume or a JD into chunks (Step 20): pure text in, chunks out.
No database and no AI, so these run in milliseconds.
"""
from app.ai.chunking import MAX_SECTION, OVERLAP, SIZE, Chunk, chunk_text, cut_by_size, heading_of

RESUME = """Priya Test
priya.test@example.com

SUMMARY
Backend developer who likes small, well-tested services.

Technical Skills:
Python, FastAPI, PostgreSQL, Docker

PROJECTS
ColdReach: cold emails to HRs, with an AI reader for job posts.

Education
B.E. Computer Engineering
"""


def test_headings_are_found_in_any_case_with_or_without_a_colon():
    assert heading_of("PROJECTS") == "Projects"
    assert heading_of("  Technical Skills:  ") == "Technical skills"
    assert heading_of("what you'll do") == "What you'll do"


def test_an_ordinary_line_is_not_a_heading():
    assert heading_of("Built projects with Python") is None
    assert heading_of("") is None


def test_a_resume_is_cut_at_its_headings_in_reading_order():
    assert chunk_text(RESUME) == [
        Chunk(None, "Priya Test\npriya.test@example.com"),
        Chunk("Summary", "Backend developer who likes small, well-tested services."),
        Chunk("Technical skills", "Python, FastAPI, PostgreSQL, Docker"),
        Chunk("Projects", "ColdReach: cold emails to HRs, with an AI reader for job posts."),
        Chunk("Education", "B.E. Computer Engineering"),
    ]


def test_a_heading_with_nothing_under_it_makes_no_chunk():
    assert chunk_text("Skills\n\nProjects\nColdReach") == [Chunk("Projects", "ColdReach")]


def test_pdf_line_breaks_and_runs_of_spaces_are_tidied():
    assert chunk_text("Skills\r\nPython,     FastAPI\r\n") == [Chunk("Skills", "Python, FastAPI")]


def test_a_section_up_to_max_section_stays_one_chunk():
    body = ("word " * 160).strip()                       # 799 characters: over SIZE, under MAX_SECTION
    assert SIZE < len(body) <= MAX_SECTION
    assert chunk_text("Skills\n" + body) == [Chunk("Skills", body)]


def test_a_longer_section_is_cut_by_size_and_keeps_its_heading():
    body = ("word " * 400).strip()                       # 1999 characters
    chunks = chunk_text("Projects\n" + body)
    assert len(chunks) > 1
    assert all(c.heading == "Projects" and len(c.text) <= SIZE for c in chunks)


def test_text_with_no_headings_is_cut_by_size():
    chunks = chunk_text(("word " * 400).strip())
    assert len(chunks) > 1 and all(c.heading is None for c in chunks)


def test_size_cut_pieces_end_on_whole_words_and_overlap():
    text = " ".join(f"w{i}" for i in range(400))         # w0 w1 ... w399: every word is different
    pieces = cut_by_size(text)
    assert all(len(p) <= SIZE for p in pieces)
    assert " ".join(pieces[-1].split()[-1:]) == "w399"   # nothing lost at the end
    for before, after in zip(pieces, pieces[1:]):
        first_word = after.split()[0]
        assert first_word in before.split()             # starts on a whole word the last piece had
        repeated = before[before.rindex(first_word):]
        assert OVERLAP - 40 <= len(repeated) <= OVERLAP + 10


def test_every_word_survives_the_cuts():
    text = " ".join(f"w{i}" for i in range(400))
    seen = {word for piece in cut_by_size(text) for word in piece.split()}
    assert seen == set(text.split())


def test_short_or_empty_text():
    assert cut_by_size("  hello  ") == ["hello"]
    assert cut_by_size("   ") == []
    assert chunk_text("") == []
