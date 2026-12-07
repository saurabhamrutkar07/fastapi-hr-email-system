"""
Try the extractor from the terminal, with the model VISION_PROVIDER picks.

    python scripts/try_extract.py card.png
    python scripts/try_extract.py post1.png post2.png    (one post, many screenshots)
    python scripts/try_extract.py jd.pdf
    python scripts/try_extract.py --text "We're hiring at ..."

Prints the checked result and the warnings, and saves the raw reply with the
model name and prompt version in ai-runs/ (kept out of git) to compare later.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # so "app" can be imported
from app.ai.extractor import extract, save_run
from app.ai.inputs import from_files, from_text


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(description="Read HR contacts and a job from screenshots, a PDF or text")
    parser.add_argument("files", nargs="*", help="screenshots of one post, or one PDF")
    parser.add_argument("--text", help="text copied from a post")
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

    result = extract(source)

    print(result.extraction.model_dump_json(indent=2))
    print("warnings:", result.warnings or "none")
    print(f"{result.source_kind}: {result.tokens_in} tokens in, {result.tokens_out} out, {result.seconds} s")

    print("saved", save_run(result, args.files or "text"))


if __name__ == "__main__":
    main(sys.argv[1:])
