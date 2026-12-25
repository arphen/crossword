"""The clue library's data must stay internally sound, whoever edits it."""

from collections import Counter
import re

import pytest

from src.crossword.bank_puzzle import fairly_clued, grid_entries, valid_board
from src.crossword.clue_bank import _parse_clue, load_clues, load_grids, load_themes

ALL_THEMES = sorted(load_themes())


def every_clue():
    yield from load_clues().values()
    for theme in load_themes().values():
        yield from theme.entries


def test_library_is_large_and_spread_across_domains():
    clues = load_clues()
    domains = Counter(clue.domain for clue in clues.values())
    assert len(clues) > 6_000
    assert sum(bool(clue.fact) for clue in clues.values()) > 1_000
    assert all(count >= 100 for count in domains.values()), domains


def test_no_clue_prints_its_own_answer():
    leaks = [
        (clue.answer, text)
        for clue in every_clue()
        for text in (clue.easy, clue.hard)
        if clue.answer in re.findall(r"[A-Z]+", text.upper())
    ]
    assert leaks == []


def test_the_two_voices_differ():
    assert [c.answer for c in every_clue() if c.easy == c.hard] == []


@pytest.mark.parametrize("theme_id", ALL_THEMES)
def test_every_theme_has_a_proven_grid(theme_id):
    theme = load_themes()[theme_id]
    known = {**load_clues(), **{entry.answer: entry for entry in theme.entries}}
    boards = load_grids()["themed"][theme_id]
    assert theme.title and theme.note and 1 <= theme.difficulty <= 4
    for rows in boards:
        answers = {entry["answer"] for entry in grid_entries(rows)}
        assert valid_board(rows, known) and fairly_clued(rows, known)
        assert {entry.answer for entry in theme.entries} <= answers


def test_open_boards_and_templates_are_square_and_symmetric():
    grids = load_grids()
    assert len(grids["templates"]) >= 20 and len(grids["boards"]) >= 20
    for rows in grids["boards"]:
        assert valid_board(rows, load_clues())
        assert fairly_clued(rows, load_clues())
    themed = [rows for boards in grids["themed"].values() for rows in boards]
    for rows in grids["boards"] + grids["templates"] + themed:
        blocks = "\n".join(re.sub(r"[^#]", ".", row) for row in rows)
        assert len(rows) == 15 and all(len(row) == 15 for row in rows)
        assert blocks == blocks[::-1]


@pytest.mark.parametrize(
    "line",
    [
        "CAT|N|Purrer|Mouser",
        "CA|N|Purrer|Mouser|",
        "CAT|X|Purrer|Mouser|",
        "CAT|N||Mouser|",
    ],
)
def test_malformed_lines_name_their_place(line):
    with pytest.raises(ValueError, match="clues.txt:7"):
        _parse_clue(line, "clues.txt:7")
