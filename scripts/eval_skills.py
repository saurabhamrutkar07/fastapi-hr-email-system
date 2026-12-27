"""
How many real skills the skill finder misses (Step 21 t1; --ai since the skill extraction).

    python scripts/eval_skills.py           the plain list (app/ai/skills.py): instant, free
    python scripts/eval_skills.py --ai      the AI (app/ai/skill_extraction.py): 10 Gemini calls,
                                            GEMINI_API_KEY set with $env: in this terminal only

evals/skills.json holds fake JDs, each with the skills a person sees in it.
Each JD is read (by the list, or by the AI and the code's check), and we compare:
  missed : a real skill of the JD that wasn't found
           - new      : SKILLS has no such skill (Spark, Jenkins...)
           - written  : SKILLS has it, but the JD wrote it another way ("Go", "HTML5")
  extra  : found, but not a skill of this JD
Names are compared in any case: the AI may write "pyspark" for "PySpark".
Miss rate = missed / all real skills. Above LIMIT the finder isn't enough.
"""

import json
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))    # so "app" can be imported
from app.ai.skills import SKILLS, find_skills

DATA = Path(__file__).resolve().parent.parent / "evals" / "skills.json"
LIMIT = 0.30                          # agreed in Step 21: more than 30% missed = the finder isn't enough
PAUSE = 2                             # seconds between Gemini calls in --ai mode, to be gentle on the free plan


def score(text: str, real: set[str], found: set[str] | None = None) -> dict:
    """One JD: what was found (by the list unless `found` is given), what was missed (and why), what was found by mistake."""
    found = find_skills(text) if found is None else found
    found_lower, real_lower = {s.lower() for s in found}, {s.lower() for s in real}
    missed = {s for s in real if s.lower() not in found_lower}
    return {
        "found": found,
        "missed_written": {s for s in missed if s in SKILLS},
        "missed_new": {s for s in missed if s not in SKILLS},
        "extra": {s for s in found if s.lower() not in real_lower},
    }


def read_with_ai(text: str) -> set[str]:
    """The JD's skills as the AI reads them, after the code's check: required and bonus together."""
    from app.ai.skill_extraction import read_skills      # only --ai needs it (and the Gemini key)
    skills = read_skills("", text)["skills"]
    return set(skills["required"]) | set(skills["bonus"])


def main(ai: bool = False) -> None:
    jds = json.loads(DATA.read_text(encoding="utf-8"))["jds"]
    real_total = missed_total = extra_total = 0
    misses = Counter()                                          # skill -> how many JDs missed it
    print("Reading with", "the AI (Gemini + the code's check)" if ai else "the plain skill list")
    for i, jd in enumerate(jds):
        if ai and i:
            time.sleep(PAUSE)
        real = set(jd["skills"])
        result = score(jd["text"], real, read_with_ai(jd["text"]) if ai else None)
        missed = result["missed_written"] | result["missed_new"]
        real_total += len(real)
        missed_total += len(missed)
        extra_total += len(result["extra"])
        misses.update(missed)
        print(f"\n== {jd['id']}: found {len(real) - len(missed)}/{len(real)}")
        print(f"   missed, not in list : {sorted(result['missed_new']) or '-'}")
        print(f"   missed, written     : {sorted(result['missed_written']) or '-'}")
        print(f"   extra               : {sorted(result['extra']) or '-'}")

    rate = missed_total / real_total
    print(f"\nMissed {missed_total}/{real_total} real skills ({rate:.0%}), {extra_total} extra")
    print("Missed most:", ", ".join(f"{s} ({n})" for s, n in misses.most_common(8)) or "-")
    if rate > LIMIT:
        print(f"Above {LIMIT:.0%}: this finder misses too many skills")
    else:
        print(f"Within {LIMIT:.0%}: this finder is good enough")


if __name__ == "__main__":
    main(ai="--ai" in sys.argv)
