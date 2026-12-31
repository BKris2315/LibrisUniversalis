"""Command line interface."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from .books import OUTPUTS
from .core import Job, confirm_outputs, convert
from .models import DEVICES, LANGUAGES, MODELS


def main() -> None:
    """Parse the command line and run the chosen command."""
    parser = argparse.ArgumentParser(
        prog="libris", description="Translate a book into two reading editions."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("gui")
    commands.add_parser("list")
    commands.add_parser("library", help="Launch Libris Reader at the file list")
    bundle = commands.add_parser(
        "pack", help="Export the shelf for Libris Reader on another device"
    )
    bundle.add_argument("path", type=Path)
    bundle.add_argument("--library", type=Path, default=argparse.SUPPRESS)
    bundle.add_argument("--no-audio", dest="audio", action="store_false")
    reader = commands.add_parser("read", help="Open the local reading library")
    reader.add_argument("path", nargs="?", type=Path)
    reader.add_argument("--source", default="en")
    reader.add_argument("--target", default="es")
    reader.add_argument("--library", type=Path, default=argparse.SUPPRESS)
    reader.add_argument("--manifest", type=Path, help="Book2Speech manifest.json")
    reader.add_argument("--narration", help="Language of the chapter recordings")
    reader.add_argument(
        "--freedict", type=Path, help="FreeDict source archive for this direction"
    )
    reader.add_argument(
        "--model",
        choices=MODELS,
        help="Translate reader rows while keeping any audio timings",
    )
    reader.add_argument("--device", choices=DEVICES, default="auto")
    reader.add_argument("--weights", type=Path)
    reader.add_argument("--no-open", action="store_true")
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
    elif command in ("library", "pack"):
        from . import portable

        try:
            if command == "library":
                portable.launch()
            else:
                print(portable.export(**args))
        except Exception as error:
            parser.exit(1, f"{error}\n")
    elif command == "read":
        import webbrowser

        from .reader import prepare

        no_open = args.pop("no_open")
        try:
            index = prepare(**args)
        except Exception as error:
            parser.exit(1, f"Could not load reader — {error}\n")
        print(index)
        if not no_open:
            from .live import reader_url

            webbrowser.open(reader_url(index))
    elif command == "gui":
        from .gui import launch

        launch()
    else:

        def progress(done: int, total: int, msg: str) -> None:
            """Redraw the progress line on stderr."""
            print(
                f"\r{done}/{total} "
                + (msg if "\n" not in msg else "Translating…")
                + " " * 12,
                end="",
                file=sys.stderr,
                flush=True,
            )

        def ask_overwrite(paths: Sequence[Path]) -> bool:
            """Ask in the terminal before replacing existing editions."""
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
