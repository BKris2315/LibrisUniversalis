import sqlite3
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory

from . import books, editions, models


@dataclass(frozen=True)
class Job:
    path: Path
    source: str
    target: str
    model: str = "opus"
    device: str = "auto"
    fmt: str = "epub"
    output: Path | None = None
    weights: Path | None = None
    overwrite: bool = False
    resume: bool = False
    confirmed: tuple[Path, ...] = ()


def output_paths(job):
    path = job.path.resolve(strict=True)
    folder = job.output or path.parent
    return [
        folder / f"{path.stem}.{suffix}.{job.fmt}"
        for suffix in (job.target, f"{job.source}-{job.target}.bilingual")
    ]


def conflicts(job, targets):
    existing = []
    for dest in targets:
        if dest.exists():
            if dest.samefile(job.path) or not dest.is_file():
                raise FileExistsError(
                    f"Cannot replace the source book or a folder: {dest}"
                )
        elif not dest.is_symlink():
            continue
        if not job.overwrite and dest not in job.confirmed:
            existing.append(dest)
    return tuple(existing)


def confirm_outputs(job, ask):
    existing = conflicts(job, output_paths(job))
    if not existing:
        return job
    if not ask(existing):
        return None
    return replace(job, confirmed=existing)


def check_outputs(job, targets):
    existing = conflicts(job, targets)
    if existing:
        raise FileExistsError(f"File already exists: {existing[0]}")


def convert(job, progress=lambda done, total, msg: None, cancelled=lambda: False):
    if job.source == job.target:
        raise ValueError("Choose two different languages.")
    if models.external(job.model) and (job.weights or job.device != "auto"):
        raise ValueError("Set device and weights in the local server for this model.")
    if job.fmt not in books.OUTPUTS:
        raise ValueError(f"Unknown output format: {job.fmt}")
    if job.fmt in books.CALIBRE_OUTPUTS:
        books.converter("ebook-convert")
    path = job.path.resolve(strict=True)
    folder = job.output or path.parent
    folder.mkdir(parents=True, exist_ok=True)
    targets = output_paths(job)
    check_outputs(job, targets)
    progress(0, 0, "Reading book…")
    paragraphs = list(books.read_book(path, job.source))
    metadata = books.metadata(path)
    lines = [sentence for p in paragraphs for sentence in p.sentences]
    if not lines:
        raise ValueError("No readable text. Scanned pages need OCR first.")
    progress(0, len(lines), "Preparing translation…")
    cache = folder / ".libris.sqlite" if job.resume else ":memory:"
    db = sqlite3.connect(cache)
    translations = {}
    try:
        db.execute(
            "CREATE TABLE IF NOT EXISTS translations (profile TEXT, original TEXT, result TEXT, PRIMARY KEY(profile,original))"
        )
        profile = repr(
            (
                job.model,
                job.source,
                job.target,
                job.weights.resolve() if job.weights else None,
            )
        )
        translate = None
        for index, line in enumerate(lines, 1):
            if cancelled():
                raise InterruptedError("Translation cancelled.")
            key = (profile, line)
            row = db.execute(
                "SELECT result FROM translations WHERE profile=? AND original=?", key
            ).fetchone()
            if row:
                result = row[0]
            else:
                if translate is None:
                    translate = (
                        models.server
                        if models.external(job.model)
                        else models.transformer
                    )(job)
                result = models.translate_full(line, translate)
                with db:
                    db.execute(
                        "INSERT OR REPLACE INTO translations VALUES (?,?,?)",
                        (*key, result),
                    )
            translations[line] = result
            progress(index, len(lines), f"{line}\n{result}")
    finally:
        db.close()
    if cancelled():
        raise InterruptedError("Translation cancelled.")
    progress(len(lines), len(lines), "Writing editions…")
    with TemporaryDirectory(dir=folder) as temp:
        for i, dest in enumerate(targets):
            editions.render(
                Path(temp) / dest.name,
                paragraphs,
                translations,
                job.source,
                job.target,
                bool(i),
                metadata,
            )
        # Another process may have created an edition during translation.
        check_outputs(job, targets)
        for dest in targets:
            (Path(temp) / dest.name).replace(dest)
    return targets
