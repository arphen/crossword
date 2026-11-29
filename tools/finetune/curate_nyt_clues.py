"""Curate local NYT crossword clues into answer-grouped mlx-lm chat JSONL.

Reads puzzle JSON files from a local archive directory (outside git), builds
the full-archive SQLite deduplication index (``archive_index.sqlite``), filters
cross-references / theme-dependent / malformed / answer-leaking clues, balances
across weekdays and clue styles, splits strictly by answer so no answer leaks
across train/valid/test, and emits ``mlx-lm`` chat JSONL plus a strictly
counts-only summary receipt.
"""

from __future__ import annotations

import argparse
import html
import json
import random
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC_DIR = _REPO_ROOT / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from crossword.clue_archive_dedup import (  # noqa: E402
    ArchiveDedupIndex,
    normalize_answer,
    normalize_clue,
)

DEFAULT_SOURCE_DIR = Path("/Users/swozny/projects/crossword_clue_answer_examples")
DEFAULT_OUT_DIR = Path("instance/finetune/dataset")
DEFAULT_DEDUP_DB = Path("instance/finetune/archive_index.sqlite")

WEEKDAYS = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)
_WEEKDAY_LOOKUP = {day.casefold(): day for day in WEEKDAYS}

CLUE_STYLES = (
    "wordplay_question",
    "fill_blank",
    "spoken_quote",
    "nonverbal",
    "abbreviation",
    "language_cue",
    "oblique_or_terse",
    "definition",
)

SYSTEM_PROMPT = (
    "You are an expert crossword constructor. Write a single crisp, fair, "
    "accurate crossword clue for the given answer, matching the requested "
    "length, weekday difficulty, and clue style. Output only the clue text, "
    "with no answer leak, no numbering, and no explanation."
)

STYLE_WEIGHTS: dict[str, float] = {
    "wordplay_question": 2.5,
    "fill_blank": 1.8,
    "spoken_quote": 2.0,
    "nonverbal": 2.0,
    "oblique_or_terse": 1.4,
    "language_cue": 1.3,
    "abbreviation": 1.0,
    "definition": 0.65,
}

WEEKDAY_WEIGHTS: dict[str, float] = {
    "Monday": 0.60,
    "Tuesday": 0.85,
    "Wednesday": 1.20,
    "Thursday": 1.35,
    "Friday": 1.50,
    "Saturday": 1.50,
    "Sunday": 1.05,
}

_CLUE_NUMBER_PREFIX_RE = re.compile(r"^\s*\d+\.\s*")
_ALPHA_ANSWER_RE = re.compile(r"^[A-Z]{3,21}$")
_JUNK_CLUE_RE = re.compile(r"^[-–—.*_\s]+$")
_HTML_OR_URL_RE = re.compile(r"(?:https?://|</?[a-z]+>)", re.IGNORECASE)
_PLACEHOLDER_CLUE_RE = re.compile(
    r"^(?:\[no clue\]|no clue|n/a|tbd|placeholder)$", re.IGNORECASE
)

_CROSS_REF_RE = re.compile(
    r"(?:\b\d+\s*[-–]?\s*(?:Across|Down)\b"
    r"|\b\d+\s*[-–]\s*,\s*\d+"
    r"|^\s*(?:See|With|After|Before|Following|Preceding|Part\s+\d+\s+of)\s+\d+\b"
    r"|\b(?:start|middle|end|first\s+word|last\s+word)\s+of\s+(?:a|the)\s+(?:quote|quip|riddle|saying)\b)",
    re.IGNORECASE,
)

_THEME_OR_VISUAL_RE = re.compile(
    r"(?:^\s*\*|\*\s*$|★"
    r"|\b(?:starred|circled|shaded|highlighted|gray\s+squares?|this\s+puzzle"
    r"|the\s+theme|theme\s+(?:answer|entry|entries|clue)|notepad|puzzle\s+note"
    r"|special\s+instructions|literal\s+hint\s+to|as\s+seen\s+in\s+(?:this|the)\s+grid)\b)",
    re.IGNORECASE,
)

_CIRCLES_REF_RE = re.compile(r"\b(?:circle[ds]?|shade[ds]?|highlight(?:ed)?)\b", re.IGNORECASE)
_NOTEPAD_REF_RE = re.compile(r"\b(?:see\s+(?:the\s+)?note|in\s+the\s+note)\b", re.IGNORECASE)

_FILL_BLANK_RE = re.compile(r"(?:_{2,}|(?:^|\s)\.{3,}(?:\s|$)|…)")
_NONVERBAL_WHOLE_RE = re.compile(r"^\s*\[[^\[\]]+\]\s*[?.!]?\s*$")
_NONVERBAL_TAIL_RE = re.compile(r"\s\[[^\[\]]+\]\s*[?.!]?\s*$")
_ABBR_TAG_RE = re.compile(r"[\[(]\s*(?:abbr\.?|sic)\s*[\])]", re.IGNORECASE)
_WHOLE_QUOTED_RE = re.compile(
    r"^\s*(?:\"[^\"\n]{2,}\"|“[^”\n]{2,}”|['‘][^'’\n]{2,}['’])[.!?]?\s*$"
)
_SPOKEN_MARKER_RE = re.compile(
    r"[\[(]\s*(?:spoken(?:\s+equivalent)?|utterance|said\s+aloud)\s*[\])]",
    re.IGNORECASE,
)
_SPOKEN_TAIL_RE = re.compile(
    r"^\s*[\"“][^\"”\n]{2,}[\"”]\s*(?:,?\s*(?:e\.g\.|cry|remark|reply|quips?|retort|response|chant|cheer))\b",
    re.IGNORECASE,
)
_ABBREVIATION_RE = re.compile(
    r"(?:[\[(]\s*abbr\.?\s*[\])]|\b(?:abbr\.?|inits\.?|for\s+short|briefly)\b)",
    re.IGNORECASE,
)
_LANGUAGE_RE = re.compile(
    r"(?:\b(?:French|Spanish|Italian|German|Latin|Dutch|Portuguese|Japanese|Greek|Hebrew|Arabic|Russian|Yiddish|Hawaiian)\b"
    r"|(?:^|:\s*)(?:Fr|Sp|Ger|It|Ital|Lat)\."
    r"|\b(?:in|from|to)\s+(?:Paris|Madrid|Rome|Berlin|Athens|Tokyo|Amsterdam|Lisbon|Vienna)\b"
    r"|\b(?:en\s+français|en\s+español|auf\s+deutsch|in\s+italiano)\b)",
    re.IGNORECASE,
)
_OBLIQUE_MARKER_RE = re.compile(
    r"(?:,\s*(?:perhaps|say|e\.g\.|for\s+one|so\s+to\s+speak|in\s+a\s+way)"
    r"|^\s*(?:kind\s+of|sort\s+of|one\s+way\s+to)\b)",
    re.IGNORECASE,
)

_DERIVATION_SUFFIXES = (
    "NESS",
    "MENT",
    "TION",
    "LESS",
    "FUL",
    "IVE",
    "LY",
    "AL",
    "EST",
    "ER",
    "ED",
    "ING",
    "ES",
    "S",
)
_DERIVATION_PREFIXES = ("MIS", "DIS", "NON", "UN", "IM", "IN", "RE")
_LEAK_STOPWORDS = frozenset(
    {
        "ALSO",
        "FROM",
        "HAVE",
        "INTO",
        "JUST",
        "LESS",
        "LIKE",
        "MORE",
        "MOST",
        "ONLY",
        "OVER",
        "SOME",
        "SUCH",
        "THAN",
        "THAT",
        "THEM",
        "THEN",
        "THEY",
        "THIS",
        "VERY",
        "WERE",
        "WHAT",
        "WHEN",
        "WHERE",
        "WHICH",
        "WILL",
        "WITH",
    }
)


@dataclass(frozen=True)
class CuratedExample:
    """One validated, curated NYT clue example."""

    answer: str
    clue: str
    length: int
    weekday: str
    style: str
    year: int
    clue_norm: str


def clean_clue_text(raw_clue: Any) -> str:
    """Strip puzzle clue numbering, unescape HTML entities, and normalize spaces."""
    if not isinstance(raw_clue, str):
        return ""
    text = html.unescape(raw_clue)
    text = _CLUE_NUMBER_PREFIX_RE.sub("", text)
    return " ".join(text.split())


def _derivational_stems(word: str) -> set[str]:
    bare = normalize_answer(word)
    if not bare:
        return set()
    if bare.endswith("IEST") and len(bare) > 5:
        return {bare, bare[:-4] + "Y"}
    if bare.endswith("IER") and len(bare) > 4:
        return {bare, bare[:-3] + "Y"}
    variants = {bare}
    cur = bare
    changed = True
    while changed:
        changed = False
        for suffix in _DERIVATION_SUFFIXES:
            if cur.endswith(suffix) and len(cur) - len(suffix) >= 3:
                if suffix == "S" and cur.endswith("SS"):
                    continue
                cur = cur[: -len(suffix)]
                variants.add(cur)
                changed = True
                break
    for base in list(variants):
        if len(base) >= 7:
            for prefix in _DERIVATION_PREFIXES:
                if base.startswith(prefix) and len(base) - len(prefix) >= 5:
                    variants.add(base[len(prefix) :])
                    break
    out = set(variants)
    for variant in list(variants):
        if variant.endswith("I") and len(variant) >= 3:
            out.add(variant[:-1] + "Y")
    return out


def has_answer_leak(answer: str, clue: str) -> bool:
    """Return True when the clue leaks the answer or a derivational stem of it."""
    ans = normalize_answer(answer)
    if len(ans) < 3 or not isinstance(clue, str) or not clue.strip():
        return False

    upper = clue.upper()
    clue_tokens = re.findall(r"[A-Z]+", upper)
    if not clue_tokens:
        return False

    if ans in clue_tokens:
        return True

    if len(ans) >= 5:
        stream = "".join(clue_tokens)
        boundaries: set[int] = set()
        cursor = 0
        for tok in clue_tokens:
            boundaries.add(cursor)
            cursor += len(tok)
        boundaries.add(cursor)
        idx = stream.find(ans)
        while idx >= 0:
            if idx in boundaries and (idx + len(ans)) in boundaries:
                return True
            idx = stream.find(ans, idx + 1)

    ans_stems = _derivational_stems(ans)
    for token in clue_tokens:
        if len(token) < 4 or token in _LEAK_STOPWORDS:
            continue
        if token in ans_stems:
            return True
        token_stems = _derivational_stems(token)
        if len(ans) >= 4 and ans in token_stems:
            return True
        shared = {stem for stem in (ans_stems & token_stems) if len(stem) >= 4}
        if shared:
            return True
    return False


def filter_reason(
    answer: str,
    clue: str,
    *,
    puzzle: dict[str, Any] | None = None,
) -> str | None:
    """Return a filter reason string if rejected, or None if acceptable."""
    ans = normalize_answer(answer)
    if not _ALPHA_ANSWER_RE.fullmatch(ans):
        return "malformed"
    if not isinstance(clue, str):
        return "malformed"
    cleaned = clue.strip()
    if len(cleaned) < 2 or len(cleaned) > 160:
        return "malformed"
    if _JUNK_CLUE_RE.match(cleaned) or _HTML_OR_URL_RE.search(cleaned) or _PLACEHOLDER_CLUE_RE.match(cleaned):
        return "malformed"

    if _CROSS_REF_RE.search(cleaned):
        return "cross_reference"
    if _THEME_OR_VISUAL_RE.search(cleaned):
        return "starred_or_theme"
    if isinstance(puzzle, dict):
        if puzzle.get("circles") or puzzle.get("shadecircles"):
            if _CIRCLES_REF_RE.search(cleaned):
                return "starred_or_theme"
        if puzzle.get("notepad") and _NOTEPAD_REF_RE.search(cleaned):
            return "starred_or_theme"

    if normalize_answer(cleaned) == ans or has_answer_leak(ans, cleaned):
        return "answer_leak"

    return None


def classify_clue_style(clue: str) -> str:
    """Classify a clue surface into one of the eight canonical styles."""
    text = clue.strip() if isinstance(clue, str) else ""
    if not text:
        return "definition"

    if _FILL_BLANK_RE.search(text):
        return "fill_blank"

    if not _ABBR_TAG_RE.search(text) and (
        _NONVERBAL_WHOLE_RE.match(text) or _NONVERBAL_TAIL_RE.search(text)
    ):
        return "nonverbal"

    if _WHOLE_QUOTED_RE.match(text) or _SPOKEN_MARKER_RE.search(text) or _SPOKEN_TAIL_RE.match(text):
        return "spoken_quote"

    if text.endswith("?"):
        return "wordplay_question"

    if _ABBREVIATION_RE.search(text):
        return "abbreviation"

    if _LANGUAGE_RE.search(text):
        return "language_cue"

    words = text.split()
    if len(words) <= 2 or _OBLIQUE_MARKER_RE.search(text):
        return "oblique_or_terse"

    return "definition"


def _parse_year(payload: dict[str, Any], path: Path) -> int | None:
    date_val = payload.get("date")
    if isinstance(date_val, str):
        parts = date_val.strip().split("/")
        if len(parts) == 3 and parts[2].isdigit():
            return int(parts[2])
    for parent in path.parents:
        if parent.name.isdigit() and len(parent.name) == 4:
            return int(parent.name)
    return None


def _normalize_weekday(raw_dow: Any) -> str | None:
    if not isinstance(raw_dow, str):
        return None
    return _WEEKDAY_LOOKUP.get(raw_dow.strip().casefold())


def iter_puzzle_files(source_dir: Path) -> list[Path]:
    """Return sorted puzzle JSON files under ``source_dir``."""
    if not source_dir.is_dir():
        return []
    return sorted(
        p for p in source_dir.rglob("*.json") if p.is_file() and ".git" not in p.parts
    )


def extract_puzzle_entries(
    payload: dict[str, Any],
    *,
    year_hint: int | None = None,
) -> tuple[list[tuple[str, str]], list[CuratedExample], Counter[str]]:
    """Extract raw archive pairs and candidate examples from one puzzle dict."""
    archive_pairs: list[tuple[str, str]] = []
    candidates: list[CuratedExample] = []
    rejected: Counter[str] = Counter()

    if not isinstance(payload, dict):
        rejected["malformed_puzzle"] += 1
        return archive_pairs, candidates, rejected

    answers_obj = payload.get("answers")
    clues_obj = payload.get("clues")
    if not isinstance(answers_obj, dict) or not isinstance(clues_obj, dict):
        rejected["malformed_puzzle"] += 1
        return archive_pairs, candidates, rejected

    weekday = _normalize_weekday(payload.get("dow"))
    year = year_hint if year_hint is not None else _parse_year(payload, Path("."))

    for direction in ("across", "down"):
        ans_list = answers_obj.get(direction)
        clue_list = clues_obj.get(direction)
        if not isinstance(ans_list, list) or not isinstance(clue_list, list):
            continue
        if len(ans_list) != len(clue_list):
            rejected["length_mismatch"] += 1
            continue
        for raw_ans, raw_clue in zip(ans_list, clue_list, strict=True):
            if not isinstance(raw_ans, str) or not isinstance(raw_clue, str):
                rejected["malformed"] += 1
                continue
            ans_norm = normalize_answer(raw_ans)
            clue_clean = clean_clue_text(raw_clue)
            if ans_norm and clue_clean:
                archive_pairs.append((ans_norm, clue_clean))

            reason = filter_reason(ans_norm, clue_clean, puzzle=payload)
            if reason is not None:
                rejected[reason] += 1
                continue
            if weekday is None or year is None:
                rejected["missing_metadata"] += 1
                continue
            clue_norm = normalize_clue(clue_clean)
            if not clue_norm:
                rejected["malformed"] += 1
                continue
            candidates.append(
                CuratedExample(
                    answer=ans_norm,
                    clue=clue_clean,
                    length=len(ans_norm),
                    weekday=weekday,
                    style=classify_clue_style(clue_clean),
                    year=year,
                    clue_norm=clue_norm,
                )
            )

    return archive_pairs, candidates, rejected


def _weighted_sample(
    records: list[CuratedExample],
    target_count: int,
    rng: random.Random,
    *,
    allow_upsample: bool,
) -> list[CuratedExample]:
    if not records or target_count <= 0:
        return []

    pool: list[CuratedExample] = []
    for item in records:
        weight = STYLE_WEIGHTS.get(item.style, 1.0) * WEEKDAY_WEIGHTS.get(item.weekday, 1.0)
        pool.append(item)
        if allow_upsample and weight >= 1.8:
            # Cap duplication at 2x so rare witty/Wed-Sat patterns get stronger
            # representation without overwhelming the set with exact repeats.
            pool.append(item)

    if len(pool) <= target_count:
        out = list(pool)
        rng.shuffle(out)
        return out

    # Efraimidis-Spirakis weighted sampling without replacement.
    scored: list[tuple[float, int, CuratedExample]] = []
    for idx, item in enumerate(pool):
        weight = STYLE_WEIGHTS.get(item.style, 1.0) * WEEKDAY_WEIGHTS.get(item.weekday, 1.0)
        u = max(rng.random(), 1e-12)
        key = u ** (1.0 / max(weight, 0.05))
        scored.append((key, idx, item))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    selected = [item for _, _, item in scored[:target_count]]
    rng.shuffle(selected)
    return selected


def split_by_answer(
    examples: Iterable[CuratedExample],
    *,
    seed: int = 42,
    valid_ratio: float = 0.05,
    test_ratio: float = 0.05,
) -> tuple[list[CuratedExample], list[CuratedExample], list[CuratedExample]]:
    """Split examples strictly by answer so no answer appears in multiple splits."""
    by_answer: dict[str, list[CuratedExample]] = defaultdict(list)
    for item in examples:
        by_answer[item.answer].append(item)

    answers = sorted(by_answer)
    rng = random.Random(seed)
    rng.shuffle(answers)

    n = len(answers)
    if n == 0:
        return [], [], []
    if n == 1:
        return list(by_answer[answers[0]]), [], []
    if n == 2:
        return list(by_answer[answers[0]]), [], list(by_answer[answers[1]])

    n_valid = max(1, round(n * valid_ratio)) if valid_ratio > 0 else 0
    n_test = max(1, round(n * test_ratio)) if test_ratio > 0 else 0
    while n_valid + n_test >= n:
        if n_valid >= n_test and n_valid > 1:
            n_valid -= 1
        elif n_test > 1:
            n_test -= 1
        else:
            break

    valid_keys = answers[:n_valid]
    test_keys = answers[n_valid : n_valid + n_test]
    train_keys = answers[n_valid + n_test :]

    train = [item for key in train_keys for item in by_answer[key]]
    valid = [item for key in valid_keys for item in by_answer[key]]
    test = [item for key in test_keys for item in by_answer[key]]
    return train, valid, test


def format_chat_record(example: CuratedExample) -> dict[str, Any]:
    """Format one example as an ``mlx-lm`` chat JSONL entry."""
    user_content = (
        f"Answer: {example.answer}\n"
        f"Length: {example.length}\n"
        f"Weekday: {example.weekday}\n"
        f"Style: {example.style}"
    )
    return {
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
            {"role": "assistant", "content": example.clue},
        ]
    }


def _write_jsonl(path: Path, records: Iterable[CuratedExample]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8") as handle:
        for item in records:
            handle.write(json.dumps(format_chat_record(item), ensure_ascii=False) + "\n")
            count += 1
    return count


def _split_stats(records: list[CuratedExample]) -> dict[str, Any]:
    return {
        "examples": len(records),
        "uniqueAnswers": len({item.answer for item in records}),
        "weekdays": dict(sorted(Counter(item.weekday for item in records).items())),
        "styles": dict(sorted(Counter(item.style for item in records).items())),
    }


def curate_dataset(
    *,
    source_dir: Path,
    min_year: int,
    max_year: int,
    out_dir: Path,
    dedup_db: Path | None,
    max_examples: int = 80_000,
    seed: int = 42,
    valid_ratio: float = 0.05,
    test_ratio: float = 0.05,
) -> dict[str, Any]:
    """Scan puzzle JSONs, optionally build archive index, filter, balance, and split."""
    if min_year > max_year:
        raise ValueError("min_year must be <= max_year")
    if max_examples <= 0:
        raise ValueError("max_examples must be positive")

    files = iter_puzzle_files(source_dir)
    all_archive_pairs: list[tuple[str, str]] = []
    dedup_seen: set[tuple[str, str]] = set()
    unique_candidates: list[CuratedExample] = []
    rejected_counts: Counter[str] = Counter()
    parse_errors = 0
    in_year_files = 0

    for path in files:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            parse_errors += 1
            continue
        year_hint = _parse_year(payload, path) if isinstance(payload, dict) else None
        archive_pairs, candidates, rejected = extract_puzzle_entries(
            payload, year_hint=year_hint
        )
        all_archive_pairs.extend(archive_pairs)

        if year_hint is None or not (min_year <= year_hint <= max_year):
            rejected_counts["outside_year_range"] += len(candidates)
            continue

        in_year_files += 1
        rejected_counts.update(rejected)
        for item in candidates:
            key = (item.answer, item.clue_norm)
            if key in dedup_seen:
                rejected_counts["duplicate_pair"] += 1
                continue
            dedup_seen.add(key)
            unique_candidates.append(item)

    dedup_stats: dict[str, Any] | None = None
    if dedup_db is not None:
        idx = ArchiveDedupIndex.build_index(all_archive_pairs, dedup_db)
        try:
            dedup_stats = idx.last_build_stats
        finally:
            idx.close()

    train_pool, valid_pool, test_pool = split_by_answer(
        unique_candidates,
        seed=seed,
        valid_ratio=valid_ratio,
        test_ratio=test_ratio,
    )

    rng = random.Random(seed)
    valid_budget = max(1, round(max_examples * valid_ratio)) if valid_pool else 0
    test_budget = max(1, round(max_examples * test_ratio)) if test_pool else 0
    train_budget = max(1, max_examples - valid_budget - test_budget) if train_pool else 0

    train_records = _weighted_sample(train_pool, train_budget, rng, allow_upsample=True)
    valid_records = _weighted_sample(valid_pool, valid_budget, rng, allow_upsample=False)
    test_records = _weighted_sample(test_pool, test_budget, rng, allow_upsample=False)

    out_dir.mkdir(parents=True, exist_ok=True)
    _write_jsonl(out_dir / "train.jsonl", train_records)
    _write_jsonl(out_dir / "valid.jsonl", valid_records)
    _write_jsonl(out_dir / "test.jsonl", test_records)

    receipt: dict[str, Any] = {
        "version": "nyt-clue-curation-v1",
        "sourceDirName": source_dir.name,
        "yearRange": {"min": min_year, "max": max_year},
        "seed": seed,
        "maxExamples": max_examples,
        "totalFilesScanned": len(files),
        "inYearFiles": in_year_files,
        "parseErrors": parse_errors,
        "totalPairsArchived": len(all_archive_pairs),
        "uniqueAcceptedInWindow": len(unique_candidates),
        "filteredCounts": dict(sorted(rejected_counts.items())),
        "dedupIndex": dedup_stats,
        "splits": {
            "train": _split_stats(train_records),
            "valid": _split_stats(valid_records),
            "test": _split_stats(test_records),
        },
    }
    (out_dir / "curation_receipt.json").write_text(
        json.dumps(receipt, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return receipt


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, default=DEFAULT_SOURCE_DIR)
    parser.add_argument("--min-year", type=int, default=2000)
    parser.add_argument("--max-year", type=int, default=2018)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--dedup-db", type=Path, default=DEFAULT_DEDUP_DB)
    parser.add_argument("--skip-dedup-build", action="store_true")
    parser.add_argument("--max-examples", type=int, default=80_000)
    parser.add_argument("--valid-ratio", type=float, default=0.05)
    parser.add_argument("--test-ratio", type=float, default=0.05)
    parser.add_argument("--seed", type=int, default=42)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    dedup_target = None if args.skip_dedup_build else args.dedup_db
    receipt = curate_dataset(
        source_dir=args.source_dir,
        min_year=args.min_year,
        max_year=args.max_year,
        out_dir=args.out_dir,
        dedup_db=dedup_target,
        max_examples=args.max_examples,
        seed=args.seed,
        valid_ratio=args.valid_ratio,
        test_ratio=args.test_ratio,
    )
    print(json.dumps(receipt, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
