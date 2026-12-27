import argparse
import sys
from pathlib import Path

from .books import OUTPUTS
from .core import Job, confirm_outputs, convert
from .models import DEVICES, LANGUAGES, MODELS


def main():
    parser = argparse.ArgumentParser(
        prog="libris", description="Translate a book into two reading editions."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("gui")
    commands.add_parser("list")
    sub = commands.add_parser("translate")
    sub.add_argument("path", type=Path)
    sub.add_argument("--source", required=True, choices=LANGUAGES)
    sub.add_argument("--target", required=True, choices=LANGUAGES)
    sub.add_argument("--model", choices=MODELS, default="opus")
    sub.add_argument("--device", choices=DEVICES, default="auto")
    sub.add_argument("--format", dest="fmt", choices=OUTPUTS, default="epub")
    sub.add_argument("--output", type=Path, help="Output directory")
    sub.add_argument("--weights", type=Path, help="Local Transformers model directory")
    sub.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace existing editions without asking",
    )
    sub.add_argument(
        "--resume",
        action="store_true",
        help="Save and reuse plaintext sentence pairs in .libris.sqlite",
    )
    args = vars(parser.parse_args())
    command = args.pop("command")
    if command == "list":
        for key, desc in MODELS.items():
            print(key, desc)
        for key, (name, _) in LANGUAGES.items():
            print(key, name)
    elif command == "gui":
        from .gui import launch

        launch()
    else:

        def progress(done, total, msg):
            print(
                f"\r{done}/{total} "
                + (msg if "\n" not in msg else "Translating…")
                + " " * 12,
                end="",
                file=sys.stderr,
                flush=True,
            )

        def ask_overwrite(paths):
            print("Existing editions:", *paths, sep="\n", file=sys.stderr)
            print("Overwrite these files? [y/N] ", end="", file=sys.stderr, flush=True)
            return sys.stdin.readline().strip().lower() in {"y", "yes"}

        try:
            job = Job(**args)
            if sys.stdin.isatty() and not job.overwrite:
                job = confirm_outputs(job, ask_overwrite)
                if job is None:
                    parser.exit(1, "Cancelled. Files unchanged.\n")
            paths = convert(job, progress)
        except KeyboardInterrupt:
            parser.exit(130, "\nCancelled.\n")
        except Exception as error:
            parser.exit(1, f"\n{error}\n")
        print(file=sys.stderr)
        print(*paths, sep="\n")


if __name__ == "__main__":
    main()
