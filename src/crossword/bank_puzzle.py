"""Build a finished crossword from the ready-made clue library.

The grid is filled only with answers the library can clue. ``xfill`` makes a
new board when it is installed; otherwise a board solved earlier is used, so
this route needs neither a language model nor a network.
"""

from itertools import cycle, islice
import os
from pathlib import Path
import random
import re
import subprocess
import tempfile

from .clue_bank import DOMAINS, load_clues, load_grids, load_themes

SOURCE = "local-clue-library"
DISCOVERY_LIMIT = 6

# Share of clues that use the harder voice, and which theme levels fit the day.
# Friday and Saturday have no theme, as solvers expect.
_WEEKDAYS = {
    "monday": (0.0, (1, 2)),
    "tuesday": (0.2, (1, 2)),
    "wednesday": (0.45, (2, 3)),
    "thursday": (0.65, (3, 4)),
    "friday": (0.8, ()),
    "saturday": (1.0, ()),
    "sunday": (0.5, (2, 3)),
}
_FILL_ATTEMPTS = 4
# Short fill has to come round again; longer answers should feel new.
_REPEATABLE_LENGTH = 5
# Clues need these words, and seeing one in a clue gives nothing away.
_FUNCTION_WORDS = frozenset(
    "ALL AND ANY ARE BUT FOR FROM HAD HAS HER HIM HIS ITS NOT ONE OUR OUT "
    "THAT THE THEIR THEM THEN THEY THIS WAS WERE WHAT WHEN WHO WITH YOU".split()
)
_FILL_SECONDS = 4


def grid_entries(rows):
    """Number a filled square grid and return its answers in clue order."""
    size = len(rows)

    def white(row, column):
        return 0 <= row < size and 0 <= column < size and rows[row][column] != "#"

    entries, number = [], 0
    for row in range(size):
        for column in range(size):
            if not white(row, column):
                continue
            starts = [
                (direction, step)
                for direction, step in (("A", (0, 1)), ("D", (1, 0)))
                if not white(row - step[0], column - step[1])
                and white(row + step[0], column + step[1])
            ]
            number += bool(starts)
            for direction, (down, right) in starts:
                letters, r, c = "", row, column
                while white(r, c):
                    letters += rows[r][c]
                    r, c = r + down, c + right
                entries.append(
                    {
                        "num": number,
                        "dir": direction,
                        "row": row,
                        "col": column,
                        "answer": letters,
                        "len": len(letters),
                    }
                )
    return entries


def valid_board(rows, known):
    """Return whether every answer is known and none is repeated."""
    answers = [entry["answer"] for entry in grid_entries(rows)]
    return len(set(answers)) == len(answers) and all(a in known for a in answers)


def _gives_away(clue, answer, answers):
    """Return whether a clue prints another answer from the same grid."""
    words = set(re.findall(r"[A-Z]{3,}", clue.upper()))
    return bool(words & (answers - _FUNCTION_WORDS - {answer}))


def fairly_clued(rows, known):
    """Return whether every answer has a clue that prints no other answer."""
    answers = {entry["answer"] for entry in grid_entries(rows)}
    return not any(
        _gives_away(known[answer].easy, answer, answers)
        and _gives_away(known[answer].hard, answer, answers)
        for answer in answers
    )


def _xfill_binary():
    root = os.environ.get("CROSSWORD_XFILL_ROOT", "").strip()
    binary = Path(root) / "target" / "release" / "xfill" if root else None
    return binary if binary and binary.is_file() else None


def _fill(binary, templates, known, words, rng):
    """Try a few proven shapes and return the first board that fills."""
    with tempfile.TemporaryDirectory(prefix="crossword-library-") as folder:
        wordlist = Path(folder) / "library.dict"
        wordlist.write_text("".join(f"{word};100\n" for word in sorted(words)))
        template_path = Path(folder) / "template.txt"
        shuffled = rng.sample(templates, len(templates))
        for template in islice(cycle(shuffled), _FILL_ATTEMPTS):
            template_path.write_text("\n".join(template) + "\n")
            try:
                result = subprocess.run(
                    [
                        str(binary),
                        str(template_path),
                        "--wordlist",
                        str(wordlist),
                        "--time",
                        str(_FILL_SECONDS),
                        "--first",
                        "--seed",
                        str(rng.randrange(2**31)),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=_FILL_SECONDS + 10,
                )
            except (OSError, subprocess.TimeoutExpired):
                return None
            rows = result.stdout.split("\n\n")[0].split()
            if (
                result.returncode == 0
                and len(rows) == len(template)
                and all(len(row) == len(rows) for row in rows)
                and valid_board(rows, words)
                and fairly_clued(rows, known)
            ):
                return rows
    return None


def _theme_template(rows, theme):
    """Keep a solved board's blocks and theme answers, and blank the rest."""
    blank = [["#" if cell == "#" else "." for cell in row] for row in rows]
    own = {entry.answer for entry in theme.entries}
    for entry in grid_entries(rows):
        if entry["answer"] in own:
            down = entry["dir"] == "D"
            for index, letter in enumerate(entry["answer"]):
                row, column = entry["row"], entry["col"]
                blank[row + index * down][column + index * (not down)] = letter
    return ["".join(row) for row in blank]


def _stored_board(boards, recent, rng):
    """Prefer the stored board that repeats the fewest recently met answers."""
    return min(
        rng.sample(boards, len(boards)),
        key=lambda rows: sum(e["answer"] in recent for e in grid_entries(rows)),
    )


def _choose_theme(levels, themes, grids, recent, rng):
    ready = [theme for theme in themes.values() if grids["themed"].get(theme.id)]
    fitting = [theme for theme in ready if theme.difficulty in levels]
    fresh = [
        theme
        for theme in fitting
        if not any(entry.answer in recent for entry in theme.entries)
    ]
    return rng.choice(fresh or fitting or ready)


def _choose_clue(entry, hard_share, answers, rng):
    """Pick a voice for the day, avoiding clues that print another answer."""
    order = [entry.easy, entry.hard]
    if rng.random() < hard_share:
        order.reverse()

    safe = [clue for clue in order if not _gives_away(clue, entry.answer, answers)]
    return (safe or order)[0]


def _discoveries(entries, theme_answers, rng):
    """Choose facts worth keeping: theme first, then as many fields as possible."""
    with_facts = [entry for entry in entries if entry.fact]
    rng.shuffle(with_facts)
    with_facts.sort(key=lambda entry: entry.answer not in theme_answers)
    chosen, seen = [], set()
    for repeat_domain in (False, True):
        for entry in with_facts:
            if len(chosen) == DISCOVERY_LIMIT:
                break
            if entry in chosen or (entry.domain in seen and not repeat_domain):
                continue
            chosen.append(entry)
            seen.add(entry.domain)
    return [
        {
            "answer": entry.answer,
            "domain": DOMAINS[entry.domain],
            "fact": entry.fact,
            "theme": entry.answer in theme_answers,
        }
        for entry in chosen
    ]


def build_bank_puzzle(seed, weekday, recent_answers=()):
    """Return the grid, clues, title and learning notes for one puzzle."""
    rng = random.Random(f"{seed}:{weekday}")
    recent = {str(answer).upper() for answer in recent_answers}
    hard_share, theme_levels = _WEEKDAYS[weekday]
    clues, grids = load_clues(), load_grids()
    binary = _xfill_binary()
    known, theme = clues, None
    boards, templates = grids["boards"], grids["templates"]
    if theme_levels:
        theme = _choose_theme(theme_levels, load_themes(), grids, recent, rng)
        known = {**clues, **{entry.answer: entry for entry in theme.entries}}
        boards = grids["themed"][theme.id]
        templates = [_theme_template(rows, theme) for rows in boards]
    rows = None
    if binary:
        stale = {a for a in recent & clues.keys() if len(a) > _REPEATABLE_LENGTH}
        rows = _fill(binary, templates, known, known.keys() - stale, rng)
    fresh = rows is not None
    if rows is None:
        rows = _stored_board(boards, recent, rng)

    raw_entries = grid_entries(rows)
    answers = {entry["answer"] for entry in raw_entries}
    theme_answers = [entry.answer for entry in theme.entries] if theme else []
    bank_entries = [known[entry["answer"]] for entry in raw_entries]
    return {
        "grid": {"fill": rows, "entries": raw_entries},
        "clues": {
            f"{raw['num']}{raw['dir']}": _choose_clue(entry, hard_share, answers, rng)
            for raw, entry in zip(raw_entries, bank_entries, strict=True)
        },
        "title": theme.title if theme else f"{weekday.title()} Freestyle",
        "themeAnswers": theme_answers,
        "themeNote": theme.note if theme else None,
        "discoveries": _discoveries(bank_entries, set(theme_answers), rng),
        "engine": "xfill" if fresh else "stored-grid",
    }
