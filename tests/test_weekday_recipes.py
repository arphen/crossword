"""Tests for versioned weekday voice recipes and lane router (G4/G5)."""

import re

import pytest

from crossword.clue_witness import witness_clue_family
from crossword.weekday_recipes import (
    LANES,
    LANE_TEMPLATES,
    WEEKDAY_RECIPES,
    WEEKDAYS,
    get_weekday_recipe,
    render_lane_prompt,
    route_board_entries,
    summarize_board_routing,
)


def test_weekday_recipes_cover_mon_to_sat_and_progress_monotonically():
    assert tuple(WEEKDAY_RECIPES.keys()) == WEEKDAYS
    obliqueness = [get_weekday_recipe(day).obliqueness_score for day in WEEKDAYS]
    assert obliqueness == sorted(obliqueness)
    assert obliqueness[0] < obliqueness[2] < obliqueness[-1]

    for day in WEEKDAYS:
        recipe = get_weekday_recipe(day.upper())
        assert recipe.weekday == day
        assert set(recipe.lane_shares.keys()) == set(LANES)
        assert abs(sum(recipe.lane_shares.values()) - 1.0) < 1e-6

    wed = get_weekday_recipe("wednesday")
    assert 0.15 <= wed.lane_shares["pun"] <= 0.20
    assert get_weekday_recipe("monday").lane_shares["definition"] > wed.lane_shares["definition"]
    assert get_weekday_recipe("saturday").lane_shares["oblique-definition"] > wed.lane_shares["oblique-definition"]

    with pytest.raises(ValueError):
        get_weekday_recipe("funday")


def test_lane_templates_have_4_to_5_original_witnessed_exemplars():
    assert set(LANE_TEMPLATES.keys()) == set(LANES)
    for lane, template in LANE_TEMPLATES.items():
        assert 4 <= len(template.exemplars) <= 5
        for answer, clue in template.exemplars:
            assert answer == answer.upper()
            assert answer not in re.sub(r"[^A-Z]", "", clue.upper())
            if lane == "pun":
                assert clue.endswith("?")
            elif lane == "fill-blank":
                assert "___" in clue
            elif lane == "spoken-equivalent":
                assert witness_clue_family("spoken-equivalent", clue)["witnessed"] is True
            elif lane == "nonverbal-expression":
                assert witness_clue_family("nonverbal-expression", clue)["witnessed"] is True
            elif lane == "metalinguistic":
                assert witness_clue_family("metalinguistic", clue)["witnessed"] is True
            elif lane == "language-cue":
                assert any(
                    tok in clue
                    for tok in ("German", "Warsaw", "Madrid", "Slovenian", "Spanish")
                )


def test_render_lane_prompt_includes_voice_exemplars_and_answer():
    prompt = render_lane_prompt("wednesday", "pun", "FLOWER")
    assert "Lane: pun" in prompt
    assert "Target answer: FLOWER" in prompt
    assert "Original exemplars:" in prompt


def _sample_board():
    answers = [
        "CRANE", "SPRING", "BRANCH", "NOTABLE", "NOWHERE", "FLOWER", "NUMBER",
        "POLISH", "AUGUST", "GIFT", "RAT", "BANKER", "DRESSER", "CAREFREE",
        "BEANS", "TIME", "ICE", "CLOUD", "SALT", "FIRE", "GOLD", "STAR",
        "NOWAY", "ISEE", "LETSGO", "OHNO",
        "SIGH", "GASP", "WINK",
        "ASAP", "NASA", "RSVP",
        "BROT", "TAK", "AMIGO",
        "QUARTZ", "ORBIT", "PIANO", "ACORN", "SOFA", "COMPASS", "ECHO",
        "TIDE", "OPERA", "CURIE", "VELVET", "ZEBRA", "FJORD", "MANGO", "LANTERN",
    ]
    return [{"id": f"E{i:02d}", "answer": ans} for i, ans in enumerate(answers)]


def test_route_board_entries_is_deterministic_and_witness_aligned():
    board = _sample_board()
    run_a = route_board_entries(board, "wednesday", seed=7)
    run_b = route_board_entries(board, "wednesday", seed=7)
    run_c = route_board_entries(board, "wednesday", seed=99)

    assert run_a == run_b
    assert len(run_a) == len(board)
    assert [r.entry_id for r in run_a] == [e["id"] for e in board]
    assert [r.lane for r in run_a] != [r.lane for r in run_c]

    specialized = {
        "pun",
        "fill-blank",
        "spoken-equivalent",
        "nonverbal-expression",
        "metalinguistic",
        "language-cue",
    }
    for routed in run_a:
        if routed.lane in specialized:
            assert routed.angle is not None, f"{routed.answer} routed to {routed.lane} without angle"
            assert routed.lane in routed.angle.allowed_lanes

    wed_summary = summarize_board_routing(run_a)
    assert wed_summary["totalEntries"] == len(board)
    assert wed_summary["laneCounts"]["pun"] >= 8
    assert wed_summary["laneCounts"]["fill-blank"] >= 4
    assert wed_summary["laneCounts"]["spoken-equivalent"] >= 2

    mon_summary = summarize_board_routing(route_board_entries(board, "monday", seed=7))
    fri_summary = summarize_board_routing(route_board_entries(board, "friday", seed=7))
    assert mon_summary["laneCounts"]["definition"] > wed_summary["laneCounts"]["definition"]
    assert fri_summary["laneCounts"]["oblique-definition"] > wed_summary["laneCounts"]["oblique-definition"]
