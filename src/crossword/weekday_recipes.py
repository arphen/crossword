"""Versioned Monday-Saturday weekday voice recipes and lane router (G4/G5).

Recipes define each weekday's editorial voice, target lane mix across the
eight clue lanes, clue-length targets, obliqueness level, and per-lane prompt
templates backed by original exemplars.  ``route_board_entries`` maps a board's
answers plus discovered ``ClueAngle`` objects deterministically onto lanes so
every non-definition clue starts from a witnessed mechanism.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

from .clue_angles import ClueAngle, find_angles

WEEKDAY_RECIPES_VERSION = "private-weekday-recipes-v1"

LANES: tuple[str, ...] = (
    "pun",
    "fill-blank",
    "spoken-equivalent",
    "nonverbal-expression",
    "metalinguistic",
    "language-cue",
    "oblique-definition",
    "definition",
)

WEEKDAYS: tuple[str, ...] = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
)


@dataclass(frozen=True)
class LaneTemplate:
    """Prompt template, witness contract, and original exemplars for one lane."""

    lane: str
    instruction: str
    witness_requirement: str
    exemplars: tuple[tuple[str, str], ...]

    def format_prompt(
        self,
        answer: str,
        *,
        weekday_voice: str,
        clue_length_target: tuple[int, int],
        obliqueness: str,
        angle: ClueAngle | None = None,
    ) -> str:
        min_w, max_w = clue_length_target
        examples_block = "\n".join(
            f"- {ex_answer}: {ex_clue}" for ex_answer, ex_clue in self.exemplars
        )
        angle_line = (
            f"Angle mechanism ({angle.kind}): {angle.prompt_hint}"
            if angle is not None
            else "Angle mechanism: craft cleanly within the lane rules without repeating the answer."
        )
        return (
            f"Lane: {self.lane}\n"
            f"Editorial voice: {weekday_voice} (obliqueness={obliqueness}, "
            f"target {min_w}-{max_w} words)\n"
            f"Instruction: {self.instruction}\n"
            f"Witness requirement: {self.witness_requirement}\n"
            f"Original exemplars:\n{examples_block}\n"
            f"Target answer: {answer}\n"
            f"{angle_line}"
        )


@dataclass(frozen=True)
class WeekdayRecipe:
    """Versioned editorial voice and lane-quota specification for a weekday."""

    version: str
    id: str
    weekday: str
    voice: str
    obliqueness: str
    obliqueness_score: float
    clue_length_target: tuple[int, int]
    target_max_chars: int
    lane_shares: Mapping[str, float]
    lane_templates: Mapping[str, LaneTemplate]


@dataclass(frozen=True)
class RoutedEntry:
    """Deterministic lane + angle assignment for one board entry."""

    entry_id: str
    answer: str
    lane: str
    angle: ClueAngle | None
    weekday: str
    recipe_id: str
    prompt: str


# All exemplars below are original, invented for this repository (never mined
# from published archives), and satisfy ``clue_witness.py`` surface contracts.
LANE_TEMPLATES: Mapping[str, LaneTemplate] = MappingProxyType(
    {
        "pun": LaneTemplate(
            lane="pun",
            instruction=(
                "Write a playful '?' wordplay clue built on the supplied angle "
                "(second sense, compound reparse, -er agentive reading, capitonym, "
                "or false friend). Make the surface read naturally on its own and end with '?'."
            ),
            witness_requirement="Ends with '?' and pivots on a witnessed angle.",
            exemplars=(
                ("SCALES", "Piano pupil's daily weigh-in?"),
                ("TELLER", "Branch specialist?"),
                ("AUCTIONEER", "One with a lot to offer?"),
                ("FLOWER", "Mountain stream, literally?"),
                ("NOWHERE", "At this very spot, or not anywhere?"),
            ),
        ),
        "fill-blank": LaneTemplate(
            lane="fill-blank",
            instruction=(
                "Write a crisp fill-in-the-blank clue using an everyday collocation "
                "or idiom with '___' replacing the target answer."
            ),
            witness_requirement="Contains '___' (three underscores) and omits the answer stem.",
            exemplars=(
                ("BEANS", "Spill the ___"),
                ("TIME", "Once upon a ___"),
                ("ICE", "Break the ___"),
                ("CLOUD", "On ___ nine"),
                ("SALT", "Worth one's ___"),
            ),
        ),
        "spoken-equivalent": LaneTemplate(
            lane="spoken-equivalent",
            instruction=(
                "Write a conversational utterance in double quotes that someone "
                "might naturally say aloud, followed by '(Spoken equivalent)'."
            ),
            witness_requirement="Double-quoted utterance plus '(Spoken equivalent)' label.",
            exemplars=(
                ("NOWAY", '"Not a chance!" (Spoken equivalent)'),
                ("ISEE", '"Ah, that makes sense" (Spoken equivalent)'),
                ("OHNO", '"Say it isn\'t so!" (Spoken equivalent)'),
                ("ALAS", '"What a pity" (Spoken equivalent)'),
                ("HOLDON", '"Wait a second!" (Spoken equivalent)'),
            ),
        ),
        "nonverbal-expression": LaneTemplate(
            lane="nonverbal-expression",
            instruction=(
                "Write a concise stage-direction cue inside square brackets "
                "describing the sound, gesture, or reaction."
            ),
            witness_requirement="Entire clue wrapped in '[...]' brackets.",
            exemplars=(
                ("SIGH", "[Sound of weary relief]"),
                ("GASP", "[Sharp intake of breath]"),
                ("SHRUG", "[Silent shoulder lift]"),
                ("WINK", "[Playful single-eye blink]"),
                ("AHEM", "[Polite throat-clearing]"),
            ),
        ),
        "metalinguistic": LaneTemplate(
            lane="metalinguistic",
            instruction=(
                "Clue an abbreviation, initialism, or short code cleanly using an "
                "explicit brevity signal ('briefly', 'for short', or '(Abbr.)')."
            ),
            witness_requirement="Includes 'briefly', 'for short', or '(Abbr.)'.",
            exemplars=(
                ("ASAP", "Right away, briefly"),
                ("ETC", "And the rest, briefly"),
                ("EST", "Boston winter zone (Abbr.)"),
                ("NASA", "Moon-landing agency (Abbr.)"),
                ("RSVP", "Invitation letters, briefly"),
            ),
        ),
        "language-cue": LaneTemplate(
            lane="language-cue",
            instruction=(
                "Clue a German, Slovenian, Spanish, or Polish word (or bilingual "
                "false friend) using a clear language or city cue."
            ),
            witness_requirement="Includes a clear language or city indicator (e.g. German, Warsaw).",
            exemplars=(
                ("BROT", "German bakery staple"),
                ("TAK", "Warsaw 'yes'"),
                ("AMIGO", "Madrid companion"),
                ("KRUH", "Slovenian loaf"),
                ("SOL", "Spanish sun"),
            ),
        ),
        "oblique-definition": LaneTemplate(
            lane="oblique-definition",
            instruction=(
                "Write an indirect, lateral, or deliberately understated definition "
                "without repeating the answer or adding a trailing '?'."
            ),
            witness_requirement="Fair semantic definition with misdirectional framing; no '?'.",
            exemplars=(
                ("CURIE", "Two-time Nobel pioneer behind polonium"),
                ("OPERA", "Art form with overtures and high notes"),
                ("TIDE", "Coastal rise driven from afar"),
                ("COMPASS", "Pocket guide that favors the north"),
                ("ECHO", "Reply that borrows its own question"),
            ),
        ),
        "definition": LaneTemplate(
            lane="definition",
            instruction=(
                "Write a clear, grammatical, approachable definition matching the "
                "answer's part of speech, number, and tense."
            ),
            witness_requirement="Direct grammatical definition without answer-stem leaks.",
            exemplars=(
                ("SOFA", "Living room seating for three"),
                ("ACORN", "Seed of an oak tree"),
                ("ORBIT", "Path of a planet"),
                ("PIANO", "Keyboard instrument with pedals"),
                ("BRUSH", "Painter's bristle tool"),
            ),
        ),
    }
)


def _make_recipe(
    *,
    weekday: str,
    voice: str,
    obliqueness: str,
    obliqueness_score: float,
    clue_length_target: tuple[int, int],
    target_max_chars: int,
    shares: dict[str, float],
) -> WeekdayRecipe:
    total = sum(shares.values())
    if abs(total - 1.0) > 1e-6:
        raise ValueError(f"{weekday} lane shares must sum to 1.0, got {total}")
    if set(shares) != set(LANES):
        raise ValueError(f"{weekday} lane shares must cover exact LANES")
    return WeekdayRecipe(
        version=WEEKDAY_RECIPES_VERSION,
        id=f"{weekday}-voice-v1",
        weekday=weekday,
        voice=voice,
        obliqueness=obliqueness,
        obliqueness_score=obliqueness_score,
        clue_length_target=clue_length_target,
        target_max_chars=target_max_chars,
        lane_shares=MappingProxyType(dict(shares)),
        lane_templates=LANE_TEMPLATES,
    )


WEEKDAY_RECIPES: Mapping[str, WeekdayRecipe] = MappingProxyType(
    {
        "monday": _make_recipe(
            weekday="monday",
            voice="Friendly, direct, welcoming clues with dependable footholds",
            obliqueness="low",
            obliqueness_score=0.15,
            clue_length_target=(2, 7),
            target_max_chars=54,
            shares={
                "definition": 0.72,
                "fill-blank": 0.12,
                "metalinguistic": 0.05,
                "pun": 0.04,
                "spoken-equivalent": 0.03,
                "nonverbal-expression": 0.02,
                "language-cue": 0.02,
                "oblique-definition": 0.00,
            },
        ),
        "tuesday": _make_recipe(
            weekday="tuesday",
            voice="Playful-light clues mixing gentle second readings, blanks, and spoken lines",
            obliqueness="mild",
            obliqueness_score=0.30,
            clue_length_target=(2, 7),
            target_max_chars=52,
            shares={
                "definition": 0.50,
                "oblique-definition": 0.12,
                "fill-blank": 0.11,
                "pun": 0.10,
                "spoken-equivalent": 0.06,
                "metalinguistic": 0.05,
                "nonverbal-expression": 0.03,
                "language-cue": 0.03,
            },
        ),
        "wednesday": _make_recipe(
            weekday="wednesday",
            voice="Lively balanced wordplay with crisp '?' pivots, blanks, and spoken clues",
            obliqueness="moderate",
            obliqueness_score=0.50,
            clue_length_target=(2, 7),
            target_max_chars=48,
            shares={
                "definition": 0.30,
                "oblique-definition": 0.22,
                "pun": 0.18,
                "fill-blank": 0.10,
                "spoken-equivalent": 0.07,
                "metalinguistic": 0.05,
                "nonverbal-expression": 0.04,
                "language-cue": 0.04,
            },
        ),
        "thursday": _make_recipe(
            weekday="thursday",
            voice="Tricky, misdirectional clues with layered second readings and lateral pivots",
            obliqueness="high",
            obliqueness_score=0.70,
            clue_length_target=(2, 6),
            target_max_chars=46,
            shares={
                "oblique-definition": 0.34,
                "pun": 0.22,
                "definition": 0.16,
                "fill-blank": 0.08,
                "spoken-equivalent": 0.07,
                "language-cue": 0.05,
                "nonverbal-expression": 0.04,
                "metalinguistic": 0.04,
            },
        ),
        "friday": _make_recipe(
            weekday="friday",
            voice="Terse, oblique, clever clues favoring lateral framing over literal glosses",
            obliqueness="high-terse",
            obliqueness_score=0.85,
            clue_length_target=(1, 5),
            target_max_chars=42,
            shares={
                "oblique-definition": 0.48,
                "pun": 0.22,
                "definition": 0.12,
                "spoken-equivalent": 0.06,
                "nonverbal-expression": 0.04,
                "metalinguistic": 0.03,
                "language-cue": 0.03,
                "fill-blank": 0.02,
            },
        ),
        "saturday": _make_recipe(
            weekday="saturday",
            voice="Economical, maximally oblique, clever clues with patient crossings",
            obliqueness="maximum",
            obliqueness_score=0.95,
            clue_length_target=(1, 5),
            target_max_chars=40,
            shares={
                "oblique-definition": 0.56,
                "pun": 0.20,
                "definition": 0.08,
                "spoken-equivalent": 0.06,
                "nonverbal-expression": 0.04,
                "metalinguistic": 0.03,
                "language-cue": 0.02,
                "fill-blank": 0.01,
            },
        ),
    }
)


def get_weekday_recipe(weekday: str) -> WeekdayRecipe:
    """Return the versioned editorial recipe for Monday-Saturday."""
    key = str(weekday).strip().casefold()
    recipe = WEEKDAY_RECIPES.get(key)
    if recipe is None:
        supported = ", ".join(WEEKDAYS)
        raise ValueError(f"Unsupported weekday {weekday!r}; expected one of: {supported}")
    return recipe


def render_lane_prompt(
    weekday: str,
    lane: str,
    answer: str,
    angle: ClueAngle | None = None,
) -> str:
    """Render a lane-specific clue prompt using the weekday's voice recipe."""
    recipe = get_weekday_recipe(weekday)
    template = recipe.lane_templates.get(lane)
    if template is None:
        raise ValueError(f"Unsupported lane {lane!r}")
    return template.format_prompt(
        answer,
        weekday_voice=recipe.voice,
        clue_length_target=recipe.clue_length_target,
        obliqueness=recipe.obliqueness,
        angle=angle,
    )


def _allocate_lane_quotas(total: int, shares: Mapping[str, float]) -> dict[str, int]:
    """Largest-remainder rounding of ``total`` entries across lanes."""
    if total <= 0:
        return {lane: 0 for lane in LANES}
    raw = {lane: shares[lane] * total for lane in LANES}
    quotas = {lane: int(raw[lane]) for lane in LANES}
    remainder = total - sum(quotas.values())
    ranked = sorted(
        LANES,
        key=lambda lane: (-(raw[lane] - quotas[lane]), -shares[lane], LANES.index(lane)),
    )
    for lane in ranked[:remainder]:
        quotas[lane] += 1
    return quotas


_ANGLE_KIND_PRIORITY: dict[str, int] = {
    "polyseme": 0,
    "false-friend": 1,
    "capitonym": 2,
    "agentive-er": 3,
    "compound-split": 4,
    "hidden-word": 5,
    "language-cue": 6,
    "spoken-equivalent": 7,
    "nonverbal-expression": 8,
    "metalinguistic": 9,
    "fill-blank": 10,
}

# Assign scarcest/most-specific structural lanes first so they are not starved.
_ASSIGNMENT_ORDER: tuple[str, ...] = (
    "language-cue",
    "nonverbal-expression",
    "metalinguistic",
    "spoken-equivalent",
    "pun",
    "fill-blank",
)


def _seeded_tiebreak(seed: int, lane: str, entry_id: str) -> str:
    payload = f"{seed}:{lane}:{entry_id}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _best_angle_for_lane(angles: Sequence[ClueAngle], lane: str) -> ClueAngle | None:
    eligible = [angle for angle in angles if lane in angle.allowed_lanes]
    if not eligible:
        return None
    eligible.sort(key=lambda a: (_ANGLE_KIND_PRIORITY.get(a.kind, 99), a.kind, a.witness))
    return eligible[0]


def route_board_entries(
    entries: Sequence[Mapping[str, object] | str],
    weekday: str,
    *,
    seed: int = 0,
    angles_by_id: Mapping[str, Sequence[ClueAngle]] | None = None,
    languages: Iterable[str] = (),
) -> tuple[RoutedEntry, ...]:
    """Deterministically assign each entry a target lane and matched ``ClueAngle``.

    Specialized lanes (``language-cue``, ``nonverbal-expression``,
    ``metalinguistic``, ``spoken-equivalent``, ``pun``, ``fill-blank``) are
    only assigned to entries with a matching angle, preserving witness
    integrity.  Unfilled specialized quota spills cleanly to
    ``oblique-definition`` (or ``definition`` on low-obliqueness days).
    """
    recipe = get_weekday_recipe(weekday)
    normalized: list[tuple[str, str, tuple[ClueAngle, ...]]] = []
    for idx, item in enumerate(entries):
        if isinstance(item, Mapping):
            entry_id = str(item.get("id") or item.get("entryId") or f"E{idx}")
            answer = str(item.get("answer", "")).strip().upper()
        else:
            entry_id = f"E{idx}"
            answer = str(item).strip().upper()
        if angles_by_id is not None and entry_id in angles_by_id:
            entry_angles = tuple(angles_by_id[entry_id])
        else:
            entry_angles = find_angles(answer, languages=languages)
        normalized.append((entry_id, answer, entry_angles))

    quotas = _allocate_lane_quotas(len(normalized), recipe.lane_shares)
    assigned: dict[int, tuple[str, ClueAngle | None]] = {}
    spillover = 0

    for lane in _ASSIGNMENT_ORDER:
        target = quotas.get(lane, 0)
        if target <= 0:
            continue
        candidates: list[tuple[int, str, ClueAngle]] = []
        for idx, (entry_id, _answer, entry_angles) in enumerate(normalized):
            if idx in assigned:
                continue
            matched = _best_angle_for_lane(entry_angles, lane)
            if matched is not None:
                candidates.append((idx, entry_id, matched))
        candidates.sort(
            key=lambda row: (
                _ANGLE_KIND_PRIORITY.get(row[2].kind, 99),
                _seeded_tiebreak(seed, lane, row[1]),
                row[0],
            )
        )
        chosen = candidates[:target]
        for idx, _entry_id, angle in chosen:
            assigned[idx] = (lane, angle)
        if len(chosen) < target:
            spillover += target - len(chosen)

    # Route remaining entries across oblique-definition and definition.
    remaining_indices = [idx for idx in range(len(normalized)) if idx not in assigned]
    oblique_target = quotas.get("oblique-definition", 0)
    if spillover > 0 and recipe.obliqueness_score >= 0.45:
        oblique_target += spillover
    oblique_target = min(oblique_target, len(remaining_indices))

    if oblique_target > 0:
        oblique_candidates: list[tuple[int, int, str, ClueAngle | None]] = []
        for idx in remaining_indices:
            entry_id, _answer, entry_angles = normalized[idx]
            matched = _best_angle_for_lane(entry_angles, "oblique-definition")
            has_angle_rank = 0 if matched is not None else 1
            oblique_candidates.append(
                (has_angle_rank, idx, entry_id, matched)
            )
        oblique_candidates.sort(
            key=lambda row: (
                row[0],
                _ANGLE_KIND_PRIORITY.get(row[3].kind, 99) if row[3] else 99,
                _seeded_tiebreak(seed, "oblique-definition", row[2]),
                row[1],
            )
        )
        for _rank, idx, _entry_id, angle in oblique_candidates[:oblique_target]:
            assigned[idx] = ("oblique-definition", angle)

    for idx in range(len(normalized)):
        if idx not in assigned:
            assigned[idx] = ("definition", None)

    routed: list[RoutedEntry] = []
    for idx, (entry_id, answer, _entry_angles) in enumerate(normalized):
        lane, angle = assigned[idx]
        prompt = render_lane_prompt(recipe.weekday, lane, answer, angle=angle)
        routed.append(
            RoutedEntry(
                entry_id=entry_id,
                answer=answer,
                lane=lane,
                angle=angle,
                weekday=recipe.weekday,
                recipe_id=recipe.id,
                prompt=prompt,
            )
        )
    return tuple(routed)


def summarize_board_routing(routed: Sequence[RoutedEntry]) -> dict[str, object]:
    """Return a counts-only summary of lane mix and angle backing."""
    lane_counts = Counter(item.lane for item in routed)
    angle_kind_counts = Counter(item.angle.kind for item in routed if item.angle is not None)
    return {
        "version": WEEKDAY_RECIPES_VERSION,
        "totalEntries": len(routed),
        "weekday": routed[0].weekday if routed else None,
        "recipeId": routed[0].recipe_id if routed else None,
        "laneCounts": dict(sorted(lane_counts.items())),
        "angleBackedCount": sum(1 for item in routed if item.angle is not None),
        "angleKindCounts": dict(sorted(angle_kind_counts.items())),
    }
