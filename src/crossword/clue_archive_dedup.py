"""Local SQLite-backed archive deduplication guard for generated clues.

Checks generated ``(answer, clue)`` pairs against a local SQLite index built
from historical puzzles (exact normalized match plus token-Jaccard
near-duplicate detection).

The default index path lives under ``instance/finetune/archive_index.sqlite``
(gitignored) or ``CROSSWORD_ARCHIVE_DEDUP_DB``. When the SQLite file does not
exist, ``default_archive_dedup()`` returns a no-op stub so offline/CI runs
never fail or require the local archive.
"""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ARCHIVE_DEDUP_ENV = "CROSSWORD_ARCHIVE_DEDUP_DB"
DEFAULT_ARCHIVE_DEDUP_RELPATH = Path("instance") / "finetune" / "archive_index.sqlite"
DEFAULT_JACCARD_THRESHOLD = 0.80

_NON_ALPHA_RE = re.compile(r"[^A-Z]")
_BLANK_RUN_RE = re.compile(r"_{2,}|\.{3,}|…+")
_APOSTROPHE_RE = re.compile(r"['’]")
_TOKEN_RE = re.compile(r"[a-z0-9_]+")


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def resolve_dedup_db_path(
    db_path: str | Path | None = None,
    *,
    environ: dict[str, str] | None = None,
) -> Path:
    """Resolve the archive dedup SQLite path."""
    if db_path is not None:
        return Path(db_path)
    env = os.environ if environ is None else environ
    override = env.get(ARCHIVE_DEDUP_ENV, "").strip()
    if override:
        return Path(override)
    return _repo_root() / DEFAULT_ARCHIVE_DEDUP_RELPATH


def normalize_answer(answer: str) -> str:
    """Normalize an answer to uppercase A-Z letters."""
    if not isinstance(answer, str):
        return ""
    return _NON_ALPHA_RE.sub("", answer.upper())


def normalize_clue(clue: str) -> str:
    """Normalize a clue into canonical lowercase space-joined tokens."""
    if not isinstance(clue, str):
        return ""
    text = unicodedata.normalize("NFKC", clue).casefold()
    text = _BLANK_RUN_RE.sub(" _blank_ ", text)
    text = _APOSTROPHE_RE.sub("", text)
    return " ".join(_TOKEN_RE.findall(text))


def clue_tokens(clue: str) -> frozenset[str]:
    """Return normalized unique tokens for a clue."""
    norm = normalize_clue(clue)
    if not norm:
        return frozenset()
    return frozenset(norm.split())


def clue_digest(clue_norm: str) -> str:
    """Stable compact hash of a normalized clue string."""
    return hashlib.blake2b(clue_norm.encode("utf-8"), digest_size=16).hexdigest()


def token_jaccard(tokens_a: frozenset[str] | set[str], tokens_b: frozenset[str] | set[str]) -> float:
    """Compute Jaccard similarity over two token sets."""
    if not tokens_a or not tokens_b:
        return 0.0
    union_size = len(tokens_a | tokens_b)
    if union_size == 0:
        return 0.0
    return len(tokens_a & tokens_b) / union_size


@dataclass(frozen=True)
class DedupVerdict:
    """Result of checking an ``(answer, clue)`` pair against the archive index."""

    memorized: bool
    match_kind: str
    similarity: float
    answer_norm: str = ""
    reason: str = "clear"


class NoopArchiveDedup:
    """No-op dedup stub used when no local archive SQLite index is present."""

    available = False

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else None

    def is_memorized(
        self,
        answer: str,
        clue: str,
        *,
        jaccard_threshold: float = DEFAULT_JACCARD_THRESHOLD,
    ) -> DedupVerdict:
        del clue, jaccard_threshold
        return DedupVerdict(
            memorized=False,
            match_kind="none",
            similarity=0.0,
            answer_norm=normalize_answer(answer),
            reason="no-index",
        )

    def count(self) -> int:
        return 0

    def close(self) -> None:
        return None


class ArchiveDedupIndex:
    """SQLite-backed exact + token-Jaccard near-duplicate checker."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = resolve_dedup_db_path(db_path)
        self._conn: sqlite3.Connection | None = None
        self.last_build_stats: dict[str, Any] | None = None

    @property
    def available(self) -> bool:
        return self.db_path.is_file()

    def _connect(self) -> sqlite3.Connection | None:
        if not self.db_path.is_file():
            return None
        if self._conn is None:
            try:
                uri = f"{self.db_path.resolve().as_uri()}?mode=ro"
                self._conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
            except sqlite3.Error:
                self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __enter__(self) -> ArchiveDedupIndex:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def count(self) -> int:
        conn = self._connect()
        if conn is None:
            return 0
        row = conn.execute("SELECT COUNT(*) FROM archive_clues").fetchone()
        return int(row[0]) if row else 0

    def is_memorized(
        self,
        answer: str,
        clue: str,
        *,
        jaccard_threshold: float = DEFAULT_JACCARD_THRESHOLD,
    ) -> DedupVerdict:
        """Check whether ``(answer, clue)`` is an exact or near archive duplicate."""
        if not 0.0 < jaccard_threshold <= 1.0:
            raise ValueError("jaccard_threshold must be in (0.0, 1.0]")

        ans_norm = normalize_answer(answer)
        clue_norm = normalize_clue(clue)
        if not ans_norm or not clue_norm:
            return DedupVerdict(
                memorized=False,
                match_kind="none",
                similarity=0.0,
                answer_norm=ans_norm,
                reason="empty-input",
            )

        conn = self._connect()
        if conn is None:
            return DedupVerdict(
                memorized=False,
                match_kind="none",
                similarity=0.0,
                answer_norm=ans_norm,
                reason="no-index",
            )

        digest = clue_digest(clue_norm)
        exact = conn.execute(
            "SELECT 1 FROM archive_clues WHERE answer_norm = ? AND clue_hash = ? LIMIT 1",
            (ans_norm, digest),
        ).fetchone()
        if exact is not None:
            return DedupVerdict(
                memorized=True,
                match_kind="exact",
                similarity=1.0,
                answer_norm=ans_norm,
                reason="exact-normalized-match",
            )

        q_tokens = frozenset(clue_norm.split())
        q_len = len(q_tokens)
        max_sim = 0.0
        rows = conn.execute(
            "SELECT tokens FROM archive_clues WHERE answer_norm = ?",
            (ans_norm,),
        )
        for (tokens_text,) in rows:
            if not tokens_text:
                continue
            cand_tokens = frozenset(tokens_text.split())
            cand_len = len(cand_tokens)
            # Upper bound on Jaccard is min(|A|, |B|) / max(|A|, |B|).
            hi = max(q_len, cand_len)
            lo = min(q_len, cand_len)
            if hi == 0 or (lo / hi) <= max_sim:
                continue
            sim = token_jaccard(q_tokens, cand_tokens)
            if sim > max_sim:
                max_sim = sim
                if max_sim >= jaccard_threshold:
                    return DedupVerdict(
                        memorized=True,
                        match_kind="near",
                        similarity=round(max_sim, 4),
                        answer_norm=ans_norm,
                        reason="token-jaccard-match",
                    )

        return DedupVerdict(
            memorized=False,
            match_kind="none",
            similarity=round(max_sim, 4),
            answer_norm=ans_norm,
            reason="clear",
        )

    @classmethod
    def build_index(
        cls,
        pairs: Iterable[tuple[str, str]],
        db_path: str | Path,
        *,
        batch_size: int = 10_000,
    ) -> ArchiveDedupIndex:
        """Build or replace a SQLite archive index from ``(answer, clue)`` pairs."""
        target = Path(db_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = target.with_name(f"{target.name}.{os.getpid()}.tmp")
        if tmp_path.exists():
            tmp_path.unlink()

        seen_input = 0
        skipped_empty = 0
        conn = sqlite3.connect(str(tmp_path))
        try:
            conn.execute("PRAGMA journal_mode = OFF")
            conn.execute("PRAGMA synchronous = OFF")
            conn.execute("PRAGMA temp_store = MEMORY")
            conn.execute(
                """
                CREATE TABLE archive_clues (
                    answer_norm TEXT NOT NULL,
                    clue_hash TEXT NOT NULL,
                    tokens TEXT NOT NULL,
                    PRIMARY KEY (answer_norm, clue_hash)
                ) WITHOUT ROWID
                """
            )
            batch: list[tuple[str, str, str]] = []
            for answer, clue in pairs:
                seen_input += 1
                ans_norm = normalize_answer(answer)
                clue_norm = normalize_clue(clue)
                if not ans_norm or not clue_norm:
                    skipped_empty += 1
                    continue
                digest = clue_digest(clue_norm)
                tokens_sorted = " ".join(sorted(set(clue_norm.split())))
                batch.append((ans_norm, digest, tokens_sorted))
                if len(batch) >= batch_size:
                    conn.executemany(
                        "INSERT OR IGNORE INTO archive_clues (answer_norm, clue_hash, tokens) VALUES (?, ?, ?)",
                        batch,
                    )
                    batch.clear()
            if batch:
                conn.executemany(
                    "INSERT OR IGNORE INTO archive_clues (answer_norm, clue_hash, tokens) VALUES (?, ?, ?)",
                    batch,
                )
            conn.commit()
            row = conn.execute("SELECT COUNT(*) FROM archive_clues").fetchone()
            unique_rows = int(row[0]) if row else 0
        finally:
            conn.close()

        os.replace(tmp_path, target)
        index = cls(target)
        index.last_build_stats = {
            "inputPairs": seen_input,
            "skippedEmpty": skipped_empty,
            "uniqueIndexedPairs": unique_rows,
        }
        return index


def build_index(
    pairs: Iterable[tuple[str, str]],
    db_path: str | Path,
    *,
    batch_size: int = 10_000,
) -> ArchiveDedupIndex:
    """Module-level helper delegating to ``ArchiveDedupIndex.build_index``."""
    return ArchiveDedupIndex.build_index(pairs, db_path, batch_size=batch_size)


def default_archive_dedup(
    db_path: str | Path | None = None,
) -> ArchiveDedupIndex | NoopArchiveDedup:
    """Return an ``ArchiveDedupIndex`` if the SQLite file exists, else a no-op stub."""
    resolved = resolve_dedup_db_path(db_path)
    if resolved.is_file():
        return ArchiveDedupIndex(resolved)
    return NoopArchiveDedup(resolved)
