"""
How good the AI drafts are, on fake cases (Step 21 t1).

    (set GEMINI_API_KEY and VOYAGE_API_KEY with $env: in this terminal only)
    python scripts/eval_drafts.py

evals/drafts.json holds 5 fake jobs with resume pieces. Each case runs the real
write() (Gemini writes, Voyage checks what backs each sentence), then the same
checks the app runs on a draft, plus three more:
  problems       : check_draft + weak sentences (what the reviewer is warned about)
  leak           : contact details came back (they were scrubbed before sending)
  names_company  : the draft says which company it is for
  made_up_skills : a fact sentence names a skill the resume pieces don't have
                   (only skills app/ai/skills.py knows; "your React dashboard" isn't a fact, so it's fine)
A case passes with all four clean. 5 Gemini calls in all.
The drafts are saved to ai-runs/ (not in git); only the scores are printed.
"""
import json
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # so "app" can be imported
from app.ai.drafting import CITE, DraftReply, check_draft, clean, with_marks, write
from app.ai.scrub import scrub
from app.ai.skills import find_skills

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "evals" / "drafts.json"
PAUSE = 20                          # seconds between cases: Voyage's free plan allows 3 requests a minute


def score(case: dict, result: dict) -> dict:
    """The checks for one draft, the way draft_service builds and checks it."""
    reply = DraftReply(subject=result["subject"], sentences=result["sentences"])
    body = with_marks(reply, result["sources"])
    problems = result["weak"] + check_draft(body, case["pieces"])
    text = result["subject"] + "\n" + clean(body)               # what HR would read
    leak = scrub(text, [case["name"]]) != text
    names_company = case["company"].lower() in text.lower()
    facts = " ".join(s["text"] for s in result["sentences"] if s["states_fact"])          # what the draft claims
    made_up_skills = sorted(find_skills(facts) - find_skills(" ".join(p["text"] for p in case["pieces"])))
    return {"id": case["id"], "problems": problems, "leak": leak, "names_company": names_company,
            "made_up_skills": made_up_skills,
            "cited": len(set(CITE.findall(body))), "words": len(text.split()) - len(result["subject"].split()),
            "seconds": result["seconds"],
            "passed": not problems and not leak and names_company and not made_up_skills}


def main() -> None:
    cases = json.loads(DATA.read_text(encoding="utf-8"))["cases"]
    rows, drafts, model = [], [], None
    for i, case in enumerate(cases):
        if i:
            time.sleep(PAUSE)
        print(f"\n== {case['id']} ...", flush=True)
        try:
            result = write(case["title"], case["company"], case["jd"], case["pieces"], names=[case["name"]])
        except Exception as error:                              # one failed case shouldn't stop the rest
            print(f"   FAILED: {type(error).__name__}")
            rows.append({"id": case["id"], "passed": False, "error": type(error).__name__})
            continue
        row, model = score(case, result), result["model"]
        rows.append(row)
        drafts.append({"id": case["id"], **result})
        print(f"   {'PASS' if row['passed'] else 'FAIL'}  cited {row['cited']}, {row['words']} words, "
              f"{row['seconds']} s, leak {row['leak']}, company named {row['names_company']}, "
              f"made-up skills {row['made_up_skills'] or '-'}")
        for problem in row["problems"]:
            print(f"   - {problem}")

    passed = sum(r["passed"] for r in rows)
    done = [r for r in rows if "error" not in r]
    print(f"\nPassed {passed}/{len(rows)}, leaks {sum(r['leak'] for r in done)}, "
          f"made-up skills {sum(len(r['made_up_skills']) for r in done)}, "
          f"weak or wrong {sum(len(r['problems']) for r in done)}, "
          f"avg {sum(r['seconds'] for r in done) / max(len(done), 1):.1f} s, model {model}")
    folder = ROOT / "ai-runs"
    folder.mkdir(exist_ok=True)
    saved = folder / f"drafts-eval-{datetime.now():%Y%m%d-%H%M%S}.json"
    saved.write_text(json.dumps({"model": model, "rows": rows, "drafts": drafts}, indent=2), encoding="utf-8")
    print("saved", saved)


if __name__ == "__main__":
    main()