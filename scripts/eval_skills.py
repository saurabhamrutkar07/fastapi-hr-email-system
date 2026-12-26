"""
How many real skills the rule-based skill list misses (Step 21 t1).

    python scripts/eval_skills.py

evals/skills.json holds fake JDs, each with the skills a person sees in it.
find_skills() (app/ai/skills.py) reads each JD, and we compare:
  missed : a real skill of the JD that the list didn't find
           - new      : SKILLS has no such skill (Spark, Jenkins...)
           - written  : SKILLS has it, but the JD wrote it another way ("Go", "HTML5")
  extra  : found, but not a skill of this JD
Miss rate = missed / all real skills. Above LIMIT we talk about AI skill extraction (s23-t3).
No AI here: same answer every run, nothing leaves the laptop.
"""

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))    # so "app" can be imported
from app.ai.skills import SKILLS, find_skills

DATA = Path(__file__).resolve().parent.parent / "evals" / "skills.json"
LIMIT = 0.30                          # agreed in Step 21: more than 30% missed = the list isn't enough


def score(text: str, real: set[str]) -> dict:
    """One JD: what list found, what it missed (and why), what it found by mistake."""
    found = find_skills(text)
    missed = real - found
    return {
        "found": found,
        "missed_written": {s for s in missed if s in SKILLS},
        "missed_new": {s for s in missed if s not in SKILLS},
        "extra": found - real,
    }


def main() -> None:
    jds = json.loads(DATA.read_text(encoding="utf-8"))["jds"]
    real_total = missed_total = extra_total = 0
    misses = Counter()                                          # skill -> how many JDs missed it
    for jd in jds:
        real = set(jd["skills"])
        result = score(jd["text"], real)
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
    print("Missed most:", ", ".join(f"{s} ({n})" for s, n in misses.most_common(8)))
    if rate > LIMIT:
        print(f"Above {LIMIT:.0%}: ask about moving AI skill extraction (s23-t3) into Step 21")
    else:
        print(f"Within {LIMIT:.0%}: the list is enough for now")


if __name__ == "__main__":
    main()
