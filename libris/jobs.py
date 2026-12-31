"""Isolate blocking desktop jobs and their subprocesses from Qt."""

import multiprocessing
import os
import signal
import subprocess


class Work:
    def __init__(self, function, *args, report=False):
        self.function, self.args, self.report = function, args, report

    def execute(self, progress):
        return self.function(
            *self.args, **({"progress": progress} if self.report else {})
        )


def _child(pipe, job):
    if os.name == "posix":
        os.setsid()
    with pipe:
        try:
            result = job.execute(lambda *args: pipe.send(("progress", args)))
            pipe.send(("result", result))
        except Exception as exc:
            pipe.send(("error", str(exc) or type(exc).__name__))


def _stop(process):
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


def run(job, progress, cancelled):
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


def narrate(book, lang, program, engine, voice, indices, progress):
    from . import reader, catalog

    for i in indices:
        catalog.generate(book, lang, program, engine, voice, progress, selected={i})
        reader.publish(reader.LIBRARY, book)
    return book


def lookup(entries, title, author, lang):
    from . import catalog, published

    try:
        data = entries or catalog.gutenberg()
    except (OSError, ValueError) as exc:
        hits, warning = published.find(title, author, lang, [])
        return [], (hits, f"Gutenberg unavailable ({exc}). " + warning)
    return data, published.find(title, author, lang, data)


def words(fetch):
    from .catalog import wordlist

    return wordlist(fetch.execute(None))
