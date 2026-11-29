"""Tests for deterministic wordplay angle finder (G3)."""

import dataclasses
import json

import pytest

from crossword.clue_angles import (
    CLUE_ANGLES_VERSION,
    CURATED_SENSE_SOURCE_ID,
    EXPANDED_HOMOGRAPH_LEDGER,
    EXPANDED_SENSE_SOURCE_ID,
    ClueAngle,
    board_angle_coverage,
    find_angles,
)
from crossword.clue_witness import HOMOGRAPH_LEDGER


def test_expanded_homograph_inventory_is_superset_and_large():
    assert len(EXPANDED_HOMOGRAPH_LEDGER) >= 200
    expanded_map = {word: (a, b) for word, a, b in EXPANDED_HOMOGRAPH_LEDGER}
    assert len(expanded_map) == len(EXPANDED_HOMOGRAPH_LEDGER)
    for word, a, b in HOMOGRAPH_LEDGER:
        assert expanded_map[word] == (a, b)
    for word, a, b in EXPANDED_HOMOGRAPH_LEDGER:
        assert word == word.upper() and word.isalpha() and len(word) >= 3
        assert a and b and a != b


def test_expanded_inventory_avoids_pseudo_pun_fixture_tokens():
    expanded_words = {word for word, _, _ in EXPANDED_HOMOGRAPH_LEDGER}
    forbidden = {
        "CHARACTER",
        "QUIET",
        "ROOM",
        "SUSPICIOUS",
        "MORE",
        "SHADY",
        "SHADIER",
        "DEN",
        "ALPINE",
        "TOWN",
        "ALTA",
    }
    assert expanded_words.isdisjoint(forbidden)


def test_find_angles_polyseme_and_extra_senses():
    crane_angles = find_angles("crane")
    poly = [a for a in crane_angles if a.kind == "polyseme"]
    assert len(poly) == 1
    assert isinstance(poly[0], ClueAngle)
    assert poly[0].witness == f"sense-inventory:{CURATED_SENSE_SOURCE_ID}"
    assert "pun" in poly[0].allowed_lanes

    pitch_angles = find_angles("PITCH")
    pitch_poly = [a for a in pitch_angles if a.kind == "polyseme"]
    assert len(pitch_poly) == 1
    assert pitch_poly[0].witness == f"sense-inventory:{EXPANDED_SENSE_SOURCE_ID}"

    custom = find_angles(
        "BASS",
        extra_senses={"BASS": ("freshwater fish", "lowest male singing voice")},
    )
    custom_poly = [a for a in custom if a.kind == "polyseme"]
    assert len(custom_poly) == 1
    assert custom_poly[0].witness == "extra-senses"
    assert custom_poly[0].senses_or_parts == ("freshwater fish", "lowest male singing voice")

    with pytest.raises(dataclasses.FrozenInstanceError):
        custom_poly[0].pivot = "OTHER"  # type: ignore[misc]


def test_find_angles_compound_splits_and_trivial_filtering():
    expected_splits = {
        "NOTABLE": ("NO", "TABLE"),
        "NOWHERE": ("NOW", "HERE"),
        "CAREFREE": ("CARE", "FREE"),
        "OUTCOME": ("OUT", "COME"),
        "SEASON": ("SEA", "SON"),
    }
    for answer, parts in expected_splits.items():
        splits = [a for a in find_angles(answer) if a.kind == "compound-split"]
        assert any(a.senses_or_parts == parts for a in splits), f"missing {parts} for {answer}"
        assert all("pun" in a.allowed_lanes for a in splits)

    # Trivial 1-letter or suffix-only splits are filtered out
    award_splits = [a for a in find_angles("AWARD") if a.kind == "compound-split"]
    assert all(min(len(p) for p in a.senses_or_parts) >= 2 for a in award_splits)

    darkness_splits = [a for a in find_angles("DARKNESS") if a.kind == "compound-split"]
    assert not any(a.senses_or_parts == ("DARK", "NESS") for a in darkness_splits)

    notable_splits = [a for a in find_angles("NOTABLE") if a.kind == "compound-split"]
    assert not any(a.senses_or_parts == ("NOT", "ABLE") for a in notable_splits)

    # Custom wordlist overrides split dictionary cleanly
    custom = [
        a
        for a in find_angles("ZAPGUN", wordlist=["ZAP", "GUN"])
        if a.kind == "compound-split"
    ]
    assert len(custom) == 1 and custom[0].senses_or_parts == ("ZAP", "GUN")


def test_find_angles_agentive_er_and_comparative_exclusion():
    for word in ("FLOWER", "NUMBER", "BANKER", "DRESSER", "TENDER", "RANGER", "SHOWER", "BUMPER"):
        er_angles = [a for a in find_angles(word) if a.kind == "agentive-er"]
        assert len(er_angles) == 1, f"expected agentive-er for {word}"
        assert "pun" in er_angles[0].allowed_lanes

    # Dynamic stem fallback with custom wordlist
    whistler = [
        a
        for a in find_angles("WHISTLER", wordlist=["WHISTLE"])
        if a.kind == "agentive-er"
    ]
    assert len(whistler) == 1

    # Ordinary -ier comparatives should not emit agentive-er
    assert not any(a.kind == "agentive-er" for a in find_angles("SHADIER"))


def test_find_angles_capitonyms_and_g8_multilingual():
    for word in ("POLISH", "AUGUST"):
        caps = [a for a in find_angles(word) if a.kind == "capitonym"]
        assert len(caps) == 1
        assert "pun" in caps[0].allowed_lanes

    for word in ("GIFT", "RAT", "ELF", "BAD", "KIND"):
        ff_default = [a for a in find_angles(word) if a.kind == "false-friend"]
        assert len(ff_default) == 1
        assert "pun" in ff_default[0].allowed_lanes
        assert "language-cue" in ff_default[0].allowed_lanes
        # Filtering to Spanish excludes German-only false friends
        assert not any(
            a.kind == "false-friend" for a in find_angles(word, languages=("es",))
        )

    for word, lang in (("BROT", "de"), ("KRUH", "sl"), ("SALA", "es"), ("TAK", "pl")):
        cues = [a for a in find_angles(word, languages=(lang,)) if a.kind == "language-cue"]
        assert len(cues) == 1
        assert cues[0].allowed_lanes == ("language-cue",)

    # English-only disables foreign cues and false friends
    assert not any(
        a.kind in {"false-friend", "language-cue"}
        for a in find_angles("GIFT", languages=("en",))
    )

    for cross_word in ("SOL", "DOM"):
        kinds = {a.kind for a in find_angles(cross_word)}
        assert "false-friend" in kinds and "language-cue" in kinds


def test_find_angles_hidden_word_and_structural_lanes():
    hidden = [a for a in find_angles("ORE") if a.kind == "hidden-word"]
    assert len(hidden) == 1
    carrier_phrase, split_spec = hidden[0].senses_or_parts
    assert "ORE" in carrier_phrase.replace(" ", "").upper()
    assert "+" in split_spec

    assert any(a.kind == "spoken-equivalent" for a in find_angles("NOWAY"))
    assert any(a.kind == "nonverbal-expression" for a in find_angles("SIGH"))
    assert any(a.kind == "metalinguistic" for a in find_angles("ASAP"))
    assert any(a.kind == "metalinguistic" for a in find_angles("XIV"))
    assert any(a.kind == "fill-blank" for a in find_angles("BEANS"))


def test_find_angles_is_deterministic_and_coverage_is_counts_only():
    board = [
        "CRANE",
        "NOTABLE",
        "FLOWER",
        "POLISH",
        "GIFT",
        "NOWAY",
        "SIGH",
        "ASAP",
        "BEANS",
        "BROT",
        "QUARTZ",
    ]
    assert find_angles("NOTABLE") == find_angles("NOTABLE")
    report = board_angle_coverage(board)
    assert report["version"] == CLUE_ANGLES_VERSION
    assert report["totalEntries"] == len(board)
    assert report["entriesWithAnyAngle"] >= 10
    assert report["entriesWithWordplayAngle"] >= 5
    serialized = json.dumps(report)
    for answer in ("NOTABLE", "QUARTZ", "CRANE"):
        assert answer not in serialized
