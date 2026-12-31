"""Isolate blocking desktop jobs and their subprocesses from Qt."""

from __future__ import annotations

import multiprocessing
import os
import signal
import subprocess
from collections.abc import Callable, Iterable, Sequence
from multiprocessing.connection import Connection
from multiprocessing.context import SpawnProcess
from pathlib import Path
from typing import Any

from .typedefs import Book, Progress


class Work:
    """A function call that can be sent to a worker process."""

    def __init__(
        self, function: Callable[..., Any], *args: Any, report: bool = False
    ) -> None:
        """Store the call. ``report`` adds a ``progress`` argument to it."""
        self.function, self.args, self.report = function, args, report

    def execute(self, progress: Callable[..., object] | None) -> Any:
        """Make the call and return its result."""
        return self.function(
            *self.args, **({"progress": progress} if self.report else {})
        )


def _child(pipe: Connection, job: Work) -> None:
    """Run a job in the worker and send back messages and the result."""
    if os.name == "posix":
        os.setsid()
    with pipe:
        try:
            result = job.execute(lambda *args: pipe.send(("progress", args)))
            pipe.send(("result", result))
        except Exception as exc:
            pipe.send(("error", str(exc) or type(exc).__name__))


def _stop(process: SpawnProcess) -> None:
    """Kill a worker together with the programs it started."""
    if not process.is_alive():
        return
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            process.kill()  # The child has not yet started its own session.
    elif os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if process.is_alive():
            process.kill()
    else:
        process.kill()


def run(
    job: Work, progress: Callable[..., object], cancelled: Callable[[], bool]
) -> Any:
    """Run a job in a separate process and return its result.

    Raises:
        InterruptedError: If ``cancelled`` returns true.
        RuntimeError: If the job fails or the worker exits early.
    """
    if cancelled():
        raise InterruptedError("Cancelled")
    ctx = multiprocessing.get_context("spawn")
    receive, send = ctx.Pipe(duplex=False)
    process = ctx.Process(target=_child, args=(send, job))
    with receive, send:
        process.start()
        send.close()
        try:
            while not cancelled():
                if not receive.poll(0.04):
                    if process.is_alive():
                        continue
                    if not receive.poll():
                        raise RuntimeError(f"Worker exited ({process.exitcode})")
                try:
                    kind, value = receive.recv()
                except EOFError as exc:
                    raise RuntimeError("Worker closed unexpectedly") from exc
                if cancelled():
                    break
                if kind == "progress":
                    progress(*value)
                elif kind == "error":
                    raise RuntimeError(value)
                else:
                    process.join(0.2)
                    return value
            raise InterruptedError("Cancelled")
        finally:
            _stop(process)
            process.join()
            process.close()


def narrate(
    book: Book,
    lang: str,
    program: str,
    engine: str,
    voice: str,
    indices: Iterable[int],
    progress: Progress,
) -> Book:
    """Narrate chapters and save the shelf after each one."""
    from . import catalog, reader

    for i in indices:
        catalog.generate(book, lang, program, engine, voice, progress, selected={i})
        reader.publish(reader.LIBRARY, book)
    return book


def search(
    query: str, langs: Sequence[str], refresh: bool
) -> tuple[list[tuple[list[dict[str, Any]], int]], str]:
    """Search for books online, loading the Gutenberg catalogue if needed."""
    from . import catalog, published

    try:
        entries = catalog.gutenberg(refresh)
    except (OSError, ValueError) as exc:
        results, warning = published.find(query, langs, [])
        return results, f"Project Gutenberg is unavailable ({exc}). {warning}".strip()
    return published.find(query, langs, entries)


def recordings(query: str) -> list[dict[str, Any]]:
    """Search LibriVox by author and by title."""
    from . import catalog

    found = [*catalog.recordings(query, True), *catalog.recordings(query)]
    return list({x["id"]: x for x in found}.values())


def translate(
    book: Book,
    target: str,
    primary: str,
    model: str,
    device: str,
    weights: Path | None,
    progress: Progress,
) -> Book:
    """Translate a book and put the primary language first."""
    from . import catalog

    catalog.translate(book, target, model, device, weights, progress)
    return catalog.primary_first(book, primary)


def words(fetch: Work) -> dict[str, list[str]]:
    """Fetch a word list and read it."""
    from .catalog import wordlist

    return wordlist(fetch.execute(None))


def dictionaries(
    first: str, second: str, progress: Progress
) -> dict[str, dict[str, list[str]]]:
    """Download the dictionaries between two languages, in both directions."""
    from .catalog import freedict
    from .reader import dictionary

    result = {}
    for source, target in ((first, second), (second, first)):
        progress(f"Downloading {source.upper()} → {target.upper()}…")
        try:
            path = freedict(source, target)
        except ValueError as e:
            # One direction is enough, because lookup also searches backwards.
            error = e
            continue
        progress(f"Reading {source.upper()} → {target.upper()}…")
        result[f"{source}-{target}"] = dictionary(path)
    if not result:
        raise error
    return result
