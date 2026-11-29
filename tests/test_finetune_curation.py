"""Unit tests for NYT clue curation, QLoRA dry-run, and evaluation (synthetic data only)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

_TOOLS_DIR = Path(__file__).resolve().parents[1] / "tools" / "finetune"
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

import curate_nyt_clues as curate  # noqa: E402
import eval_mlx_lora as eval_ft  # noqa: E402
import train_mlx_lora as train_ft  # noqa: E402
from crossword.clue_archive_dedup import ArchiveDedupIndex  # noqa: E402


def _synthetic_puzzle(
    *,
    date: str,
    dow: str,
    across_pairs: list[tuple[str, str]],
    down_pairs: list[tuple[str, str]] | None = None,
    notepad: str | None = None,
    circles: list[int] | None = None,
) -> dict:
    down = down_pairs or []
    return {
        "date": date,
        "dow": dow,
        "notepad": notepad,
        "circles": circles,
        "answers": {
            "across": [ans for ans, _ in across_pairs],
            "down": [ans for ans, _ in down],
        },
        "clues": {
            "across": [clue for _, clue in across_pairs],
            "down": [clue for _, clue in down],
        },
    }


def test_clean_and_filter_rules():
    assert curate.clean_clue_text("14. &quot;Hello&quot;   world") == '"Hello" world'

    assert curate.filter_reason("ORBIT", "See 14-Across") == "cross_reference"
    assert curate.filter_reason("ORBIT", "With 20-Down, a space loop") == "cross_reference"
    assert curate.filter_reason("ORBIT", "Partner of 12-Across") == "cross_reference"
    assert curate.filter_reason("ORBIT", "*Theme entry") == "starred_or_theme"
    assert (
        curate.filter_reason(
            "ORBIT",
            "Word in the circled squares",
            puzzle={"circles": [1, 0, 0]},
        )
        == "starred_or_theme"
    )
    assert (
        curate.filter_reason(
            "ORBIT",
            "See the note for a hint",
            puzzle={"notepad": "Read letters clockwise"},
        )
        == "starred_or_theme"
    )
    assert curate.filter_reason("AB", "Too short answer") == "malformed"
    assert curate.filter_reason("ORBIT", "---") == "malformed"
    assert curate.filter_reason("ORBIT", "[no clue]") == "malformed"

    # Answer and derivational stem leaks
    assert curate.filter_reason("ORBIT", "Planetary orbit path") == "answer_leak"
    assert curate.filter_reason("SHADINESS", "A shady place under trees") == "answer_leak"
    assert curate.filter_reason("QUICK", "Done quickly in haste") == "answer_leak"

    # Clean clue passes
    assert curate.filter_reason("ORBIT", "Satellite's curved loop") is None
    assert curate.filter_reason("EARLY", "Before the sun rises") is None


def test_classify_all_eight_clue_styles():
    assert curate.classify_clue_style("Ring bearer's path?") == "wordplay_question"
    assert curate.classify_clue_style("___ voyage!") == "fill_blank"
    assert curate.classify_clue_style('"Count me in!"') == "spoken_quote"
    assert curate.classify_clue_style("[Deep sigh]") == "nonverbal"
    assert curate.classify_clue_style("Highway patrol org.") == "definition"
    assert curate.classify_clue_style("Govt. space agency, for short") == "abbreviation"
    assert curate.classify_clue_style("Summer in Madrid") == "language_cue"
    assert curate.classify_clue_style("Cave dweller") == "oblique_or_terse"
    assert curate.classify_clue_style("Instrument with ivory keys") == "definition"


def test_answer_grouped_splitting_and_balancing(tmp_path):
    source_dir = tmp_path / "archive"
    # Pre-2000 puzzle: should be indexed into archive_index.sqlite, NOT dataset
    p_1995 = _synthetic_puzzle(
        date="5/1/1995",
        dow="Monday",
        across_pairs=[
            ("LANTERN", "1. Portable camp light"),
            ("PRISM", "2. Glass light splitter"),
        ],
    )
    (source_dir / "1995" / "05").mkdir(parents=True)
    (source_dir / "1995" / "05" / "01.json").write_text(json.dumps(p_1995), encoding="utf-8")

    # Build synthetic 2005-2016 puzzles across multiple answers & weekdays/styles
    monday_pairs = [
        (f"MONWORD{chr(65 + i)}", f"{i + 1}. Plain ordinary definition clue number {i + 1}")
        for i in range(12)
    ]
    # Duplicate clue for MONWORDA to verify deduplication
    monday_pairs.append(("MONWORDA", "99. Plain ordinary definition clue number 1"))
    # Include cross-ref & leak that should be filtered
    monday_pairs.append(("LEAKER", "100. Leaker clue text here"))
    monday_pairs.append(("CROSSREF", "101. See 12-Across"))

    fri_pairs = [
        ("FRIWORD", "1. Sharp circular track?"),
        ("FRIWORD", "2. ___ around the moon"),
        ("FRIWORDB", "3. \"Wait right there!\""),
        ("FRIWORDC", "4. [Loud yawn]"),
        ("FRIWORDE", "5. Star in Madrid"),
        ("FRIWORDF", "6. Brief dept. notice, for short"),
        ("FRIWORDG", "7. Tiny insect"),
        ("FRIWORDH", "8. Crisp autumn morning?"),
    ]

    p_2008 = _synthetic_puzzle(date="3/3/2008", dow="Monday", across_pairs=monday_pairs)
    p_2012 = _synthetic_puzzle(date="6/8/2012", dow="Friday", across_pairs=fri_pairs)
    (source_dir / "2008" / "03").mkdir(parents=True)
    (source_dir / "2008" / "03" / "03.json").write_text(json.dumps(p_2008), encoding="utf-8")
    (source_dir / "2012" / "06").mkdir(parents=True)
    (source_dir / "2012" / "06" / "08.json").write_text(json.dumps(p_2012), encoding="utf-8")

    out_dir = tmp_path / "dataset"
    dedup_db = tmp_path / "archive_index.sqlite"

    receipt = curate.curate_dataset(
        source_dir=source_dir,
        min_year=2000,
        max_year=2018,
        out_dir=out_dir,
        dedup_db=dedup_db,
        max_examples=40,
        seed=42,
        valid_ratio=0.15,
        test_ratio=0.15,
    )

    assert receipt["totalFilesScanned"] == 3
    assert receipt["inYearFiles"] == 2
    assert receipt["filteredCounts"]["duplicate_pair"] == 1
    assert receipt["filteredCounts"]["answer_leak"] == 1
    assert receipt["filteredCounts"]["cross_reference"] == 1
    assert receipt["filteredCounts"]["outside_year_range"] == 2

    # Pre-1995 clue is NOT in dataset splits, but IS in archive_index.sqlite
    dedup = ArchiveDedupIndex(dedup_db)
    try:
        assert dedup.count() >= 20
        assert dedup.is_memorized("LANTERN", "Portable camp light").memorized is True
    finally:
        dedup.close()

    # Verify JSONL schema and zero answer leakage across splits
    split_answers: dict[str, set[str]] = {}
    for split in ("train", "valid", "test"):
        lines = (out_dir / f"{split}.jsonl").read_text(encoding="utf-8").splitlines()
        assert len(lines) >= 1
        answers = set()
        for line in lines:
            obj = json.loads(line)
            assert [m["role"] for m in obj["messages"]] == ["system", "user", "assistant"]
            parsed = eval_ft.parse_test_record(obj)
            answers.add(parsed["answer"])
            assert parsed["answer"] != "LANTERN"
        split_answers[split] = answers

    assert split_answers["train"].isdisjoint(split_answers["valid"])
    assert split_answers["train"].isdisjoint(split_answers["test"])
    assert split_answers["valid"].isdisjoint(split_answers["test"])

    # Receipt must be strictly counts-only (no clue text)
    receipt_text = (out_dir / "curation_receipt.json").read_text(encoding="utf-8")
    assert "Portable camp light" not in receipt_text
    assert "Sharp circular track?" not in receipt_text
    assert "Plain ordinary definition" not in receipt_text


def test_balancing_prioritizes_wordplay_and_midweek_to_saturday():
    rng = curate.random.Random(42)
    records = [
        curate.CuratedExample(
            answer=f"MON{i:03d}",
            clue=f"Plain definition clue {i}",
            length=6,
            weekday="Monday",
            style="definition",
            year=2010,
            clue_norm=f"plain definition clue {i}",
        )
        for i in range(40)
    ] + [
        curate.CuratedExample(
            answer=f"FRI{i:03d}",
            clue=f"Clever wordplay clue {i}?",
            length=6,
            weekday="Friday",
            style="wordplay_question",
            year=2010,
            clue_norm=f"clever wordplay clue {i}",
        )
        for i in range(10)
    ]
    balanced = curate._weighted_sample(records, 25, rng, allow_upsample=True)
    assert len(balanced) == 25
    friday_wordplay_count = sum(1 for r in balanced if r.style == "wordplay_question")
    # 10 Friday wordplay items (upsampled 2x -> 20 in pool) should dominate 25 samples over Monday definitions
    assert friday_wordplay_count >= 12


def test_train_dry_run_config_generation(tmp_path):
    data_dir = tmp_path / "dataset"
    data_dir.mkdir()
    sample_row = json.dumps(
        {
            "messages": [
                {"role": "system", "content": curate.SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": "Answer: PRISM\nLength: 5\nWeekday: Wednesday\nStyle: definition",
                },
                {"role": "assistant", "content": "Optical glass wedge"},
            ]
        }
    )
    for name in ("train.jsonl", "valid.jsonl", "test.jsonl"):
        (data_dir / name).write_text(sample_row + "\n", encoding="utf-8")

    cfg = train_ft.LoraTrainConfig(
        model="mlx-community/Qwen3-8B-4bit",
        data_dir=data_dir,
        adapter_path=tmp_path / "adapters" / "test-run",
    )
    receipt = train_ft.run_training(cfg, dry_run=True)

    assert receipt["dryRun"] is True
    assert receipt["status"] == "dry-run-ready"
    assert receipt["datasetCounts"] == {"train": 1, "valid": 1, "test": 1}

    yaml_text = (tmp_path / "adapters" / "test-run" / "lora_config.yaml").read_text(encoding="utf-8")
    assert "max_seq_length: 256" in yaml_text
    assert "batch_size: 2" in yaml_text
    assert "grad_checkpoint: true" in yaml_text
    assert "num_layers: 16" in yaml_text
    assert "rank: 16" in yaml_text
    assert "iters: 1500" in yaml_text
    assert "mask_prompt: true" in yaml_text

    with pytest.raises(ValueError):
        train_ft.sanitize_run_name("../bad-path")


def test_eval_mlx_lora_metrics_and_loopback_guard(tmp_path):
    with pytest.raises(ValueError):
        eval_ft.validate_loopback_url("https://example.com/v1")
    assert eval_ft.validate_loopback_url("http://127.0.0.1:8080/v1/") == "http://127.0.0.1:8080/v1"

    dedup_db = tmp_path / "archive.sqlite"
    idx = ArchiveDedupIndex.build_index(
        [
            ("ORBIT", "Path around a celestial body"),
            ("PRISM", "Glass wedge splitting light"),
        ],
        dedup_db,
    )
    idx.close()

    test_file = tmp_path / "test.jsonl"
    cases_raw = [
        ("ORBIT", 5, "Friday", "wordplay_question", "Ignored ref"),
        ("PRISM", 5, "Wednesday", "definition", "Ignored ref"),
        ("LANTERN", 7, "Thursday", "fill_blank", "Ignored ref"),
        ("CANDLE", 6, "Monday", "definition", "Ignored ref"),
    ]
    with test_file.open("w", encoding="utf-8") as handle:
        for ans, length, dow, style, clue in cases_raw:
            row = {
                "messages": [
                    {"role": "system", "content": curate.SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": f"Answer: {ans}\nLength: {length}\nWeekday: {dow}\nStyle: {style}",
                    },
                    {"role": "assistant", "content": clue},
                ]
            }
            handle.write(json.dumps(row) + "\n")

    fake_outputs = {
        "ORBIT": "<think>Need a pun</think>Circular traveler's path?",  # matches wordplay_question, original
        "PRISM": "Glass wedge splitting light",  # matches definition, EXACT archive match
        "LANTERN": "___ light in the dark",  # matches fill_blank, original
        "CANDLE": "Wax candle on a table",  # matches definition, LEAKS answer CANDLE
    }

    def _fake_chat(messages: list[dict[str, str]]) -> str:
        user_text = messages[-1]["content"]
        for ans, reply in fake_outputs.items():
            if f"Answer: {ans}" in user_text:
                return reply
        return ""

    loaded = eval_ft.load_test_cases(test_file, limit=10)
    receipt = eval_ft.evaluate_cases(
        loaded,
        chat_fn=_fake_chat,
        dedup_db=dedup_db,
        model_label="fake-local-model",
    )

    assert receipt["evaluatedCount"] == 4
    assert receipt["nonEmptyCount"] == 4
    assert receipt["styleAdherenceCount"] == 4
    assert receipt["styleAdherenceRate"] == 1.0
    assert receipt["answerLeakCount"] == 1
    assert receipt["answerLeakRate"] == 0.25
    assert receipt["archiveOriginality"]["dedupIndexAvailable"] is True
    assert receipt["archiveOriginality"]["exactArchiveMatches"] == 1
    assert receipt["archiveOriginality"]["originalCount"] == 3
    assert receipt["archiveOriginality"]["originalityRate"] == 0.75

    # Counts-only receipt: no clue text leaked
    receipt_json = json.dumps(receipt)
    assert "Wax candle" not in receipt_json
    assert "Glass wedge" not in receipt_json
