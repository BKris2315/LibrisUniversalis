"""Portable offline shelf exports and the standalone desktop reader."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname
from zipfile import ZipFile

from . import reader
from .typedefs import Progress


def export(
    path: Path,
    library: Path = reader.LIBRARY,
    audio: bool = True,
    progress: Progress = lambda message: None,
) -> Path:
    """Bundle shelf data with relative, de-duplicated audio references."""
    shelf = json.loads((library / "library.json").read_text(encoding="utf-8"))
    files = {}

    def include(uri: str) -> str:
        url = urlsplit(uri)
        if url.netloc or url.scheme not in ("", "file"):
            raise ValueError("Only local audio can be exported")
        source = (library / url2pathname(url.path)).resolve(strict=True)
        suffix = source.suffix.lower()
        if suffix not in (
            ".mp3",
            ".wav",
            ".m4a",
            ".mp4",
            ".aac",
            ".ogg",
            ".opus",
            ".flac",
        ):
            raise ValueError("Expected audio files in the library")
        return files.setdefault(source, f"audio/{len(files)}{suffix}")

    for book in shelf["books"].values():
        for c in book["chapters"]:
            c["audio"] = {k: include(v) for k, v in c["audio"].items()} if audio else {}
            if not audio:
                c.pop("timings", None)
            for row in c["rows"]:
                if len(row) > 3:
                    if audio:
                        row[3][0] = include(row[3][0])
                    else:
                        del row[3:]
    with path.open("xb") as out:
        try:
            with ZipFile(out, "w", allowZip64=False) as archive:
                archive.writestr(
                    "library.json",
                    json.dumps(shelf, ensure_ascii=False, separators=(",", ":")),
                )
                for source, name in files.items():
                    with source.open("rb") as src, archive.open(name, "w") as dest:
                        while block := src.read(1024 * 1024):
                            progress(f"Packing {name}…")
                            dest.write(block)
        except Exception:
            out.close()
            path.unlink(missing_ok=True)
            raise
    return path


def launch() -> None:
    """Open the reader as an app window, or in the default browser."""
    index = reader.prepare()
    from .live import reader_url

    url = reader_url(index, "library")
    candidates = ["google-chrome", "chromium", "chromium-browser", "msedge", "chrome"]
    if os.name == "nt":
        for env in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            if env in os.environ:
                for exe in (
                    "Microsoft/Edge/Application/msedge.exe",
                    "Google/Chrome/Application/chrome.exe",
                ):
                    candidates.append(str(Path(os.environ[env]) / exe))
    for name in candidates:
        binary = shutil.which(name)
        if binary:
            subprocess.Popen([binary, "--app=" + url])
            return
    webbrowser.open(url)
