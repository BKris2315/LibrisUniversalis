"""Run in the Book2Speech Python environment. Keep Kokoro token times."""

import json
import re
import sys
from contextlib import closing
from difflib import SequenceMatcher
from pathlib import Path

WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")


def pointers(lines, spoken):
    expected = [
        (word.casefold(), i, j)
        for i, line in enumerate(lines)
        for j, word in enumerate(WORD.findall(line))
    ]
    matcher = SequenceMatcher(
        None,
        [w for w, _, _ in expected],
        [w.casefold() for w, _, _ in spoken],
        autojunk=False,
    )
    times = []
    for a, b, n in matcher.get_matching_blocks():
        for k in range(n):
            _, i, j = expected[a + k]
            _, start, end = spoken[b + k]
            times.append([round(start, 3), i, j, round(end, 3)])
    return times


def render(lines, target, voice):
    import numpy as np
    import torch
    from src.audio import ChapterWriter
    from src.chaptering import split_for_tts
    from src.tts_engines import KokoroEngine

    torch.set_num_threads(min(4, torch.get_num_threads()))
    engine = KokoroEngine(voice=voice, lang_code="b" if voice.startswith("b") else "a")
    spoken = []
    chunks = split_for_tts(" ".join(lines), 450, flexible=True)
    with closing(ChapterWriter()) as writer:
        for i, chunk in enumerate(chunks):
            print("chunk", i + 1, "of", len(chunks), flush=True)
            samples = []
            marks = []
            frames = 0
            for result in engine.pipeline(
                chunk, voice=engine.voice, speed=engine.speed
            ):
                data = np.asarray(result.audio, dtype=np.float32).reshape(-1)
                for token in result.tokens or []:
                    if token.start_ts is None or token.end_ts is None:
                        continue
                    words = WORD.findall(token.text)
                    for w in words:
                        marks.append(
                            (
                                w,
                                frames / 24000 + token.start_ts,
                                frames / 24000 + token.end_ts,
                            )
                        )
                samples.append(data)
                frames += data.size
            start, end = writer.append(np.concatenate(samples), 24000)
            spoken.extend(
                (w, start + s, min(end, start + e))
                for w, s, e in marks
                if start + s < end
            )
        times = pointers(lines, spoken)
        temp = target.with_name("pending" + target.suffix)
        writer.export(temp)
        target.with_suffix(".json").write_text(json.dumps(times), encoding="utf-8")
        temp.replace(target)


if __name__ == "__main__":
    render(json.loads(Path(sys.argv[1]).read_bytes()), Path(sys.argv[2]), sys.argv[3])
