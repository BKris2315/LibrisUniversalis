"""Choose how a passage should be read.

A speech model sees one passage at a time and no story. A small language model
in Ollama reads the passage first and names a mood. The narrator then speaks
with a recording in that mood, or Higgs TTS 3 receives control tags for it.
This file also runs under the Book2Speech Python interpreter.
"""

from __future__ import annotations

import functools
import json
import os
import re
import time
from collections.abc import Collection
from http.client import HTTPException
from urllib.request import ProxyHandler, Request, build_opener

CALM = "calm"
# What the language model is told about each mood.
MOODS = {
    CALM: "ordinary narration or description, and everything that fits nowhere else",
    "cheerful": "joy, humour, playfulness or relief",
    "sad": "grief, loss, loneliness or regret",
    "tense": "danger, fear, suspense or hurried action",
    "angry": "rage, threats or a quarrel",
    "dialogue": "mostly people talking to each other, without a strong emotion",
}
MODEL = os.getenv("LIBRIS_MOOD_MODEL", "gemma3:4b")
ADDRESS = "http://127.0.0.1:11434/api/chat"
RETRY = 300  # Seconds to leave Ollama alone after it did not answer.

# Spoken lines stand in quotes, or follow a dash at the start of a line or after
# the end of a sentence. Lower case after the dash is the narrator again, as in
# "– Hol? – kérdezte Anna."
QUOTED = re.compile(r"[„“«»\"][^„”“«»\"]+[”“»«\"]")
DASHED = re.compile(
    r"(?:^|(?<=[.!?…\n])|(?<=[.!?…\n]\s))\s*[–—-]\s+(?![a-zß-ÿőű])[^–—\n]+"
)

failed = 0.0


def talking(text: str) -> bool:
    """Tell whether most of a passage is direct speech."""
    spoken = max(
        sum(len(m.group()) for m in pattern.finditer(text))
        for pattern in (QUOTED, DASHED)
    )
    return spoken > 0.5 * len(text)


@functools.lru_cache(maxsize=256)
def ask(text: str, choices: tuple[str, ...]) -> str:
    """Let the language model choose a mood for a passage."""
    listed = "\n".join(f"- {mood}: {MOODS[mood]}" for mood in choices)
    body = {
        "model": MODEL,
        "stream": False,
        "keep_alive": "10m",
        # The graphics card belongs to the speech model.
        "options": {"temperature": 0, "num_gpu": 0, "num_predict": 20, "num_ctx": 2048},
        "format": {
            "type": "object",
            "properties": {"mood": {"enum": list(choices)}},
            "required": ["mood"],
        },
        "messages": [
            {
                "role": "user",
                "content": "You direct the narrator of an audiobook. How should the "
                f"narrator read the passage below? Choose a strong mood only if the "
                f"words clearly show it:\n{listed}\n\n"
                f"Passage:\n{text}",
            }
        ],
    }
    request = Request(
        ADDRESS, json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    with build_opener(ProxyHandler({})).open(request, timeout=60) as response:
        answer = json.loads(json.load(response)["message"]["content"])["mood"]
    return answer if answer in choices else CALM


def choose(text: str, available: Collection[str], quick: bool = False) -> str:
    """Return the mood for a passage.

    Without Ollama or its model, and if there is no time to ask, only dialogue
    is told apart.

    Args:
        text: The passage.
        available: The moods that the narrator can read in, besides calm.
        quick: Whether a listener is waiting.
    """
    global failed
    choices = tuple(m for m in MOODS if m == CALM or m in available)
    if len(choices) == 1:
        return CALM
    mood = CALM
    if not quick and time.monotonic() >= failed:
        try:
            mood = ask(text, choices)
        except (OSError, HTTPException, ValueError, KeyError, TypeError):
            failed = time.monotonic() + RETRY
    if mood == CALM and "dialogue" in choices and talking(text):
        return "dialogue"
    return mood
