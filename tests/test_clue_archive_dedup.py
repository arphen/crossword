"""Tests for SQLite-backed archive clue deduplication (synthetic fixtures only)."""

from __future__ import annotations

import pytest

from crossword.clue_archive_dedup import (
    ARCHIVE_DEDUP_ENV,
    ArchiveDedupIndex,
    DedupVerdict,
    NoopArchiveDedup,
    build_index,
    clue_tokens,
    default_archive_dedup,
    normalize_answer,
    normalize_clue,
    token_jaccard,
)


def test_normalization_and_tokens():
    assert normalize_answer("star-light") == "STARLIGHT"
    assert normalize_clue("  A Baker's Dozen!  ") == "a bakers dozen"
    assert normalize_clue("___ the season") == "_blank_ the season"
    assert clue_tokens("Moonlit night, e.g.") == frozenset({"moonlit", "night", "e", "g"})
    assert token_jaccard(frozenset({"a", "b", "c"}), frozenset({"a", "b", "d"})) == pytest.approx(0.5)
    assert token_jaccard(frozenset(), frozenset({"a"})) == 0.0


def test_default_archive_dedup_returns_noop_when_missing(tmp_path, monkeypatch):
    missing = tmp_path / "does_not_exist.sqlite"
    monkeypatch.setenv(ARCHIVE_DEDUP_ENV, str(missing))

    stub = default_archive_dedup()
    assert isinstance(stub, NoopArchiveDedup)
    assert stub.available is False
    assert stub.count() == 0

    verdict = stub.is_memorized("ORBIT", "Path around a star")
    assert isinstance(verdict, DedupVerdict)
    assert verdict.memorized is False
    assert verdict.match_kind == "none"
    assert verdict.reason == "no-index"


def test_missing_index_object_fails_open_cleanly(tmp_path):
    idx = ArchiveDedupIndex(tmp_path / "missing.sqlite")
    assert idx.available is False
    assert idx.count() == 0
    verdict = idx.is_memorized("DELTA", "River mouth deposit")
    assert verdict.memorized is False
    assert verdict.reason == "no-index"


def test_build_index_exact_and_near_duplicate_detection(tmp_path):
    db_path = tmp_path / "archive_index.sqlite"
    pairs = [
        ("ORBIT", "Curved path around a planet"),
        ("ORBIT", "Curved path around a planet!"),  # duplicate after normalization
        ("DELTA", "Triangular river mouth deposit"),
        ("PRISM", "Glass wedge splitting white light"),
        ("", "Ignored empty answer"),
        ("VALID", "   "),
    ]
    idx = build_index(pairs, db_path)
    try:
        assert idx.available is True
        assert idx.count() == 3
        assert idx.last_build_stats == {
            "inputPairs": 6,
            "skippedEmpty": 2,
            "uniqueIndexedPairs": 3,
        }

        exact = idx.is_memorized("orbit", "Curved path around a planet.")
        assert exact.memorized is True
        assert exact.match_kind == "exact"
        assert exact.similarity == 1.0

        # 5 overlapping tokens out of 6 total -> 5/6 = 0.8333 >= 0.80
        near = idx.is_memorized("ORBIT", "Curved path around a large planet")
        assert near.memorized is True
        assert near.match_kind == "near"
        assert near.similarity >= 0.80

        # Different wording for same answer should pass
        fresh = idx.is_memorized("ORBIT", "Satellite's elliptical loop")
        assert fresh.memorized is False
        assert fresh.match_kind == "none"
        assert fresh.similarity < 0.80

        # Same clue for a DIFFERENT answer is not memorized for that answer
        other_ans = idx.is_memorized("TRACK", "Curved path around a planet")
        assert other_ans.memorized is False
    finally:
        idx.close()


def test_default_archive_dedup_loads_existing_env_db(tmp_path, monkeypatch):
    db_path = tmp_path / "archive.sqlite"
    idx = ArchiveDedupIndex.build_index([("LANTERN", "Portable shielded lamp")], db_path)
    idx.close()

    monkeypatch.setenv(ARCHIVE_DEDUP_ENV, str(db_path))
    loaded = default_archive_dedup()
    try:
        assert isinstance(loaded, ArchiveDedupIndex)
        assert loaded.available is True
        verdict = loaded.is_memorized("LANTERN", "Portable shielded lamp")
        assert verdict.memorized is True
        assert verdict.match_kind == "exact"
    finally:
        loaded.close()


def test_invalid_jaccard_threshold_raises(tmp_path):
    idx = ArchiveDedupIndex(tmp_path / "missing.sqlite")
    with pytest.raises(ValueError):
        idx.is_memorized("APPLE", "Orchard fruit", jaccard_threshold=0.0)
    with pytest.raises(ValueError):
        idx.is_memorized("APPLE", "Orchard fruit", jaccard_threshold=1.5)
