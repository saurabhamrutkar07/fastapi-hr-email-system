"""
Read screenshots, a PDF or pasted text with the AI, check each HR contact in
the terminal, and save the ones you approve through ColdReach's API.

    python scripts/review_extract.py card.png               (saves to the local backend)
    python scripts/review_extract.py post.png --live        (saves to saurabhamrutkar.com)
    python scripts/review_extract.py --text "We're hiring at ..."

Nothing is saved without your OK. Your password is asked only when there is
something to save, and is never stored.
"""
import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # so "app" can be imported
from app.ai.api_client import LIVE_URL, LOCAL_URL, APIError, ColdReachAPI
from app.ai.extractor import extract, save_run
from app.ai.inputs import from_files, from_text
from app.ai.review import FIELDS, Draft, drafts, edit


def show(number: int, total: int, draft: Draft) -> None:
    print(f"\nHR {number} of {total}")
    for label, value in [("name", draft.name), ("email", draft.email), ("title", draft.title),
                         ("company", draft.company), ("phone", draft.phone)]:
        print(f"  {label:<8} {value or '-'}")
    for problem in draft.problems():
        print(f"  ! {problem}")


def review(all_drafts: list[Draft], ask=input) -> list[Draft]:
    """Asks about each contact: save, edit or skip. Returns the ones to save."""
    approved = []
    for number, draft in enumerate(all_drafts, 1):
        while True:
            show(number, len(all_drafts), draft)
            choice = ask("[s]ave, [e]dit or s[k]ip? ").strip().lower()
            if choice == "s":
                if draft.problems():
                    print("  Fix the problems first (e to edit), or skip it.")
                    continue
                approved.append(draft)
                break
            if choice == "k":
                break
            if choice == "e":
                field = ask(f"  Which field ({', '.join(FIELDS)})? ").strip().lower()
                if field not in FIELDS:
                    print(f"  Choose one of: {', '.join(FIELDS)}")
                    continue
                for warning in edit(draft, field, ask(f"  New {field} (empty to clear): ")):
                    print(f"  ! {warning}")
    return approved


def main(argv: list[str], ask=input, secret=getpass.getpass, api_class=ColdReachAPI) -> None:
    parser = argparse.ArgumentParser(description="Read HR contacts with the AI, review them, save the approved ones")
    parser.add_argument("files", nargs="*", help="screenshots of one post, or one PDF")
    parser.add_argument("--text", help="text copied from a post")
    parser.add_argument("--live", action="store_true", help="save to saurabhamrutkar.com instead of the local backend")
    args = parser.parse_args(argv)
    if bool(args.files) == bool(args.text):
        parser.error("give files or --text, not both")

    try:
        if args.text:
            source = from_text(args.text)
        else:
            source = from_files([(Path(p).name, Path(p).read_bytes()) for p in args.files])
    except (ValueError, OSError) as error:
        sys.exit(f"Can't read the input: {error}")

    print("Reading with the AI (a screenshot takes 1-2 minutes on the laptop)...")
    result = extract(source)
    save_run(result, args.files or "text")
    for warning in result.warnings:
        print(f"! {warning}")
    job = result.extraction.job
    if job:
        print(f"\nJob in this post (not saved here; add it on the Jobs page): {job.title or '-'}, "
              f"{job.location or '-'}, {job.experience or '-'}, skills: {', '.join(job.skills) or '-'}")

    to_save = review(drafts(result.extraction), ask)
    if not to_save:
        print("\nNothing to save.")
        return

    url = LIVE_URL if args.live else LOCAL_URL
    if args.live and ask(f"\nAdd {len(to_save)} contact(s) to the LIVE site ({url})? Type yes: ").strip() != "yes":
        print("Nothing saved.")
        return

    api = api_class(url)
    try:
        me = api.login(ask(f"\nColdReach email ({url}): ").strip(), secret("Password: "))
    except APIError as error:
        sys.exit(str(error))
    print(f"Signed in as {me['name']} ({me['role']})")

    saved = 0
    for draft in to_save:
        try:
            reply = api.add_contact(draft.payload())
        except APIError as error:
            print(f"  x {draft.name}: {error}")
            continue
        saved += 1
        what = f"merged into existing contact #{reply['contact_id']}" if reply["merged"] else "added"
        print(f"  + {draft.name}: {what}")
    print(f"\nSaved {saved} of {len(to_save)} to {url}")


if __name__ == "__main__":
    main(sys.argv[1:])