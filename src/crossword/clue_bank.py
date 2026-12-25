"""Ready-made clue library: answers, clues, facts, themes and proven grids.

Everything the default puzzle maker can print comes from the reviewed text
files beside this module, so a finished board never contains an answer nobody
wrote a clue for. See ``docs/clue-library.md`` for the file format.
"""

from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path
import re

# Opens the line under the board; the solve journal looks for it.
NOTEPAD_PREFIX = "From the clue library:"

DATA_ROOT = Path(__file__).with_name("data") / "clue_bank"

DOMAINS = {
    "S": "Science",
    "N": "Nature",
    "G": "Geography",
    "H": "History",
    "A": "Art",
    "M": "Music",
    "L": "Literature",
    "P": "Ideas and myth",
    "T": "Technology and maths",
    "F": "Food",
    "W": "Words and languages",
    "E": "Everyday",
    "C": "Culture and sport",
}

_ANSWER = re.compile(r"[A-Z]{3,15}")


@dataclass(frozen=True)
class Clue:
    """One answer with its two clue voices and an optional thing to learn."""

    answer: str
    domain: str
    easy: str
    hard: str
    fact: str


@dataclass(frozen=True)
class Theme:
    """A titled set of long answers; ``note`` explains the idea after solving."""

    id: str
    title: str
    difficulty: int
    note: str
    entries: tuple[Clue, ...]


def _parse_clue(line, where):
    fields = [field.strip() for field in line.split("|")]
    if len(fields) != 5:
        raise ValueError(f"{where}: expected answer|domain|easy|hard|fact")
    clue = Clue(*fields)
    if not _ANSWER.fullmatch(clue.answer) or clue.domain not in DOMAINS:
        raise ValueError(f"{where}: invalid answer or domain")
    if not clue.easy or not clue.hard:
        raise ValueError(f"{where}: both clues are required")
    return clue


def _lines(name):
    text = (DATA_ROOT / name).read_text(encoding="utf-8")
    for number, line in enumerate(text.splitlines(), 1):
        if line.strip():
            yield f"{name}:{number}", line


@lru_cache(maxsize=1)
def load_clues():
    """Return every ordinary answer keyed by its fill."""
    clues = {}
    for where, line in _lines("clues.txt"):
        clue = _parse_clue(line, where)
        if clue.answer in clues:
            raise ValueError(f"{where}: {clue.answer} is listed twice")
        clues[clue.answer] = clue
    return clues


@lru_cache(maxsize=1)
def load_themes():
    """Return the authored themes keyed by id."""
    headers, entries = {}, {}
    current = None
    for where, line in _lines("themes.txt"):
        if line.startswith("@"):
            fields = [field.strip() for field in line[1:].split("|")]
            if len(fields) != 4 or fields[0] in headers:
                raise ValueError(f"{where}: invalid theme heading")
            current = fields[0]
            headers[current] = fields
            entries[current] = []
        elif current is None:
            raise ValueError(f"{where}: clue before the first theme")
        else:
            entries[current].append(_parse_clue(line, where))
    return {
        key: Theme(key, title, int(difficulty), note, tuple(entries[key]))
        for key, title, difficulty, note in headers.values()
    }


@lru_cache(maxsize=1)
def load_grids():
    """Return proven grids: ``themed`` by theme id, and open ``templates``/``boards``."""
    return json.loads((DATA_ROOT / "grids.json").read_text(encoding="utf-8"))
