"""Shapes of the shelf data shared between modules.

The shelf is stored as JSON, so its records are plain dictionaries and lists.
"""

from collections.abc import Callable
from typing import Any, TypeAlias

# title, author, langs, chapters, plus optional details such as note or lookup.
Book: TypeAlias = dict[str, Any]

# title, rows and audio, which maps a language to a recording. Optional timings
# map a language to its cues.
Chapter: TypeAlias = dict[str, Any]

# Text in the first language, text in the second or "", whether a paragraph
# starts here, and optionally an audio clip as [file, start, end].
Row: TypeAlias = list[Any]

# Start in seconds, row, word within the row, end in seconds.
Cue: TypeAlias = list[Any]

# Gutenberg number, title, authors, languages, search text, subjects.
CatalogEntry: TypeAlias = tuple[str, str, str, str, str, str]

# Receives status messages for the user.
Progress: TypeAlias = Callable[[str], object]
