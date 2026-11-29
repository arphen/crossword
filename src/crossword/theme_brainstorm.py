"""Structured Mon–Thu theme + revealer brainstormer and Fri–Sat seed proposer (G6).

Uses ``clue_model.resolve_adapter`` (with an injectable ``chat_fn`` for
deterministic offline tests), validates and repairs LLM output against strict
``xfill`` grid constraints, and falls back cleanly to an original curated
built-in seed pool when model output is unavailable, malformed, or unplaceable.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import requests

from .clue_model import AdapterError, ChatCall, resolve_adapter, run_chat

THEMED_WEEKDAYS: frozenset[str] = frozenset({"monday", "tuesday", "wednesday", "thursday"})
THEMELESS_WEEKDAYS: frozenset[str] = frozenset({"friday", "saturday"})
SUPPORTED_WEEKDAYS: frozenset[str] = THEMED_WEEKDAYS | THEMELESS_WEEKDAYS

_ANSWER_RE = re.compile(r"^[A-Z]{3,15}$")
_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_CODE_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)

_MIN_THEMED_ENTRIES = 3
_MAX_THEMED_ENTRIES = 4
_MIN_THEMELESS_ENTRIES = 2
_MAX_THEMELESS_ENTRIES = 4
_MIN_THEMELESS_LEN = 7


@dataclass(frozen=True)
class ThemeEntry:
    """One proposed grid entry with an editorial angle hint for cluing."""

    answer: str
    angle_hint: str

    def to_dict(self) -> dict[str, str]:
        return {"answer": self.answer, "angle_hint": self.angle_hint}


@dataclass(frozen=True)
class ThemeRevealer:
    """Revealer answer and concise explanation tying themed entries together."""

    entry: str
    explanation: str

    def to_dict(self) -> dict[str, str]:
        return {"entry": self.entry, "explanation": self.explanation}


@dataclass(frozen=True)
class ThemeProposal:
    """Validated theme or themeless seed proposal ready for grid construction."""

    weekday: str
    mode: str
    title: str
    revealer: ThemeRevealer | None
    entries: tuple[ThemeEntry, ...]
    concept: str
    source: str

    @property
    def answer_strings(self) -> tuple[str, ...]:
        return tuple(entry.answer for entry in self.entries)

    def to_dict(self) -> dict[str, Any]:
        return {
            "weekday": self.weekday,
            "mode": self.mode,
            "title": self.title,
            "revealer": self.revealer.to_dict() if self.revealer is not None else None,
            "entries": [entry.to_dict() for entry in self.entries],
            "concept": self.concept,
            "source": self.source,
        }


def normalize_entry_answer(raw: Any) -> str | None:
    """Normalize a candidate answer to pure A-Z if valid for ``xfill``, else None.

    Strips ASCII spaces and hyphens during repair so phrases like ``"BLUE GRASS BAND"``
    or ``"short-wave radio"`` become ``"BLUEGRASSBAND"`` / ``"SHORTWAVERADIO"``;
    rejects anything with non-letter characters, length outside ``3..15``, or
    length ``12`` (which has no legal centered placement in a 15×15 grid).
    """
    if not isinstance(raw, str):
        return None
    cleaned = re.sub(r"[\s-]+", "", raw.strip()).upper()
    if not _ANSWER_RE.fullmatch(cleaned) or len(cleaned) == 12:
        return None
    return cleaned


def is_valid_xfill_entry(answer: str) -> bool:
    """Return True if *answer* satisfies strict ``xfill`` theme constraints."""
    return (
        isinstance(answer, str)
        and _ANSWER_RE.fullmatch(answer) is not None
        and len(answer) != 12
    )


def has_symmetric_lengths(lengths: Sequence[int]) -> bool:
    """Return True if *lengths* is a 3–4 entry 180-degree symmetric length tuple."""
    return (
        _MIN_THEMED_ENTRIES <= len(lengths) <= _MAX_THEMED_ENTRIES
        and list(lengths) == list(reversed(lengths))
    )


def _select_symmetric_theme_entries(candidates: Sequence[ThemeEntry]) -> tuple[ThemeEntry, ...] | None:
    """Find a 4-entry or 3-entry 180-degree symmetric subset from *candidates*.

    Preserves candidate order when already symmetric; otherwise pairs equal-length
    entries into ``(a, b, b, a)`` (preferred) or ``(a, b, a)`` / ``(a, a, a)``.
    """
    if len(candidates) < _MIN_THEMED_ENTRIES:
        return None

    # Fast path: the first 4 or 3 entries already form a symmetric tuple.
    if len(candidates) >= 4:
        first_four = candidates[:4]
        if has_symmetric_lengths([len(e.answer) for e in first_four]):
            return tuple(first_four)
    if len(candidates) == 3 and has_symmetric_lengths([len(e.answer) for e in candidates]):
        return tuple(candidates)

    by_len: dict[int, list[ThemeEntry]] = defaultdict(list)
    for entry in candidates:
        by_len[len(entry.answer)].append(entry)

    # Try 4-entry symmetric pairing: (a, b, b, a) or (a, a, a, a).
    pair_lengths = [length for length, group in by_len.items() if len(group) >= 2]
    if len(pair_lengths) >= 2:
        outer_len, inner_len = pair_lengths[0], pair_lengths[1]
        outer = by_len[outer_len]
        inner = by_len[inner_len]
        return (outer[0], inner[0], inner[1], outer[1])
    for length, group in by_len.items():
        if len(group) >= 4:
            return tuple(group[:4])

    # Fall back to 3-entry symmetric pairing: (a, b, a) or (a, a, a).
    for outer_len in pair_lengths:
        outer = by_len[outer_len]
        for candidate in candidates:
            if candidate is not outer[0] and candidate is not outer[1]:
                return (outer[0], candidate, outer[1])
    for group in by_len.values():
        if len(group) >= 3:
            return tuple(group[:3])
    return None


BUILTIN_THEME_SEEDS: dict[str, tuple[ThemeProposal, ...]] = {
    "monday": (
        ThemeProposal(
            weekday="monday",
            mode="themed",
            title="True Colors",
            revealer=ThemeRevealer(
                entry="COLORWHEEL",
                explanation="Artist's reference hinted at by the color words starting each theme answer",
            ),
            entries=(
                ThemeEntry("GREENHOUSEGAS", "Botanical glass building's warming emission"),
                ThemeEntry("YELLOWFEVER", "Tropical viral illness, or gold-rush excitement"),
                ThemeEntry("BLACKCOFFEE", "Morning brew taken straight, no cream"),
                ThemeEntry("BLUEGRASSBAND", "Appalachian string ensemble with banjo and fiddle"),
            ),
            concept="Accessible everyday phrases opening with distinct hues",
            source="fallback",
        ),
        ThemeProposal(
            weekday="monday",
            mode="themed",
            title="Around the Year",
            revealer=ThemeRevealer(
                entry="FOURSEASONS",
                explanation="Quartet of calendar periods that begin the four theme answers",
            ),
            entries=(
                ThemeEntry("SPRINGCLEANING", "Annual decluttering ritual when windows open"),
                ThemeEntry("SUMMERHOUSE", "Warm-weather garden pavilion or lakeside retreat"),
                ThemeEntry("AUTUMNWINDS", "Crisp breezes shaking October leaves"),
                ThemeEntry("WINTEROLYMPICS", "Alpine and ice competition held every four years"),
            ),
            concept="Four familiar phrases led in order by the four seasons",
            source="fallback",
        ),
    ),
    "tuesday": (
        ThemeProposal(
            weekday="tuesday",
            mode="themed",
            title="Making Waves",
            revealer=ThemeRevealer(
                entry="SOUNDWAVES",
                explanation="Acoustic vibrations echoed in the theme answers",
            ),
            entries=(
                ThemeEntry("SHORTWAVERADIO", "Long-distance broadcast band heard across continents"),
                ThemeEntry("ECHOCHAMBER", "Reverberant room — or an insular online feed"),
                ThemeEntry("SOUNDTRACKS", "Film scores alongside footsteps on a forest trail"),
                ThemeEntry("WHISPERGALLERY", "Dome where soft speech carries clearly across the room"),
            ),
            concept="Acoustics and communication phrases connected by sound",
            source="fallback",
        ),
        ThemeProposal(
            weekday="tuesday",
            mode="themed",
            title="Light Work",
            revealer=ThemeRevealer(
                entry="PRISMATIC",
                explanation="Splitting illumination across natural and optical phenomena",
            ),
            entries=(
                ThemeEntry("REFRACTIONINDEX", "Optical measure of how glass bends a beam"),
                ThemeEntry("ULTRAVIOLET", "Invisible rays beyond the violet end of the spectrum"),
                ThemeEntry("CANDLELIGHT", "Warm wax-flame glow at an evening table"),
                ThemeEntry("BIOLUMINESCENCE", "Deep-sea or firefly glow made by living cells"),
            ),
            concept="Science and everyday forms of light and optics",
            source="fallback",
        ),
    ),
    "wednesday": (
        ThemeProposal(
            weekday="wednesday",
            mode="themed",
            title="Double Meanings",
            revealer=ThemeRevealer(
                entry="ALTEREGO",
                explanation="Second identity hinted at by the ambiguous lead words",
            ),
            entries=(
                ThemeEntry("POLISHSAUSAGE", "Krakow market link — or what shines up brass?"),
                ThemeEntry("SPRINGWATER", "Alpine bottle fill — or leap into the pool?"),
                ThemeEntry("SCALEFACTOR", "Map ratio — or climbing musical notes?"),
                ThemeEntry("CURRENTEVENTS", "Morning news briefing — or river rapids?"),
            ),
            concept="Playful phrases anchored by capitonyms and double-sense words",
            source="fallback",
        ),
        ThemeProposal(
            weekday="wednesday",
            mode="themed",
            title="Crossing Over",
            revealer=ThemeRevealer(
                entry="SPANNING",
                explanation="Connecting two banks, literally and figuratively",
            ),
            entries=(
                ThemeEntry("RAILROADBRIDGES", "Iron trestles carrying trains over valleys"),
                ThemeEntry("TOWERBRIDGE", "Bascule landmark spanning the Thames"),
                ThemeEntry("STONEBRIDGE", "Arched masonry crossing over a mountain stream"),
                ThemeEntry("COVEREDCROSSING", "Timber-roofed span built to shelter travelers"),
            ),
            concept="Bridges and crossings as literal structures and grid metaphor",
            source="fallback",
        ),
    ),
    "thursday": (
        ThemeProposal(
            weekday="thursday",
            mode="themed",
            title="Hidden Capitals",
            revealer=ThemeRevealer(
                entry="EUROTRIP",
                explanation="Journey across European capitals concealed inside ordinary entries",
            ),
            entries=(
                ThemeEntry("CARBONNEUTRAL", "Net-zero climate pledge concealing BONN"),
                ThemeEntry("HIBERNATION", "Deep winter sleep concealing BERN"),
                ThemeEntry("TIMBERLINES", "High-altitude tree boundaries concealing BERLIN"),
                ThemeEntry("CHROMEPLATING", "Mirror-bright metal finish concealing ROME"),
            ),
            concept="European capitals hidden seamlessly inside single-word entries",
            source="fallback",
        ),
        ThemeProposal(
            weekday="thursday",
            mode="themed",
            title="Wordplay Twist",
            revealer=ThemeRevealer(
                entry="ANAGRAM",
                explanation="Letter-scrambling trick pairing the outer and inner halves",
            ),
            entries=(
                ThemeEntry("LISTENCLOSELY", "Pay sharp attention — hiding an anagram of SILENT"),
                ThemeEntry("SILENTNIGHT", "Hushed carol — pairing with LISTEN"),
                ThemeEntry("HEARTWARMED", "Moved with affection — pairing with EARTH"),
                ThemeEntry("EARTHSCIENCES", "Geology and meteorology — pairing with HEART"),
            ),
            concept="Classic letter-anagram pairs embedded in symmetric entries",
            source="fallback",
        ),
    ),
    "friday": (
        ThemeProposal(
            weekday="friday",
            mode="themeless",
            title="Friday Marquee",
            revealer=None,
            entries=(
                ThemeEntry("SERENDIPITY", "Happy accident of discovery"),
                ThemeEntry("CHIAROSCURO", "Dramatic play of light and shadow in painting"),
                ThemeEntry("WANDERLUST", "Restless urge to travel"),
                ThemeEntry("KALEIDOSCOPIC", "Ever-shifting pattern of bright fragments"),
            ),
            concept="Lively, tactile marquee entries for a Friday themeless grid",
            source="fallback",
        ),
        ThemeProposal(
            weekday="friday",
            mode="themeless",
            title="European Voices",
            revealer=None,
            entries=(
                ThemeEntry("SCHRODINGER", "Vienna-born quantum pioneer of wave mechanics"),
                ThemeEntry("ESPRESSOTONIC", "Bitter-citrus summer cafe drink"),
                ThemeEntry("LJUBLJANA", "Riverfront capital beneath Julian Alps"),
                ThemeEntry("NOCTURNE", "Chopin night piece for solo piano"),
            ),
            concept="Science, music, and European café/city marquee seeds",
            source="fallback",
        ),
    ),
    "saturday": (
        ThemeProposal(
            weekday="saturday",
            mode="themeless",
            title="Saturday Stretch",
            revealer=None,
            entries=(
                ThemeEntry("THERMODYNAMICS", "Laws governing heat, work, and entropy"),
                ThemeEntry("ARCHIPELAGO", "Chain of islands scattered across a sea"),
                ThemeEntry("METAMORPHOSIS", "Kafka novella or biological transformation"),
                ThemeEntry("QUINTESSENTIAL", "Purest, most characteristic example"),
            ),
            concept="Long, oblique Saturday vocabulary with crisp crossings",
            source="fallback",
        ),
        ThemeProposal(
            weekday="saturday",
            mode="themeless",
            title="Night Shift",
            revealer=None,
            entries=(
                ThemeEntry("BIOLUMINESCENCE", "Cold living light in deep ocean trenches"),
                ThemeEntry("PALIMPSEST", "Scraped parchment bearing traces of earlier text"),
                ThemeEntry("VERISIMILITUDE", "Lifelike ring of truth in fiction"),
                ThemeEntry("SYNESTHESIA", "Cross-wired sensation of hearing colors"),
            ),
            concept="Rich Saturday literary and scientific marquee fill",
            source="fallback",
        ),
    ),
}


def _normalize_weekday(weekday: str) -> str:
    if not isinstance(weekday, str):
        raise ValueError(f"Unsupported weekday: {weekday!r}")
    day = weekday.strip().lower()
    if day not in SUPPORTED_WEEKDAYS:
        raise ValueError(f"Unsupported weekday: {weekday!r}")
    return day


def _mode_for_weekday(weekday: str) -> str:
    return "themed" if weekday in THEMED_WEEKDAYS else "themeless"


def _fallback_seed(
    weekday: str,
    *,
    seed: int | None = None,
    recent_titles: Sequence[str] = (),
) -> ThemeProposal:
    pool = BUILTIN_THEME_SEEDS[weekday]
    avoid = {title.strip().casefold() for title in recent_titles if isinstance(title, str)}
    candidates = [item for item in pool if item.title.casefold() not in avoid] or list(pool)
    index = abs(seed) % len(candidates) if isinstance(seed, int) else 0
    return candidates[index]


def _extract_response_text(response: Any) -> str:
    if isinstance(response, str):
        return response
    if isinstance(response, Mapping):
        if "message" in response and isinstance(response["message"], Mapping):
            content = response["message"].get("content", "")
            return content if isinstance(content, str) else ""
        if "choices" in response and isinstance(response["choices"], list) and response["choices"]:
            msg = response["choices"][0].get("message", {})
            if isinstance(msg, Mapping):
                content = msg.get("content", "")
                return content if isinstance(content, str) else ""
        return json.dumps(response)
    if hasattr(response, "json"):
        payload = response.json()
        return _extract_response_text(payload)
    return ""


def _parse_json_payload(raw_text: str) -> dict[str, Any] | None:
    cleaned = _THINK_BLOCK_RE.sub("", raw_text or "").strip()
    cleaned = _CODE_FENCE_RE.sub("", cleaned).strip()
    if not cleaned:
        return None
    try:
        parsed = json.loads(cleaned)
    except ValueError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start == -1 or end <= start:
            return None
        try:
            parsed = json.loads(cleaned[start : end + 1])
        except ValueError:
            return None
    return parsed if isinstance(parsed, dict) else None


def _parse_entries(raw_entries: Any, *, min_len: int) -> list[ThemeEntry]:
    if not isinstance(raw_entries, list):
        return []
    seen: set[str] = set()
    parsed: list[ThemeEntry] = []
    for item in raw_entries:
        if isinstance(item, str):
            raw_answer = item
            raw_hint = ""
        elif isinstance(item, Mapping):
            raw_answer = item.get("answer")
            raw_hint = item.get("angle_hint") or item.get("angleHint") or item.get("hint") or ""
        else:
            continue
        answer = normalize_entry_answer(raw_answer)
        if answer is None or len(answer) < min_len or answer in seen:
            continue
        seen.add(answer)
        hint = str(raw_hint).strip() if isinstance(raw_hint, str) else ""
        if not hint:
            hint = f"Clueable angle for {answer}"
        parsed.append(ThemeEntry(answer=answer, angle_hint=hint[:200]))
    return parsed


def validate_and_repair_proposal(
    payload: Mapping[str, Any] | None,
    weekday: str,
) -> ThemeProposal | None:
    """Validate and repair raw model JSON into a ``ThemeProposal``, or return None."""
    if not isinstance(payload, Mapping):
        return None
    day = _normalize_weekday(weekday)
    mode = _mode_for_weekday(day)

    raw_title = payload.get("title")
    title = raw_title.strip()[:80] if isinstance(raw_title, str) and raw_title.strip() else ""
    raw_concept = payload.get("concept")
    concept = (
        raw_concept.strip()[:240]
        if isinstance(raw_concept, str) and raw_concept.strip()
        else ""
    )

    if mode == "themed":
        if not title:
            return None
        raw_rev = payload.get("revealer")
        if not isinstance(raw_rev, Mapping):
            return None
        rev_entry = normalize_entry_answer(raw_rev.get("entry"))
        rev_expl = raw_rev.get("explanation")
        if rev_entry is None or not isinstance(rev_expl, str) or not rev_expl.strip():
            return None
        candidates = _parse_entries(payload.get("entries"), min_len=3)
        selected = _select_symmetric_theme_entries(candidates)
        if selected is None:
            return None
        return ThemeProposal(
            weekday=day,
            mode="themed",
            title=title,
            revealer=ThemeRevealer(entry=rev_entry, explanation=rev_expl.strip()[:240]),
            entries=selected,
            concept=concept or rev_expl.strip()[:240],
            source="model",
        )

    # Fri-Sat themeless marquee seed proposal
    candidates = _parse_entries(payload.get("entries"), min_len=_MIN_THEMELESS_LEN)
    if len(candidates) < _MIN_THEMELESS_ENTRIES:
        return None
    selected_themeless = tuple(candidates[:_MAX_THEMELESS_ENTRIES])
    return ThemeProposal(
        weekday=day,
        mode="themeless",
        title=title or f"{day.title()} Marquee",
        revealer=None,
        entries=selected_themeless,
        concept=concept or f"Lively marquee seeds for {day.title()} themeless construction",
        source="model",
    )


def _build_schema(mode: str) -> dict[str, Any]:
    entry_item = {
        "type": "object",
        "properties": {
            "answer": {"type": "string", "pattern": "^[A-Z]{3,15}$"},
            "angle_hint": {"type": "string", "minLength": 4, "maxLength": 200},
        },
        "required": ["answer", "angle_hint"],
        "additionalProperties": False,
    }
    if mode == "themed":
        return {
            "type": "object",
            "properties": {
                "title": {"type": "string", "minLength": 2, "maxLength": 80},
                "concept": {"type": "string", "minLength": 4, "maxLength": 240},
                "revealer": {
                    "type": "object",
                    "properties": {
                        "entry": {"type": "string", "pattern": "^[A-Z]{3,15}$"},
                        "explanation": {"type": "string", "minLength": 4, "maxLength": 240},
                    },
                    "required": ["entry", "explanation"],
                    "additionalProperties": False,
                },
                "entries": {
                    "type": "array",
                    "minItems": _MIN_THEMED_ENTRIES,
                    "maxItems": _MAX_THEMED_ENTRIES,
                    "items": entry_item,
                },
            },
            "required": ["title", "concept", "revealer", "entries"],
            "additionalProperties": False,
        }
    return {
        "type": "object",
        "properties": {
            "title": {"type": "string", "minLength": 2, "maxLength": 80},
            "concept": {"type": "string", "minLength": 4, "maxLength": 240},
            "entries": {
                "type": "array",
                "minItems": _MIN_THEMELESS_ENTRIES,
                "maxItems": _MAX_THEMELESS_ENTRIES,
                "items": entry_item,
            },
        },
        "required": ["title", "concept", "entries"],
        "additionalProperties": False,
    }


def _build_messages(weekday: str, mode: str, context: Mapping[str, Any]) -> list[dict[str, str]]:
    if mode == "themed":
        system_prompt = (
            "Propose a cohesive crossword theme and revealer for a 15x15 weekday grid. "
            "Prefer world, European, science, arts, philosophy, and lively everyday English. "
            "Return 3 or 4 distinct entries of pure A-Z letters (lengths 3-15, NEVER 12 letters) "
            "with 180-degree symmetric lengths such as (15,11,11,15), (13,11,11,13), "
            "(15,15,15), or (9,11,11,9). Include a short title, a revealer entry and "
            "explanation, and a concise angle_hint for each answer. Return only JSON."
        )
    else:
        system_prompt = (
            "Propose 2 to 4 lively, high-interest marquee seed answers for a 15x15 "
            "themeless Friday/Saturday crossword. Use pure A-Z letters, lengths 7-15, "
            "NEVER 12 letters. Favor fresh vocabulary, science, arts, philosophy, or "
            "world geography, with a concise angle_hint for each seed. Return only JSON."
        )
    user_payload = {
        "weekday": weekday,
        "mode": mode,
        "context": dict(context),
    }
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False, separators=(",", ":"))},
    ]


def brainstorm_theme(
    weekday: str,
    *,
    model: str | None = None,
    context: Mapping[str, Any] | None = None,
    seed: int | None = None,
    temperature: float = 0.7,
    timeout: float = 45.0,
    tokens: int = 500,
    chat_fn: Callable[[ChatCall], Any] | None = None,
    environ: Mapping[str, str] | None = None,
) -> ThemeProposal:
    """Brainstorm a validated Mon–Thu theme or Fri–Sat themeless seed proposal.

    Calls ``chat_fn`` when supplied (offline unit tests), otherwise resolves the
    model adapter via ``clue_model.resolve_adapter``. Always returns a validated
    ``ThemeProposal`` complying with ``xfill`` theme constraints, falling back
    cleanly to ``BUILTIN_THEME_SEEDS`` on network, adapter, schema, or length errors.
    """
    day = _normalize_weekday(weekday)
    mode = _mode_for_weekday(day)
    ctx = dict(context) if context else {}
    recent_titles = ctx.get("recent_titles", ())
    if not isinstance(recent_titles, (list, tuple)):
        recent_titles = ()

    call = ChatCall(
        model=(model or "local-theme-brainstorm"),
        messages=_build_messages(day, mode, ctx),
        schema=_build_schema(mode),
        timeout=timeout,
        tokens=tokens,
        temperature=temperature,
        seed=seed,
        purpose="theme-brainstorm",
    )

    try:
        if chat_fn is not None:
            response = chat_fn(call)
        else:
            adapter = resolve_adapter(model, environ)
            response = run_chat(adapter, call)
        raw_text = _extract_response_text(response)
        payload = _parse_json_payload(raw_text)
        proposal = validate_and_repair_proposal(payload, day)
        if proposal is not None:
            return proposal
    except (AdapterError, requests.RequestException, ValueError, TypeError, OSError):
        pass

    return _fallback_seed(day, seed=seed, recent_titles=recent_titles)
