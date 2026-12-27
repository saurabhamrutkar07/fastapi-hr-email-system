# Evals: measuring the AI parts (Step 21 t1)

Everything in this folder is **fake** (made-up people and companies, `example.com`),
so it can live in git. Real samples stay outside the repo (`Desktop\ai-samples`).

| Script | Measures | Data | AI calls |
|---|---|---|---|
| `scripts/eval_skills.py` | How many real skills the skill finder misses: the plain list, or `--ai` (skill extraction) | `skills.json`: 10 JDs, 127 labelled skills | none; `--ai`: 10 Gemini |
| `scripts/eval_drafts.py` | How safe and grounded the AI email drafts are | `drafts.json`: 5 jobs + resume pieces | 5 Gemini + ~5 Voyage |
| `scripts/eval_extract.py` (Step 17) | The screenshot/text extractor, field by field | real samples, kept outside the repo | 1 vision call per sample (laptop model, or Gemini with `VISION_PROVIDER`) |

Tests for the scripts themselves: `tests/test_eval_scripts.py`, `tests/test_eval_extract.py` (no AI).

## How to run

```powershell
python scripts/eval_skills.py                 # the plain list: instant, free
python scripts/eval_skills.py --ai            # the AI + the code's check: 10 Gemini calls (key as below)

$env:GEMINI_API_KEY = "..."                   # this terminal only, never in a file
$env:VOYAGE_API_KEY = "..."
python scripts/eval_drafts.py                 # ~2 min (20 s pause between cases for Voyage's 3 requests/minute)

# The same evals on the laptop model (Ollama running, qwen2.5vl:7b): no Gemini calls
$env:DRAFT_PROVIDER = "ollama"                # drafts and skill extraction both read this
python scripts/eval_drafts.py; python scripts/eval_skills.py --ai
Remove-Item Env:DRAFT_PROVIDER                # back to Gemini; never leave it set

# The extractor on Gemini (default is the laptop model)
$env:VISION_PROVIDER = "gemini"
python scripts/eval_extract.py C:\Users\HP\Desktop\ai-samples\cropped
Remove-Item Env:VISION_PROVIDER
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

### Skill extraction (`eval_skills.py --ai`, Step 21)

The AI reads each job's skills once (`app/ai/skill_extraction.py`); the code keeps only
skills written in the JD, gives known ones the list's name, and adds what the list finds.

| Finder | Missed | Extra |
|---|---|---|
| Plain list | 58/127 (46%) | 2 |
| AI, prompt v1 | 21/127 (17%) | 17 |
| AI, prompt v2 + the list's skills added | 4/127 (3%) | 5 |
| **Final: + a version after a name counts** | **2/127 (2%)** | **7** |

- v1's misses were mostly names: "Apache Spark", "Core Java", "Selenium WebDriver", "HTML5"
  were saved as written, so a resume saying "Spark" would have shown Spark as missing.
  It also skipped practices (REST APIs, CI/CD, unit testing, ML, RAG), which the list catches.
- v2: the prompt asks for the shortest common name without a version, cloud services with
  their cloud, and counts practices; the list's skills are added to what the AI found;
  "Go" is saved as the list's Golang, so the word "go" in a resume never matches it.
- v2's 4 misses: HTML and CSS (the JD wrote "HTML5, CSS3" and the check didn't accept that),
  "AWS Lambda" (the JD wrote "AWS (Lambda, SQS)"), and "Hugging Face" (saved as "Hugging Face
  Transformers"). Extras are close to right: Redux Toolkit, vector databases, Git (from GitHub
  Actions), SQL (from SQL Server).
- Then a version right after a name counts ("HTML5" has HTML, "Python3" has Python;
  "JavaScript" still has no Java). That also helps the plain list (now 56/127, 44%) and
  finding skills in a resume. Tests: `tests/test_skills.py`.
- **Final run (2026-12-26): 2/127 missed (2%), 8 of 10 JDs with nothing missed.** The 2 left are
  "AWS Lambda" and "Hugging Face" (written another way). The 7 extras are real sub-skills
  (IAM, VPC, Google Play, Hugging Face Transformers, vector databases) or close (Git from
  GitHub Actions, SQL from SQL Server); nothing made up, no "Go" or "Agile".

## Local model vs API (Step 21 t2, 2026-12-27)

The same three evals on the laptop model (`qwen2.5vl:7b` through Ollama, 16 GB laptop)
and on the API (`gemini-3.5-flash-lite`, free plan). `GeminiProvider` can read images now
(one inline PNG part per image, then the text), so the extractor could be compared too.

| Job | Gemini (API) | qwen2.5vl:7b (laptop) |
|---|---|---|
| **Read HR posts** (4 cropped LinkedIn screenshots, 28 fields) | 25/28, 0 extra contacts, **4.6 s** a post | 25/28, 0 extra contacts, ~205 s a post |
| **Drafts** (5 cases) | **4/5 passed**, 0 leaks, 0 made-up skills, **2.1 s** | 2/5 passed, 0 leaks, 4 made-up skills, 75 s |
| **Skills** (10 JDs, 127 skills) | **2/127 missed (2%)**, 7 extra | 6/127 missed (5%), 8 extra |
| Privacy | Free plan: Google may keep what we send | Nothing leaves the laptop |
| Cost | Free (daily limits) | Free, but the laptop must be on |
| Runs on the server? | Yes | No: the t3.small has 2 GB, the 7b model needs ~6 GB |

What the numbers hide:

- **HR posts:** the same score, different mistakes. The 7b model missed 2 names (the email
  was right, so the mail still arrives). Gemini dropped one character from an email's domain:
  it looks real, passes review easily and would bounce. For text and text PDFs `not_in_text`
  catches that (the email must be in the text); for a screenshot there is no text to check.
- **Drafts:** the 7b model claimed React, Redux, Tailwind CSS and TypeScript in the poor-fit
  case (the resume has none of them), and wrote 65 words. Its other two fails cited the wrong
  piece for a true number (`11`, `8.4`), and 7 sentences were weakly supported. It is a vision
  model, not a writer. 0 leaks on both: the scrub and the leak check don't depend on the model.
- **Skills:** an easy job (find words written in the JD), and the code checks every skill and
  adds the list's, so the small model does nearly as well. Its extra misses were less common
  names (SQS, React Query, PySpark, Bitrise).
- **Scrub:** drafts and skills send scrubbed text (no emails, phones, links or the user's name).
  A screenshot or a PDF of an HR post can't be scrubbed: the contact details are what we
  want read.

**Decisions:**

- Drafts and skill extraction stay on Gemini, on the server.
- HR extraction (screenshots, PDFs, text) moves to Gemini on the server too (tracker s21-t8):
  about 5 s instead of minutes, and it works with the laptop off. Users are told in the
  consent card (terms v2) that what they upload goes to Google Gemini; a daily upload limit
  saves the free quota; the review page asks the user to check emails read from a screenshot.
- Self-hosting a bigger model is a Step 23 design note (it needs a GPU or a bigger server).

## Limits

- 5 draft cases, 10 JDs and 4 HR posts are small: these numbers show direction, not precision.
- `made_up_skills` in `eval_drafts.py` still uses the plain list; it could use the AI's skills (one more Gemini call per case).
- Gemini gives a different draft each run; run `eval_drafts.py` again before trusting a change.
