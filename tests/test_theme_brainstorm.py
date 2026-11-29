"""Offline unit tests for G6 Mon–Thu theme & Fri–Sat seed brainstormer."""

from __future__ import annotations

import json

import pytest
import requests

from src.crossword import clue_model
from src.crossword.theme_brainstorm import (
    BUILTIN_THEME_SEEDS,
    SUPPORTED_WEEKDAYS,
    THEMED_WEEKDAYS,
    THEMELESS_WEEKDAYS,
    ThemeEntry,
    ThemeProposal,
    ThemeRevealer,
    brainstorm_theme,
    has_symmetric_lengths,
    is_valid_xfill_entry,
)


@pytest.fixture(autouse=True)
def _cleanup_fixtures():
    clue_model.clear_fixtures()
    clue_model.clear_trace()
    yield
    clue_model.clear_fixtures()
    clue_model.clear_trace()


def test_builtin_seed_pool_satisfies_strict_xfill_and_symmetry_constraints():
    assert set(BUILTIN_THEME_SEEDS) == SUPPORTED_WEEKDAYS
    for weekday, seeds in BUILTIN_THEME_SEEDS.items():
        assert len(seeds) >= 2
        for proposal in seeds:
            assert proposal.weekday == weekday
            assert proposal.source == "fallback"
            assert proposal.title
            assert proposal.concept
            answers = proposal.answer_strings
            assert len(set(answers)) == len(answers)
            for entry in proposal.entries:
                assert is_valid_xfill_entry(entry.answer)
                assert len(entry.answer) != 12
                assert entry.angle_hint
            if weekday in THEMED_WEEKDAYS:
                assert proposal.mode == "themed"
                assert 3 <= len(answers) <= 4
                assert has_symmetric_lengths([len(a) for a in answers])
                assert proposal.revealer is not None
                assert is_valid_xfill_entry(proposal.revealer.entry)
                assert proposal.revealer.explanation
            else:
                assert weekday in THEMELESS_WEEKDAYS
                assert proposal.mode == "themeless"
                assert 2 <= len(answers) <= 4
                assert all(len(a) >= 7 for a in answers)
                assert proposal.revealer is None


def test_brainstorm_mon_thu_via_chat_fn_validates_and_preserves_model_output():
    seen_calls = []

    def symmetric_chat(call):
        seen_calls.append(call)
        return {
            "message": {
                "content": json.dumps(
                    {
                        "title": "Bright Ideas",
                        "concept": "Optics and illumination phrases",
                        "revealer": {
                            "entry": "LIGHTSHOW",
                            "explanation": "Spectacle evoked by the theme answers",
                        },
                        "entries": [
                            {"answer": "PRISMOFCOLORS", "angle_hint": "Spectrum splitter"},
                            {"answer": "LASERBEAMS", "angle_hint": "Focused coherent rays"},
                            {"answer": "NEONSIGNAL", "angle_hint": "Glowing street marker"},
                            {"answer": "FLASHINGLIGHT", "angle_hint": "Beacon pulse"},
                        ],
                    }
                )
            }
        }

    proposal = brainstorm_theme(
        "wednesday",
        model="qwen3.5:9b",
        context={"domain_hints": ["optics"]},
        seed=42,
        chat_fn=symmetric_chat,
    )
    assert isinstance(proposal, ThemeProposal)
    assert proposal.source == "model"
    assert proposal.weekday == "wednesday"
    assert proposal.mode == "themed"
    assert proposal.title == "Bright Ideas"
    assert proposal.revealer == ThemeRevealer(
        entry="LIGHTSHOW",
        explanation="Spectacle evoked by the theme answers",
    )
    assert [len(e.answer) for e in proposal.entries] == [13, 10, 10, 13]
    assert seen_calls[0].seed == 42
    assert seen_calls[0].purpose == "theme-brainstorm"


def test_brainstorm_repairs_spaces_think_blocks_and_reorders_symmetric_pairs():
    def noisy_chat(_call):
        body = json.dumps(
            {
                "title": "Bridge Work",
                "concept": "River and rail spans",
                "revealer": {
                    "entry": "spanning",
                    "explanation": "Crossing from bank to bank",
                },
                "entries": [
                    {"answer": "GOLDEN STATE", "angle_hint": "California nickname"},
                    {"answer": "railroad-bridges", "angle_hint": "Iron trestles"},
                    {"answer": "TWELVELETTER", "angle_hint": "Invalid 12-letter answer"},
                    {"answer": "COVERED CROSSING", "angle_hint": "Timber-roofed bridge"},
                    {"answer": "stone bridge", "angle_hint": "Arched masonry span"},
                ],
            }
        )
        return {"message": {"content": f"<think>checking lengths</think>\n```json\n{body}\n```"}}

    proposal = brainstorm_theme("tuesday", chat_fn=noisy_chat)
    assert proposal.source == "model"
    assert proposal.revealer is not None
    assert proposal.revealer.entry == "SPANNING"
    assert proposal.answer_strings == (
        "GOLDENSTATE",
        "RAILROADBRIDGES",
        "COVEREDCROSSING",
        "STONEBRIDGE",
    )
    assert [len(a) for a in proposal.answer_strings] == [11, 15, 15, 11]


def test_brainstorm_fri_sat_via_clue_model_fixture_adapter():
    clue_model.register_fixture(
        "theme-test",
        lambda _call: json.dumps(
            {
                "title": "Late Week Spark",
                "concept": "Crisp scientific and musical marquee entries",
                "entries": [
                    {"answer": "THERMODYNAMICS", "angle_hint": "Heat and entropy laws"},
                    {"answer": "NOCTURNE", "angle_hint": "Night-inspired piano work"},
                    {"answer": "TWELVECHARSX", "angle_hint": "Must be dropped because length 12"},
                    {"answer": "ARCHIPELAGO", "angle_hint": "Island chain"},
                ],
            }
        ),
    )

    proposal = brainstorm_theme("Saturday", model="fixture:theme-test", seed=7)
    assert proposal.source == "model"
    assert proposal.weekday == "saturday"
    assert proposal.mode == "themeless"
    assert proposal.revealer is None
    assert proposal.answer_strings == ("THERMODYNAMICS", "NOCTURNE", "ARCHIPELAGO")
    assert all(isinstance(entry, ThemeEntry) for entry in proposal.entries)


@pytest.mark.parametrize(
    "bad_output",
    [
        "not json at all",
        json.dumps({"title": "Broken", "entries": ["ONLYONE"]}),
        json.dumps(
            {
                "title": "No Symmetric Match",
                "concept": "All mismatched lengths",
                "revealer": {"entry": "REVEALER", "explanation": "Some rule"},
                "entries": [
                    {"answer": "SEVENXX", "angle_hint": "len 7"},
                    {"answer": "EIGHTXXX", "angle_hint": "len 8"},
                    {"answer": "NINEXXXXX", "angle_hint": "len 9"},
                    {"answer": "TENXXXXXXX", "angle_hint": "len 10"},
                ],
            }
        ),
        json.dumps(
            {
                "title": "Invalid Revealer",
                "concept": "Revealer has length 12",
                "revealer": {"entry": "TWELVELETTER", "explanation": "Cannot place"},
                "entries": [
                    {"answer": "SHORTWAVERADIO", "angle_hint": "a"},
                    {"answer": "ECHOCHAMBER", "angle_hint": "b"},
                    {"answer": "SOUNDTRACKS", "angle_hint": "c"},
                    {"answer": "WHISPERGALLERY", "angle_hint": "d"},
                ],
            }
        ),
    ],
)
def test_brainstorm_falls_back_cleanly_on_invalid_or_malformed_model_output(bad_output):
    proposal = brainstorm_theme("monday", chat_fn=lambda _call: {"message": {"content": bad_output}})
    assert proposal.source == "fallback"
    assert proposal.weekday == "monday"
    assert proposal.mode == "themed"
    assert has_symmetric_lengths([len(a) for a in proposal.answer_strings])


def test_brainstorm_falls_back_when_adapter_errors_and_rotates_recent_titles():
    def failing_chat(_call):
        raise requests.ConnectionError("local runtime offline")

    first = brainstorm_theme("thursday", seed=0, chat_fn=failing_chat)
    second = brainstorm_theme(
        "thursday",
        seed=0,
        context={"recent_titles": [first.title]},
        chat_fn=failing_chat,
    )
    assert first.source == "fallback"
    assert second.source == "fallback"
    assert first.title != second.title

    # Unconfigured cloud adapter also degrades cleanly to fallback without network.
    cloud_fallback = brainstorm_theme("friday", model="cloud:gpt-test", environ={})
    assert cloud_fallback.source == "fallback"
    assert cloud_fallback.mode == "themeless"


def test_brainstorm_rejects_unknown_weekday():
    with pytest.raises(ValueError, match="Unsupported weekday"):
        brainstorm_theme("funday", chat_fn=lambda _call: "{}")
