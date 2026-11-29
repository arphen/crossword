"""CLI to curate an xfill WORD;SCORE wordlist for fresher fill (G6).

Reads an input ``xfill`` dictionary without mutating it, applies deterministic
curation rules plus optional personal boosts/blocklist JSON, writes the
curated dictionary (default ``instance/wordlists/curated.dict``), and prints a
counts-only JSON receipt.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.crossword.wordlist_curation import DEFAULT_BLOCKLIST, curate_wordlist_file  # noqa: E402

DEFAULT_OUTPUT_REL = Path("instance/wordlists/curated.dict")


def detect_input_wordlist(repo_root: Path = REPO_ROOT) -> Path:
    """Auto-detect the source xfill wordlist when ``--input`` is omitted."""
    candidates: list[Path] = []
    env_root = os.environ.get("CROSSWORD_XFILL_ROOT", "").strip()
    if env_root:
        candidates.append(Path(env_root).expanduser() / "data" / "xwordlist.dict")
    candidates.append(repo_root / "vendor" / "xfill" / "data" / "xwordlist.dict")
    candidates.append(repo_root.parent / "crossword-generator" / "vendor" / "xfill" / "data" / "xwordlist.dict")

    for candidate in candidates:
        if candidate.is_file():
            return candidate
    searched = ", ".join(str(path) for path in candidates)
    raise FileNotFoundError(f"Could not auto-detect xwordlist.dict (checked: {searched})")


def _load_boosts_config(path: Path) -> tuple[dict[str, int], frozenset[str]]:
    raw: Any = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, Mapping):
        raise ValueError("--boosts-json must contain a JSON object")

    if "personal_boosts" in raw or "blocklist" in raw:
        boosts_raw = raw.get("personal_boosts", {})
        block_raw = raw.get("blocklist", ())
        if not isinstance(boosts_raw, Mapping):
            raise ValueError("'personal_boosts' must be a JSON object")
        if not isinstance(block_raw, list):
            raise ValueError("'blocklist' must be a JSON array")
        boosts = {str(k): int(v) for k, v in boosts_raw.items()}
        blocklist = DEFAULT_BLOCKLIST | frozenset(str(item).strip().upper() for item in block_raw if str(item).strip())
        return boosts, blocklist

    boosts = {str(k): int(v) for k, v in raw.items()}
    return boosts, DEFAULT_BLOCKLIST


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Curate an xfill WORD;SCORE dictionary.")
    parser.add_argument(
        "--input",
        type=Path,
        default=None,
        help="Path to source xwordlist.dict (auto-detected if omitted).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=REPO_ROOT / DEFAULT_OUTPUT_REL,
        help=f"Output curated dictionary path (default: {DEFAULT_OUTPUT_REL}).",
    )
    parser.add_argument(
        "--boosts-json",
        type=Path,
        default=None,
        help="Optional JSON file mapping WORD->delta or {personal_boosts, blocklist}.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        input_path = args.input if args.input is not None else detect_input_wordlist()
        personal_boosts: dict[str, int] | None = None
        blocklist = DEFAULT_BLOCKLIST
        if args.boosts_json is not None:
            personal_boosts, blocklist = _load_boosts_config(args.boosts_json)
        receipt = curate_wordlist_file(
            input_path,
            args.output,
            personal_boosts=personal_boosts,
            blocklist=blocklist,
        )
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    print(json.dumps(receipt.to_dict(), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
