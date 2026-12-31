"""Install a local reading demo. Run from the repository with python -m tools.jekyll."""

import argparse
import hashlib
import json
import math
import shutil
from pathlib import Path
from urllib.request import urlopen

from bs4 import BeautifulSoup

from libris.reader import LIBRARY, chapter, dictionary, publish

RECORDINGS = {
    "en": "jekyll_and_hyde_klh_0904_librivox/jekyll",
    "es": "extranocaso_doctorjekyll_senorhyde_1803_librivox/jekyllyhyde",
}


def fetch(path, url, checksum=None):
    if not path.exists():
        print("Downloading", url, flush=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".download")
        with urlopen(url, timeout=90) as response, temp.open("wb") as out:
            shutil.copyfileobj(response, out)
            if response.length:
                raise ValueError(f"Incomplete download of {url}")
        temp.replace(path)
    if checksum and hashlib.sha512(path.read_bytes()).hexdigest() != checksum:
        raise ValueError(f"Checksum mismatch for {path}")
    return path


def texts(folder):
    def edition(name, code):
        path = fetch(
            folder / name,
            f"https://www.gutenberg.org/cache/epub/{code}/pg{code}-images.html",
        )
        soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
        for tag in soup.select(".pagenum"):
            tag.decompose()
        return soup

    def clean(p):
        return " ".join(p.get_text().split())

    en = edition("english.html", 43)
    es = edition("spanish.html", 62627)
    original = [
        (clean(c.h2), [clean(p) for p in c.select("p") if clean(p)])
        for c in en.select(".chapter")
    ]
    translation = []
    for node in es.select("h2,p"):
        if node.name == "h2":
            translation.append((clean(node), []))
        elif translation and clean(node) and clean(node) != "FIN.":
            translation[-1][1].append(clean(node))
    translation = translation[2:12]
    if (
        len(original) != 10
        or len(translation) != 10
        or "PUERTA" not in translation[0][0]
    ):
        raise ValueError("Check Gutenberg chapter boundaries")
    return zip(original, translation)


def align(a, b):
    """Minimum-cost monotonic paragraph groups, retaining every paragraph."""
    ratio = sum(map(len, b)) / sum(map(len, a))
    costs = {(0, 0): 0}
    steps = {}
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            for m, n in [(1, 1), (1, 2), (2, 1), (1, 3), (3, 1)]:
                prev = (i - m, j - n)
                if prev not in costs:
                    continue
                x = sum(map(len, a[i - m : i])) * ratio
                y = sum(map(len, b[j - n : j]))
                cost = costs[prev] + (x - y) ** 2 / (x + y) + 14 * (m + n - 2)
                if cost < costs.get((i, j), math.inf):
                    costs[i, j] = cost
                    steps[i, j] = prev
    rows = []
    i, j = len(a), len(b)
    while i or j:
        u, v = steps[i, j]
        rows.append(["\n\n".join(a[u:i]), "\n\n".join(b[v:j]), True])
        i, j = u, v
    return rows[::-1]


def install(folder, library, audio):
    db = json.loads(
        fetch(
            folder / "freedict.json", "https://freedict.org/freedict-database.json"
        ).read_bytes()
    )
    words = {}
    for name, pair in [("eng-spa", "en-es"), ("spa-eng", "es-en")]:
        d = next(x for x in db if x.get("name") == name)
        release = next(x for x in d["releases"] if x["platform"] == "src")
        words[pair] = dictionary(
            fetch(folder / (name + ".tar.xz"), release["URL"], release["checksum"])
        )
    chapters = []
    for i, ((title, a), (translated, b)) in enumerate(texts(folder), 1):
        c = chapter(title + " / " + translated)
        c["rows"] = align(a, b)
        print(i, len(a), len(b), len(c["rows"]))
        for lang, recording in RECORDINGS.items():
            track = folder / "audio" / f"{lang}-{i}.mp3"
            if audio:
                fetch(
                    track,
                    f"https://archive.org/download/{recording}_{i:02d}_stevenson_64kb.mp3",
                )
            if track.exists():
                c["audio"][lang] = track.resolve().as_uri()
        chapters.append(c)
    book = {
        "title": "Dr Jekyll and Mr Hyde · R. L. Stevenson",
        "langs": ["en", "es"],
        "chapters": chapters,
        "note": "Spanish by Emilio Augusto Soulère · Approximate paragraph matches · Tap a word for FreeDict.",
    }
    return publish(library, book, words)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=LIBRARY)
    parser.add_argument("--cache", type=Path, default=Path("build/reader-data"))
    parser.add_argument(
        "--audio", action="store_true", help="Download both LibriVox readings"
    )
    args = parser.parse_args()
    print(install(args.cache, args.library, args.audio))
