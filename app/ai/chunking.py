"""
Cuts a resume or a job description into chunks for RAG (Step 20).

One chunk = one topic, so its vector is sharp: a FastAPI JD then lands on the
FastAPI project, not on an average of the whole resume. The text is cut at its
own headings (Projects, Skills, Requirements...). A long section, or a text
with no headings at all, is cut by size, each piece starting a little before
the last one ended, so a sentence on the cut is never lost.
"""

import re 
from dataclasses import dataclass

SIZE = 600                          # characters in a size-cut piece (nomic reads up to ~8000)
OVERLAP = 100                       # characters a piece repeats from the end of the one before
MAX_SECTION = 900                   # a section longer than this is cut by size


HEADINGS = {
    # resumes 
    "summary", "profile", "objective", "about me",
    "professional summary", "career summary", "profile summary",      # found on a real resume: "PROFESSIONAL SUMMARY"
    "experience", "work experience", "professional experience", "employment", "internship", "internships",
    "projects", "personal projects", "academic projects",
    "skills", "technical skills", "key skills",
    "education", "certifications", "certificates", "achievements", "awards", "publications",
    # job descriptions
    "about the role", "about the job", "about us", "about the company", "job description",
    "responsibilities", "key responsibilities", "what you will do", "what you'll do",
    "requirements", "qualifications", "must have", "nice to have", "good to have", "bonus", "bonus points",
    "preferred qualifications",
    "who you are", "benefits", "perks", "what we offer",
}

@dataclass
class Chunk:
    heading: str | None                     # "Projects"; None before the first heading
    text: str 


def heading_of(line: str)-> str | None:
    """'PROJECTS', 'Projects:' or '  skills ' -> 'Projects' / 'Skills'; any other line -> None."""
    words = line.strip().rstrip(":").strip()
    if words.lower() in HEADINGS :
        return words.capitalize()
    return None


def last_space(text: str, start:int, end: int) -> int:
    """Where the last space or line break between start and end is; -1 if none."""
    return max(text.rfind(" ", start, end), text.rfind("\n", start, end))


def cut_by_size(text: str, size: int = SIZE, overlap: int = OVERLAP) -> list[str]:
    """Pieces of about `size` characters, cut at a space; each repeats ~`overlap` characters of the one before."""
    text = text.strip()
    if len(text) <= size:
        return [text] if text else []
    pieces, start = [], 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            space = last_space(text, start + size // 2, end)    # end on a whole word
            if space != -1:
                end = space
        pieces.append(text[start:end].strip())
        if end >= len(text):
            break
        start = end - overlap                                    # step back for the overlap
        space = last_space(text, start - 30, start)             # start on a whole word too
        if space != -1:
            start = space + 1
    return pieces


def sections(text: str) -> list[tuple[str | None, str]]:
    """(heading, body) in reading order. Text before the first heading has heading None; empty sections are dropped."""
    found, heading, lines = [], None, []
    for line in text.splitlines():
        new = heading_of(line)
        if new:
            found.append((heading, "\n".join(lines).strip()))    # close the section so far
            heading, lines = new, []                          # and open the new one
        else:
            lines.append(line)
    found.append((heading, "\n".join(lines).strip()))            # the last section
    return [(h, body) for h, body in found if body]


def chunk_text(text: str) -> list[Chunk]:
    """The chunks of a resume or JD, in reading order. No headings at all = one long section, cut by size."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")       # PDFs give \r\n
    text = re.sub(r"[ \t]+", " ", text)                         # and runs of spaces
    chunks = []
    for heading, body in sections(text):
        if len(body) <= MAX_SECTION:
            chunks.append(Chunk(heading, body))
        else:
            chunks.extend(Chunk(heading, piece) for piece in cut_by_size(body))
    return chunks
