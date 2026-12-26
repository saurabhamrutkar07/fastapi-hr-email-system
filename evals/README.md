# Evals: measuring the AI parts (Step 21 t1)

Everything in this folder is **fake** (made-up people and companies, `example.com`),
so it can live in git. Real samples stay outside the repo (`Desktop\ai-samples`).

| Script | Measures | Data | AI calls |
|---|---|---|---|
| `scripts/eval_skills.py` | How many real skills the rule-based skill list (`app/ai/skills.py`) misses | `skills.json`: 10 JDs, 127 labelled skills | none |
| `scripts/eval_drafts.py` | How safe and grounded the AI email drafts are | `drafts.json`: 5 jobs + resume pieces | 5 Gemini + ~5 Voyage |
| `scripts/eval_extract.py` (Step 17) | The screenshot/text extractor, field by field | real samples, kept outside the repo | 1 vision call per sample |

Tests for the scripts themselves: `tests/test_eval_scripts.py`, `tests/test_eval_extract.py` (no AI).

## How to run

```powershell
python scripts/eval_skills.py                 # instant, free

$env:GEMINI_API_KEY = "..."                   # this terminal only, never in a file
$env:VOYAGE_API_KEY = "..."
python scripts/eval_drafts.py                 # ~2 min (20 s pause between cases for Voyage's 3 requests/minute)
```

`eval_drafts.py` prints only scores; the draft texts go to `ai-runs/` (git-ignored).

## What each draft is checked for

A draft passes only if all of these are clean:

- **problems**: the app's own `check_draft` (at least 2 resume pieces cited, every number is in the piece its sentence cites, 80-200 words) plus weak sentences (support under 0.72).
- **leak**: running `scrub` on the draft changes it, i.e. a name, email, phone or link came back.
- **names_company**: the draft says which company it is for.
- **made_up_skills**: a fact sentence names a skill the resume pieces don't have. Only sentences the model marks as facts count, so "your Kubernetes setup" is fine.

## Results, 2026-12-26

### Skill list (`eval_skills.py`)

- **Missed 58 of 127 real skills (46%)**, 2 extra. The agreed limit was 30%.
- 55 of the misses are skills the list doesn't have at all (Jenkins, Spark, Pandas, Selenium, PyTorch, Firebase...); only 3 are spelling (`HTML5`, `CSS3`, and `Go`, which is left out on purpose).
- The 2 extras are close to right: `GitHub Actions` → Git, `SQL Server` → SQL.
- The Python-backend JD alone missed 2 of 16 (13%); the other roles (Java, QA, data, ML, Android) missed far more.
- Bias to keep in mind: the same person wrote the JDs and the labels, and put off-list skills in on purpose.
- **Decision:** AI skill extraction (tracker s23-t3) moved into Step 21.

### Drafts (`eval_drafts.py`, `gemini-3.5-flash-lite`)

| Case | Result | Note |
|---|---|---|
| python-backend | pass | |
| java-partial | fail | one weak sentence (0.68): a short true sentence, matched to the skills piece. A false alarm |
| poor-fit (backend resume, React job) | pass | no React/TypeScript claimed: the draft stayed with the resume. Truthful, but it doesn't say why the person fits a frontend job |
| data-engineer | pass | many numbers, all correct |
| fresher | pass | |

- **4/5 passed, 0 leaks, 0 made-up numbers, 0 made-up skills, average 2.1 s a draft.**
- The one fail was a false alarm: very short sentences get low support scores. `SUPPORT_MIN` stays 0.72 (set with `scripts/support_calibration.py`; 5 cases are too few to move it).

### Bug found while testing

`NUMBER` in `app/ai/drafting.py` read the `5` at the end of `p95` and the `80` in `800ms` as numbers.
A made-up "5 million" next to a resume that said "p95" was not caught, and a true "800ms" was flagged.
Fixed: no digit is allowed right before or after a number (tests in `tests/test_drafting.py`).
A number glued to its unit (`800ms`) is now not checked at all: no check is better than a false alarm.

## Limits

- 5 draft cases and 10 JDs are small: these numbers show direction, not precision.
- `made_up_skills` only knows the skills in `app/ai/skills.py` (which misses 46%). After AI skill extraction it should use the new skill finder.
- Gemini gives a different draft each run; run `eval_drafts.py` again before trusting a change.
