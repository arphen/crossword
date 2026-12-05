"""Evaluate a local OpenAI-compatible or Ollama clue model on curated test.jsonl.

Reports strictly counts-only metrics (never printing or writing real NYT clue
text or model-generated clue surfaces):
- style adherence rate (overall and per requested style)
- answer-leak rate (verbatim + derivational stem leak)
- length distribution (characters and word counts)
- archive originality rate (via ``crossword.clue_archive_dedup``)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from statistics import mean, median
from typing import Any
from urllib.parse import urlparse

import requests

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC_DIR = _REPO_ROOT / "src"
_TOOLS_DIR = Path(__file__).resolve().parent
for _path in (_SRC_DIR, _TOOLS_DIR):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from crossword.clue_archive_dedup import (  # noqa: E402
    DEFAULT_JACCARD_THRESHOLD,
    default_archive_dedup,
)
from curate_nyt_clues import (  # noqa: E402
    clean_clue_text,
    classify_clue_style,
    has_answer_leak,
)

DEFAULT_OPENAI_URL = "http://127.0.0.1:8080/v1"
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_TEST_FILE = Path("instance/finetune/dataset/test.jsonl")
DEFAULT_OUT_RECEIPT = Path("instance/finetune/eval_receipt.json")

_THINK_BLOCK_RE = re.compile(r"<think>.*?(?:</think>|$)", re.IGNORECASE | re.DOTALL)
_FIELD_LINE_RE = re.compile(r"^(Answer|Length|Weekday|Style):\s*(.+)$", re.IGNORECASE)


def validate_loopback_url(url: str) -> str:
    """Require loopback HTTP(S) endpoints so private clues stay local."""
    cleaned = (url or "").strip().rstrip("/")
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or (parsed.hostname or "") not in {
        "127.0.0.1",
        "localhost",
        "::1",
    }:
        raise ValueError("Evaluation endpoint must be on loopback (127.0.0.1, localhost, ::1)")
    return cleaned


def strip_thinking_and_wrappers(text: str) -> str:
    """Remove ``<think>...</think>`` blocks and leading numbering/whitespace."""
    if not isinstance(text, str):
        return ""
    stripped = _THINK_BLOCK_RE.sub("", text).strip()
    return clean_clue_text(stripped)


def parse_test_record(record: dict[str, Any]) -> dict[str, Any]:
    """Extract prompt messages and target metadata from a ``test.jsonl`` record."""
    messages = record.get("messages")
    if not isinstance(messages, list):
        raise ValueError("Test record missing messages list")

    system_msg = ""
    user_msg = ""
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        role = msg.get("role")
        content = msg.get("content")
        if role == "system" and isinstance(content, str):
            system_msg = content
        elif role == "user" and isinstance(content, str):
            user_msg = content

    meta: dict[str, str] = {}
    for line in user_msg.splitlines():
        match = _FIELD_LINE_RE.match(line.strip())
        if match:
            meta[match.group(1).casefold()] = match.group(2).strip()

    answer = meta.get("answer", "")
    style = meta.get("style", "definition")
    weekday = meta.get("weekday", "Wednesday")
    if not answer:
        raise ValueError("Test record user prompt missing Answer field")

    prompt_messages: list[dict[str, str]] = []
    if system_msg:
        prompt_messages.append({"role": "system", "content": system_msg})
    prompt_messages.append({"role": "user", "content": user_msg})
    return {
        "answer": answer,
        "style": style,
        "weekday": weekday,
        "messages": prompt_messages,
    }


def load_test_cases(path: Path, *, limit: int = 200) -> list[dict[str, Any]]:
    """Load up to ``limit`` parsed test cases (``limit <= 0`` reads all)."""
    if not path.is_file():
        raise FileNotFoundError(f"Test dataset not found: {path}")
    cases: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for raw in handle:
            stripped = raw.strip()
            if not stripped:
                continue
            cases.append(parse_test_record(json.loads(stripped)))
            if limit > 0 and len(cases) >= limit:
                break
    return cases


def make_openai_chat_fn(
    *,
    base_url: str,
    model: str,
    temperature: float,
    max_tokens: int,
    timeout: float,
) -> Callable[[list[dict[str, str]]], str]:
    endpoint = f"{validate_loopback_url(base_url)}/chat/completions"

    def _call(messages: list[dict[str, str]]) -> str:
        resp = requests.post(
            endpoint,
            timeout=(2.0, timeout),
            json={
                "model": model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "stream": False,
                "chat_template_kwargs": {"enable_thinking": False},
            },
        )
        resp.raise_for_status()
        data = resp.json()
        content = data["choices"][0]["message"].get("content")
        return content if isinstance(content, str) else ""

    return _call


def make_ollama_chat_fn(
    *,
    base_url: str,
    model: str,
    temperature: float,
    max_tokens: int,
    timeout: float,
) -> Callable[[list[dict[str, str]]], str]:
    endpoint = f"{validate_loopback_url(base_url)}/api/chat"

    def _call(messages: list[dict[str, str]]) -> str:
        resp = requests.post(
            endpoint,
            timeout=(2.0, timeout),
            json={
                "model": model,
                "messages": messages,
                "stream": False,
                "think": False,
                "options": {
                    "temperature": temperature,
                    "num_predict": max_tokens,
                },
            },
        )
        resp.raise_for_status()
        data = resp.json()
        return str(data["message"]["content"])

    return _call


def _word_bucket(word_count: int) -> str:
    if word_count <= 0:
        return "0"
    if word_count <= 2:
        return "1-2"
    if word_count <= 5:
        return "3-5"
    return "6+"


def evaluate_cases(
    cases: list[dict[str, Any]],
    *,
    chat_fn: Callable[[list[dict[str, str]]], str],
    dedup_db: Path | None = None,
    jaccard_threshold: float = DEFAULT_JACCARD_THRESHOLD,
    model_label: str = "",
    backend: str = "openai",
) -> dict[str, Any]:
    """Run evaluation over ``cases`` and return a counts-only receipt."""
    dedup = default_archive_dedup(dedup_db)
    try:
        total = len(cases)
        errors = 0
        empty = 0
        non_empty = 0
        style_matches = 0
        answer_leaks = 0
        exact_archive = 0
        near_archive = 0
        original_count = 0

        char_lengths: list[int] = []
        word_counts: list[int] = []
        word_buckets: Counter[str] = Counter()
        style_totals: Counter[str] = Counter()
        style_hits: Counter[str] = Counter()
        predicted_styles: Counter[str] = Counter()

        for case in cases:
            requested_style = case["style"]
            answer = case["answer"]
            style_totals[requested_style] += 1
            try:
                raw_out = chat_fn(case["messages"])
            except Exception:
                errors += 1
                word_buckets["0"] += 1
                continue

            clue = strip_thinking_and_wrappers(raw_out)
            if not clue:
                empty += 1
                word_buckets["0"] += 1
                continue

            non_empty += 1
            char_lengths.append(len(clue))
            wc = len(clue.split())
            word_counts.append(wc)
            word_buckets[_word_bucket(wc)] += 1

            pred_style = classify_clue_style(clue)
            predicted_styles[pred_style] += 1
            if pred_style == requested_style:
                style_matches += 1
                style_hits[requested_style] += 1

            if has_answer_leak(answer, clue):
                answer_leaks += 1

            verdict = dedup.is_memorized(answer, clue, jaccard_threshold=jaccard_threshold)
            if verdict.memorized:
                if verdict.match_kind == "exact":
                    exact_archive += 1
                else:
                    near_archive += 1
            else:
                original_count += 1

        style_breakdown = {
            style: {
                "total": style_totals[style],
                "matched": style_hits[style],
                "adherenceRate": round(style_hits[style] / style_totals[style], 4)
                if style_totals[style]
                else 0.0,
            }
            for style in sorted(style_totals)
        }

        return {
            "version": "mlx-lora-eval-v1",
            "backend": backend,
            "model": model_label,
            "evaluatedCount": total,
            "nonEmptyCount": non_empty,
            "emptyCount": empty,
            "errorCount": errors,
            "styleAdherenceCount": style_matches,
            "styleAdherenceRate": round(style_matches / non_empty, 4) if non_empty else 0.0,
            "styleBreakdown": style_breakdown,
            "predictedStyleCounts": dict(sorted(predicted_styles.items())),
            "answerLeakCount": answer_leaks,
            "answerLeakRate": round(answer_leaks / non_empty, 4) if non_empty else 0.0,
            "lengthDistribution": {
                "charMin": min(char_lengths) if char_lengths else 0,
                "charP50": round(float(median(char_lengths)), 2) if char_lengths else 0.0,
                "charMean": round(float(mean(char_lengths)), 2) if char_lengths else 0.0,
                "charMax": max(char_lengths) if char_lengths else 0,
                "wordMin": min(word_counts) if word_counts else 0,
                "wordP50": round(float(median(word_counts)), 2) if word_counts else 0.0,
                "wordMean": round(float(mean(word_counts)), 2) if word_counts else 0.0,
                "wordMax": max(word_counts) if word_counts else 0,
                "wordBuckets": dict(sorted(word_buckets.items())),
            },
            "archiveOriginality": {
                "dedupIndexAvailable": bool(dedup.available),
                "jaccardThreshold": jaccard_threshold,
                "checkedCount": non_empty,
                "originalCount": original_count,
                "originalityRate": round(original_count / non_empty, 4) if non_empty else 0.0,
                "exactArchiveMatches": exact_archive,
                "nearArchiveMatches": near_archive,
            },
        }
    finally:
        dedup.close()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, help="Model name (e.g. local-ft or qwen3:8b)")
    parser.add_argument("--backend", choices=("openai", "ollama"), default="openai")
    parser.add_argument("--base-url", default=None)
    parser.add_argument("--test-file", type=Path, default=DEFAULT_TEST_FILE)
    parser.add_argument("--dedup-db", type=Path, default=None)
    parser.add_argument("--out-receipt", type=Path, default=DEFAULT_OUT_RECEIPT)
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--temperature", type=float, default=0.2)
    parser.add_argument("--max-tokens", type=int, default=64)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--jaccard-threshold", type=float, default=DEFAULT_JACCARD_THRESHOLD)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    model_name = args.model.removeprefix("local:")
    base_url = args.base_url or (
        DEFAULT_OPENAI_URL if args.backend == "openai" else DEFAULT_OLLAMA_URL
    )
    if args.backend == "openai":
        chat_fn = make_openai_chat_fn(
            base_url=base_url,
            model=model_name,
            temperature=args.temperature,
            max_tokens=args.max_tokens,
            timeout=args.timeout,
        )
    else:
        chat_fn = make_ollama_chat_fn(
            base_url=base_url,
            model=model_name,
            temperature=args.temperature,
            max_tokens=args.max_tokens,
            timeout=args.timeout,
        )

    cases = load_test_cases(args.test_file, limit=args.limit)
    receipt = evaluate_cases(
        cases,
        chat_fn=chat_fn,
        dedup_db=args.dedup_db,
        jaccard_threshold=args.jaccard_threshold,
        model_label=model_name,
        backend=args.backend,
    )
    args.out_receipt.parent.mkdir(parents=True, exist_ok=True)
    args.out_receipt.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(receipt, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
