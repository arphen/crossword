"""Offline unit tests for G6 deterministic wordlist curation and CLI."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from src.crossword import construction_runtime
from src.crossword.wordlist_curation import (
    CurationReceipt,
    curate_wordlist_file,
    curate_wordlist_lines,
    is_archaic_roman_numeral,
    score_word,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_cli_module():
    spec = importlib.util.spec_from_file_location(
        "curate_wordlist_cli",
        REPO_ROOT / "scripts" / "curate-wordlist.py",
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_downweights_crosswordese_partials_romans_and_us_trivia():
    sample_lines = [
        "AARE;65",
        "OAST;60",
        "ESNE;55",
        "ETUI;60",
        "APSE;50",
        "ENOL;55",
        "OLEO;60",
        "ORLE;50",
        "ANOA;55",
        "ERNE;60",
        "ALEE;50",
        "AGRA;45",
        "EPEE;60",
        "ATAD;60",
        "INRE;65",
        "OFTHE;70",
        "XVII;65",
        "MCM;60",
        "MIX;75",
        "LIV;70",
        "NHTSA;65",
        "TXDOT;60",
        "FERC;65",
        "SELECTMAN;60",
    ]
    out_lines, receipt = curate_wordlist_lines(sample_lines)
    raw_scores = {line.split(";")[0]: int(line.split(";")[1]) for line in sample_lines}
    scores = {line.split(";")[0]: int(line.split(";")[1]) for line in out_lines}

    for glue in (
        "AARE",
        "OAST",
        "ESNE",
        "ETUI",
        "APSE",
        "ENOL",
        "OLEO",
        "ORLE",
        "ANOA",
        "ERNE",
        "ALEE",
        "AGRA",
        "EPEE",
    ):
        assert scores[glue] < raw_scores[glue]
    assert scores["AARE"] == 40
    assert scores["ETUI"] == 35
    assert scores["ATAD"] == 35
    assert scores["XVII"] == 40
    assert scores["NHTSA"] == 45
    assert scores["TXDOT"] == 40
    assert scores["MIX"] == 75
    assert scores["LIV"] == 70
    assert is_archaic_roman_numeral("XVII")
    assert not is_archaic_roman_numeral("MIX")
    assert receipt.penalized_count == 22
    assert receipt.boosted_count == 0


def test_upweights_world_science_everyday_and_personal_boosts_with_clamping():
    sample_lines = [
        "CURIE;80",
        "LJUBLJANA;55",
        "KLIMT;45",
        "KANT;50",
        "ENTROPY;50",
        "PODCAST;60",
        "ESPRESSO;95",
        "AGRA;10",
        "FUCCBOIS;70",
        "CUSTOMWORD;50",
    ]
    out_lines, receipt = curate_wordlist_lines(
        sample_lines,
        personal_boosts={"customword": 30, "espresso": 20, "fuccbois": 50},
        blocklist=["FUCCBOIS", "METAPIEMAN"],
    )
    scores = {line.split(";")[0]: int(line.split(";")[1]) for line in out_lines}

    assert scores["CURIE"] == 92
    assert scores["LJUBLJANA"] == 65
    assert scores["KLIMT"] == 55
    assert scores["KANT"] == 60
    assert scores["ENTROPY"] == 62
    assert scores["PODCAST"] == 68
    assert scores["ESPRESSO"] == 100
    assert scores["AGRA"] == 1
    assert scores["CUSTOMWORD"] == 80
    assert "FUCCBOIS" not in scores

    assert receipt.entries_read == 10
    assert receipt.entries_written == 9
    assert receipt.blocked_count == 1
    assert receipt.boosted_count == 8
    assert receipt.penalized_count == 1


def test_score_word_clamps_bounds_and_normalizes():
    score_high, delta_high = score_word("curie", 96)
    assert score_high == 100
    assert delta_high == 12

    score_low, delta_low = score_word("aare", 5)
    assert score_low == 1
    assert delta_low == -25


def test_filters_non_xfill_entries_and_passes_construction_runtime_validation(tmp_path):
    src = tmp_path / "source.dict"
    dst = tmp_path / "curated.dict"
    raw_content = (
        "# header comment\n"
        "03BONNIEANDCLYDE;56\n"
        "TO;80\n"
        "WAYTOOLONGENTRYNAME;70\n"
        "CURIE;80\n"
        "curie;40\n"
        "DANUBE;75\n"
        "AARE;65\n"
    )
    src.write_text(raw_content, encoding="utf-8")
    before_bytes = src.read_bytes()

    receipt = curate_wordlist_file(src, dst)
    assert src.read_bytes() == before_bytes
    assert isinstance(receipt, CurationReceipt)
    assert receipt.entries_read == 7
    assert receipt.entries_written == 3

    written_text = dst.read_text(encoding="utf-8")
    for line in written_text.splitlines():
        assert construction_runtime._WORDLIST_LINE.fullmatch(line)

    validated = construction_runtime._validate_admitted_wordlist(
        {
            "path": str(dst.resolve()),
            "sha256": receipt.sha256,
            "packId": "g6-curated-test",
            "packSha256": hashlib.sha256(b"g6-curated-test").hexdigest(),
        }
    )
    assert validated["answers"] == {"CURIE", "DANUBE", "AARE"}


def test_refuses_in_place_mutation(tmp_path):
    src = tmp_path / "xwordlist.dict"
    src.write_text("CURIE;80\n", encoding="utf-8")
    with pytest.raises(ValueError, match="in place"):
        curate_wordlist_file(src, src)


def test_cli_curate_wordlist_prints_counts_only_receipt(tmp_path, capsys, monkeypatch):
    cli = _load_cli_module()
    xfill_root = tmp_path / "xfill"
    (xfill_root / "data").mkdir(parents=True)
    src = xfill_root / "data" / "xwordlist.dict"
    src.write_text("CURIE;80\nOAST;60\nLJUBLJANA;55\n", encoding="utf-8")
    out = tmp_path / "curated.dict"
    boosts = tmp_path / "boosts.json"
    boosts.write_text(
        json.dumps({"personal_boosts": {"LJUBLJANA": 15}, "blocklist": ["OAST"]}),
        encoding="utf-8",
    )

    monkeypatch.setenv("CROSSWORD_XFILL_ROOT", str(xfill_root))
    exit_code = cli.main(["--output", str(out), "--boosts-json", str(boosts)])
    assert exit_code == 0

    payload = json.loads(capsys.readouterr().out)
    assert set(payload) == {
        "entries_read",
        "entries_written",
        "penalized_count",
        "boosted_count",
        "blocked_count",
        "mean_score_before",
        "mean_score_after",
        "sha256",
    }
    assert payload["entries_read"] == 3
    assert payload["entries_written"] == 2
    assert payload["blocked_count"] == 1
    assert payload["boosted_count"] == 2
    assert out.is_file()
    lines = dict(line.split(";") for line in out.read_text(encoding="utf-8").splitlines())
    assert lines["LJUBLJANA"] == "80"
    assert "OAST" not in lines


def test_cli_detect_input_wordlist_prefers_vendor_then_sibling(tmp_path, monkeypatch):
    cli = _load_cli_module()
    monkeypatch.delenv("CROSSWORD_XFILL_ROOT", raising=False)
    repo = tmp_path / "crossword"
    sibling = tmp_path / "crossword-generator" / "vendor" / "xfill" / "data"
    sibling.mkdir(parents=True)
    sibling_dict = sibling / "xwordlist.dict"
    sibling_dict.write_text("CURIE;80\n", encoding="utf-8")

    assert cli.detect_input_wordlist(repo) == sibling_dict

    vendored = repo / "vendor" / "xfill" / "data"
    vendored.mkdir(parents=True)
    vendored_dict = vendored / "xwordlist.dict"
    vendored_dict.write_text("CURIE;80\n", encoding="utf-8")

    assert cli.detect_input_wordlist(repo) == vendored_dict

