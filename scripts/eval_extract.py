"""
Measure the extractor on real samples: what it gets right, what it gets wrong.

    python scripts/eval_extract.py C:\\Users\\HP\\Desktop\\ai-samples

The folder holds the samples and answers.json, the right answer for each one.
Keep that folder out of the project: it has real people's details.

Each sample is read by the AI and compared with its answer, field by field.
Names, companies and job details match loosely (case, spaces and dashes are
ignored); emails and phones must match exactly. Extra contacts the AI found
(a commenter, the viewer's own profile) are counted as mistakes too.
"""
import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # so "app" can be imported
from app.ai.extractor import extract
from app.ai.inputs import from_files, from_text


def loose(value) -> str:
    """'Baner,  Pune' and 'baner, pune' are the same; so are '1–2 Years' and '1-2 years'."""
    if value is None:
        return ""
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def same(expected, found) -> bool:
    if not expected:
        return not found
    return bool(found) and (loose(expected) in loose(found) or loose(found) in loose(expected))


def score(answer: dict, extraction) -> dict:
    """Compares one sample; returns the checks (field, expected, found, ok) and the extra contacts."""
    checks = [("company", answer["company"], extraction.company, same(answer["company"], extraction.company))]
    found = list(extraction.contacts)
    for expected in answer["contacts"]:
        # The same person: same email, or else the same name
        match = next((c for c in found if expected["email"] and c.email == expected["email"]), None)
        match = match or next((c for c in found if expected["name"] and same(expected["name"], c.name)), None)
        if match:
            found.remove(match)
        for field in ["name", "email", "phone"]:
            value = getattr(match, field) if match else None
            ok = value == expected[field] if field != "name" else same(expected[field], value)
            checks.append((f"{expected['name'] or expected['email']}: {field}", expected[field], value, ok))
    job = extraction.job
    if answer["job"]:
        for field in ["title", "location", "experience"]:
            value = getattr(job, field) if job else None
            checks.append((f"job {field}", answer["job"][field], value, same(answer["job"][field], value)))
    else:
        checks.append(("job", None, job.title if job else None, job is None))
    return {"checks": checks, "extra": [c.name or c.email for c in found]}


def main(folder: Path) -> None:
    answers = json.loads((folder / "answers.json").read_text(encoding="utf-8"))
    report, right, total, extras = [], 0, 0, 0
    for name, answer in answers.items():
        if "text" in answer:
            source = from_text((folder / answer["text"]).read_text(encoding="utf-8"))
        else:
            source = from_files([(f, (folder / f).read_bytes()) for f in answer["files"]])
        print(f"\n== {name} ({source.kind}) ...", flush=True)
        result = extract(source)
        marks = score(answer, result.extraction)
        for field, expected, found, ok in marks["checks"]:
            print(f"  {'ok ' if ok else 'BAD'} {field:<34} expected {expected!r:<34} got {found!r}")
        for extra in marks["extra"]:
            print(f"  BAD extra contact (not an HR of this post): {extra!r}")
        good = sum(ok for *_, ok in marks["checks"])
        right, total, extras = right + good, total + len(marks["checks"]), extras + len(marks["extra"])
        print(f"  {good}/{len(marks['checks'])} right, {len(marks['extra'])} extra, "
              f"{result.tokens_in} tokens in, {result.seconds} s, warnings: {result.warnings or 'none'}")
        report.append({"sample": name, "kind": result.source_kind, "right": good, "of": len(marks["checks"]),
                       "extra": marks["extra"], "seconds": result.seconds, "tokens_in": result.tokens_in,
                       "warnings": result.warnings, "raw": result.raw})

    print(f"\nTotal: {right}/{total} fields right ({100 * right // max(total, 1)}%), {extras} extra contacts")
    # The report has real details, so it goes next to the samples, not into the project
    saved = folder / f"eval-{datetime.now():%Y%m%d-%H%M%S}.json"
    saved.write_text(json.dumps({"model": result.model, "prompt_version": result.prompt_version,
                                 "right": right, "total": total, "extra": extras, "samples": report}, indent=2))
    print("saved", saved)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python scripts/eval_extract.py SAMPLES_FOLDER")
    main(Path(sys.argv[1]))
