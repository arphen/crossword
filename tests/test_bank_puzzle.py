"""The default puzzle maker builds a full board from the clue library."""

import os
import random
from types import SimpleNamespace

import pytest

from src.crossword import bank_puzzle, private_puzzle_generation
from src.crossword.bank_puzzle import build_bank_puzzle, grid_entries
from src.crossword.clue_bank import load_clues, load_grids, load_themes
from src.crossword.session_journal import _private_task_links
from tests.test_api_isolated import api, no_network  # noqa: F401

WEEKDAYS = [
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
]


@pytest.fixture(autouse=True)
def _stored_grids_only(monkeypatch):
    monkeypatch.delenv("CROSSWORD_XFILL_ROOT", raising=False)


def test_grid_entries_number_like_a_newspaper():
    entries = grid_entries(["AB#", "CDE", "#FG"])
    assert [(e["num"], e["dir"], e["answer"]) for e in entries] == [
        (1, "A", "AB"),
        (1, "D", "AC"),
        (2, "D", "BDF"),
        (3, "A", "CDE"),
        (4, "D", "EG"),
        (5, "A", "FG"),
    ]


@pytest.mark.parametrize("weekday", WEEKDAYS)
def test_every_day_builds_a_fully_clued_board(weekday):
    built = build_bank_puzzle(7, weekday)
    keys = {f"{e['num']}{e['dir']}" for e in built["grid"]["entries"]}
    assert set(built["clues"]) == keys
    assert all(built["clues"].values())
    assert bool(built["themeAnswers"]) == (weekday not in {"friday", "saturday"})
    assert len(built["discoveries"]) == bank_puzzle.DISCOVERY_LIMIT
    answers = {e["answer"] for e in built["grid"]["entries"]}
    assert {item["answer"] for item in built["discoveries"]} <= answers


def test_same_seed_same_puzzle_and_new_seed_new_puzzle():
    first = build_bank_puzzle(1, "friday")
    assert build_bank_puzzle(1, "friday") == first
    boards = {tuple(build_bank_puzzle(s, "friday")["grid"]["fill"]) for s in range(8)}
    assert len(boards) > 3


def test_saturday_is_clued_harder_than_monday():
    def hard_share(weekday):
        known = dict(load_clues())
        for theme in load_themes().values():
            known.update({entry.answer: entry for entry in theme.entries})
        built = build_bank_puzzle(3, weekday)
        entries = built["grid"]["entries"]
        hard = sum(
            built["clues"][f"{e['num']}{e['dir']}"] == known[e["answer"]].hard
            for e in entries
        )
        return hard / len(entries)

    assert hard_share("monday") < 0.15
    assert hard_share("saturday") > 0.85


def test_clues_that_print_another_answer_are_avoided():
    neon = load_clues()["NEON"]
    assert "Gas" in neon.easy and "Gas" not in neon.hard
    grid_answers = {"NEON", "GAS", "THE"}
    assert not bank_puzzle._gives_away(neon.hard, "NEON", grid_answers)
    for hard_share in (0, 1):
        rng = random.Random(1)
        chosen = bank_puzzle._choose_clue(neon, hard_share, grid_answers, rng)
        assert chosen == neon.hard


def test_recently_met_theme_is_not_repeated():
    first = build_bank_puzzle(5, "monday")
    again = build_bank_puzzle(5, "monday", first["themeAnswers"])
    assert again["title"] != first["title"]


def test_theme_template_keeps_only_blocks_and_theme_answers():
    theme = load_themes()["greek"]
    rows = load_grids()["themed"]["greek"][0]
    template = bank_puzzle._theme_template(rows, theme)
    letters = {cell for row in template for cell in row} - {"#", "."}
    assert letters <= set("".join(entry.answer for entry in theme.entries))
    assert sum(cell == "#" for row in rows for cell in row) == sum(
        cell == "#" for row in template for cell in row
    )
    assert any(theme.entries[0].answer in row for row in template)


def test_broken_xfill_falls_back_to_a_stored_board(monkeypatch, tmp_path):
    binary = tmp_path / "target" / "release" / "xfill"
    binary.parent.mkdir(parents=True)
    binary.write_text("#!/bin/sh\nexit 1\n")
    binary.chmod(0o755)
    monkeypatch.setenv("CROSSWORD_XFILL_ROOT", str(tmp_path))
    assert build_bank_puzzle(2, "friday")["engine"] == "stored-grid"


def _generate(weekday, **kwargs):
    starting = SimpleNamespace(id="p", profile={}, draft={})
    episteme = SimpleNamespace(profile_json={})
    return private_puzzle_generation._generate(
        11, weekday, starting, episteme, **kwargs
    )


def test_default_route_uses_the_library_and_never_calls_a_model(  # noqa: F811
    api, monkeypatch
):
    monkeypatch.setenv("CROSSWORD_CLUE_LIBRARY", "1")

    def no_model(*_args, **_kwargs):
        raise AssertionError("the clue library must not need a model")

    monkeypatch.setattr(private_puzzle_generation, "_resolve_model_override", no_model)
    stages = []
    with api.app.app_context():
        crossword, manifest, provenance = _generate(
            "wednesday", stage_callback=stages.append
        )
    assert crossword.metadata.width == 15
    assert crossword.metadata.authors == ["Made on this device"]
    assert manifest["integrity"]["value"]
    assert provenance["source"] == "local-clue-library"
    assert provenance["themeNote"] and provenance["discoveries"]
    assert stages == ["native-xfill", "finalizing"]
    assert provenance["personalizationReceipt"]["inputs"] == {"recentExposureCount": 0}
    # Solving it must be remembered, or themes would come straight back.
    entry = {"id": "across-1", "answer": "ANAGRAM", "clue": "Nag a ram"}
    links = _private_task_links(
        {"subtitle": manifest["subtitle"], "entries": [entry]},
        {"observations": [{"entryId": "across-1"}]},
    )
    assert links[0]["tasks"][0]["taskId"] == "private-answer-form:ANAGRAM"


def test_naming_a_model_still_uses_the_model_route(monkeypatch):
    monkeypatch.setenv("CROSSWORD_CLUE_LIBRARY", "1")

    def chosen(model):
        raise RuntimeError(f"asked for {model}")

    monkeypatch.setattr(private_puzzle_generation, "_resolve_model_override", chosen)
    with pytest.raises(RuntimeError, match="asked for gemma4:26b"):
        _generate("wednesday", model_override="gemma4:26b")


@pytest.mark.skipif(
    not os.path.isfile("../crossword-generator/vendor/xfill/target/release/xfill"),
    reason="needs the xfill binary",
)
def test_real_xfill_makes_new_open_boards(monkeypatch):
    monkeypatch.setenv("CROSSWORD_XFILL_ROOT", "../crossword-generator/vendor/xfill")
    assert any(
        build_bank_puzzle(seed, "friday")["engine"] == "xfill" for seed in range(3)
    )
