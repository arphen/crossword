"""Deterministic, transparent wordlist curation for fresher crossword fill (G6).

Rescores ``xfill``-format ``WORD;SCORE`` dictionaries into a new output file
without ever mutating source or vendored dictionaries in place.

Ruleset overview:
- Downweights stale crosswordese glue, awkward partials, archaic Roman
  numerals, and obscure US-only agency/highway/state-legislature trivia.
- Upweights lively everyday/modern vocabulary and science/world/European/
  arts/philosophy/geography entries.
- Applies optional personal/couple boosts and blocklist exclusions.
- Enforces ``construction_runtime.py``'s ``^[A-Z]{3,15};[0-9]{1,3}$`` line
  contract with final scores clamped to ``[1, 100]``.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

_WORD_RE = re.compile(r"^[A-Z]{3,15}$")
_ROMAN_NUMERAL_RE = re.compile(
    r"^M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})$"
)
# Everyday English words/names that happen to parse as valid Roman numerals.
_ROMAN_NUMERAL_SAFELIST = frozenset({"MIX", "LIV"})

DEFAULT_BLOCKLIST: frozenset[str] = frozenset({"FUCCBOIS", "METAPIEMAN"})

# Penalty magnitudes (points subtracted from raw score before clamping).
PENALTY_STALE_CROSSWORDESE = 25
PENALTY_AWKWARD_PARTIAL = 25
PENALTY_ARCHAIC_ROMAN = 25
PENALTY_US_TRIVIA_ABBREV = 20

# Boost magnitudes (points added to raw score before clamping).
BOOST_SCIENCE_NOBEL = 12
BOOST_WORLD_EUROPEAN = 10
BOOST_LIVELY_EVERYDAY = 8

STALE_CROSSWORDESE: frozenset[str] = frozenset(
    {
        "AARE",
        "ADIT",
        "AEON",
        "AGAR",
        "AGRA",
        "AGUE",
        "ALAI",
        "ALBS",
        "ALEE",
        "ALIT",
        "AMAH",
        "ANIL",
        "ANOA",
        "APIA",
        "APSE",
        "ARAL",
        "ARCO",
        "ARIL",
        "ASEA",
        "ASTI",
        "ATLI",
        "ATTU",
        "AWLS",
        "ECRU",
        "EDDA",
        "EELY",
        "EGAD",
        "ELHI",
        "ENOL",
        "EPEE",
        "ERNE",
        "ERSE",
        "ESNE",
        "ETAL",
        "ETUI",
        "EYRE",
        "ICER",
        "IDES",
        "ITER",
        "OAST",
        "ODEA",
        "ODIC",
        "OENO",
        "OLEA",
        "OLEO",
        "OLIO",
        "OLLA",
        "OMER",
        "ONER",
        "ORAD",
        "ORLE",
        "ORTS",
        "OSAR",
        "RHEA",
        "RIAL",
        "RIEL",
        "ROOD",
        "SCAD",
        "SERA",
        "SHAD",
        "SHAT",
        "SLOE",
        "SNEE",
        "STOA",
        "SUET",
        "SYNE",
        "TAEL",
        "TAPA",
        "TRET",
        "TSAR",
        "ULEE",
        "ULNA",
        "UNAU",
        "UNCO",
        "URDU",
        "UREA",
        "URSA",
        "URUS",
        "UTAS",
        "UVEA",
        "WADI",
        "WALE",
        "WEAL",
        "WOLD",
        "YARE",
    }
)

AWKWARD_PARTIALS: frozenset[str] = frozenset(
    {
        "AGIN",
        "ANDTHE",
        "ASAN",
        "ASIF",
        "ASIS",
        "ATA",
        "ATAD",
        "ATIT",
        "ATPAR",
        "ATTHE",
        "BYA",
        "ETSEQ",
        "FORA",
        "FORTHE",
        "FROMTHE",
        "IBID",
        "INA",
        "INONE",
        "INONIT",
        "INRE",
        "INTHE",
        "INTOA",
        "ISIT",
        "ITSA",
        "LOCIT",
        "OFA",
        "OFTHE",
        "OFUSE",
        "ONA",
        "ONONE",
        "ONPAR",
        "ONTHE",
        "ONTOA",
        "OPCIT",
        "ORSO",
        "TOA",
        "TOONE",
        "TOTHE",
        "UPAT",
        "WITHA",
    }
)

OBSCURE_US_TRIVIA_ABBREVS: frozenset[str] = frozenset(
    {
        "AARP",
        "ACLU",
        "AFDC",
        "AFSCME",
        "AFTRA",
        "ALDOT",
        "AMER",
        "APB",
        "ASCAP",
        "ASSEM",
        "ASSN",
        "ASU",
        "ATTY",
        "BMV",
        "BOLO",
        "BPA",
        "BYU",
        "CALPERS",
        "CALTRANS",
        "CBO",
        "CDL",
        "CFPB",
        "CFTC",
        "CHP",
        "CPSC",
        "DARPA",
        "DEPT",
        "DIST",
        "DMV",
        "DNC",
        "DOT",
        "DUI",
        "DWI",
        "EEOC",
        "ERISA",
        "FDIC",
        "FDNY",
        "FDOT",
        "FEC",
        "FERC",
        "FHWA",
        "FICA",
        "FINRA",
        "FSU",
        "GAO",
        "GOP",
        "GOV",
        "GSA",
        "HEW",
        "HIPAA",
        "HOA",
        "HUD",
        "ILGWU",
        "JROTC",
        "LAPD",
        "LEGIS",
        "LPGA",
        "LSU",
        "MADD",
        "MARAD",
        "MARTA",
        "MBTA",
        "MDOT",
        "MSHA",
        "MSU",
        "NASD",
        "NATL",
        "NHTSA",
        "NIOSH",
        "NIRA",
        "NJDOT",
        "NLRB",
        "NORAD",
        "NRC",
        "NTSB",
        "NYPD",
        "NYS",
        "NYSDOT",
        "OCC",
        "ODOT",
        "OEO",
        "OMB",
        "OSHA",
        "OSU",
        "PAC",
        "PACS",
        "PENNDOT",
        "PHMSA",
        "PTA",
        "PTO",
        "REP",
        "RMV",
        "RNC",
        "ROTC",
        "SADD",
        "SBA",
        "SEIU",
        "SELECTMAN",
        "SEN",
        "SEPTA",
        "SESAC",
        "SMU",
        "SSA",
        "STATEHOUSE",
        "TANF",
        "TCU",
        "TVA",
        "TXDOT",
        "UCSB",
        "UCSD",
        "UMBC",
        "UNC",
        "USAF",
        "USAFA",
        "USAID",
        "USCG",
        "USDA",
        "USFS",
        "USGA",
        "USGS",
        "USIA",
        "USMA",
        "USMC",
        "USNA",
        "USPS",
        "UTEP",
        "VFW",
        "WMATA",
        "WSU",
    }
)

SCIENCE_NOBEL_ENTRIES: frozenset[str] = frozenset(
    {
        "AMPERE",
        "ARCHIMEDES",
        "AURORA",
        "AXIOM",
        "BOHR",
        "BOSE",
        "CATALYST",
        "COPERNICUS",
        "COSMOS",
        "CURIE",
        "DARWIN",
        "DIRAC",
        "DOPPLER",
        "ECLIPSE",
        "EINSTEIN",
        "ELECTRON",
        "ENTROPY",
        "ENZYME",
        "EQUINOX",
        "EUCLID",
        "EULER",
        "FARADAY",
        "FERMI",
        "FEYNMAN",
        "FLEMING",
        "FRANKLIN",
        "GALAXY",
        "GALILEO",
        "GAUSS",
        "GENOME",
        "GOODALL",
        "HABER",
        "HAWKING",
        "HEISENBERG",
        "HERTZ",
        "HUBBLE",
        "ISOTOPE",
        "JOULE",
        "KELVIN",
        "KEPLER",
        "LAVOISIER",
        "LOVELACE",
        "MATRIX",
        "MAXWELL",
        "MEIOSIS",
        "MEITNER",
        "MENDEL",
        "MENDELEEV",
        "MITOSIS",
        "NEBULA",
        "NEUTRINO",
        "NEUTRON",
        "NEWTON",
        "NOETHER",
        "OHM",
        "ORBITAL",
        "OSMOSIS",
        "PARADOX",
        "PASCAL",
        "PASTEUR",
        "PAULING",
        "PENDULUM",
        "PHOTON",
        "PLANCK",
        "POLYMER",
        "PRISM",
        "PROTON",
        "PULSAR",
        "PYTHAGORAS",
        "QUANTUM",
        "QUARK",
        "QUASAR",
        "RAMAN",
        "ROENTGEN",
        "SAGAN",
        "SCHRODINGER",
        "SOLSTICE",
        "SPECTRUM",
        "SYNAPSE",
        "TESLA",
        "THEOREM",
        "TURING",
        "VALENCE",
        "VECTOR",
        "VOLT",
        "WATT",
    }
)

WORLD_EUROPEAN_ENTRIES: frozenset[str] = frozenset(
    {
        "ALPS",
        "AMAZON",
        "ANDALUSIA",
        "ANKARA",
        "ANTWERP",
        "ARENDT",
        "ARIA",
        "ARISTOTLE",
        "ATHENS",
        "BACH",
        "BALKANS",
        "BARCELONA",
        "BAROQUE",
        "BASEL",
        "BAUHAUS",
        "BAVARIA",
        "BEAUVOIR",
        "BEETHOVEN",
        "BERGEN",
        "BERLIN",
        "BERN",
        "BOGOTA",
        "BOHEMIA",
        "BOLOGNA",
        "BORDEAUX",
        "BORGES",
        "BRAHMS",
        "BRECHT",
        "BRNO",
        "BRUGES",
        "BUENOSAIRES",
        "CAIRO",
        "CAMUS",
        "CANTATA",
        "CARPATHIANS",
        "CATALONIA",
        "CERVANTES",
        "CEZANNE",
        "CHEKHOV",
        "CHIAROSCURO",
        "CHOPIN",
        "COLOGNE",
        "DANUBE",
        "DANTE",
        "DEBUSSY",
        "DERRIDA",
        "DESCARTES",
        "DNIEPER",
        "DOLOMITES",
        "DOSTOEVSKY",
        "DRAVA",
        "DRESDEN",
        "DVORAK",
        "ELBE",
        "ESPERANTO",
        "ETUDE",
        "FLORENCE",
        "FOUCAULT",
        "FRESCO",
        "FUGUE",
        "GANGES",
        "GDANSK",
        "GENEVA",
        "GERMAN",
        "GHENT",
        "GOETHE",
        "GOTHIC",
        "GOYA",
        "GRANADA",
        "GRAZ",
        "HABERMAS",
        "HAMBURG",
        "HANOI",
        "HEGEL",
        "HELSINKI",
        "HESSE",
        "HOBBES",
        "HUME",
        "IBERIA",
        "ISTANBUL",
        "KAFKA",
        "KANDINSKY",
        "KANT",
        "KIERKEGAARD",
        "KLEE",
        "KLIMT",
        "KRAKOW",
        "KYOTO",
        "LEGATO",
        "LEIBNIZ",
        "LEIPZIG",
        "LEM",
        "LIBRETTO",
        "LISBON",
        "LJUBLJANA",
        "LOCKE",
        "LOIRE",
        "LYON",
        "MADRID",
        "MAHLER",
        "MANN",
        "MARQUEZ",
        "MARSEILLE",
        "MATISSE",
        "MEKONG",
        "MICKIEWICZ",
        "MILAN",
        "MILOSZ",
        "MONET",
        "MOSAIC",
        "MOZART",
        "MUNICH",
        "NABOKOV",
        "NAIROBI",
        "NAPLES",
        "NERUDA",
        "NIETZSCHE",
        "NILE",
        "NOCTURNE",
        "ODER",
        "OPERA",
        "OSAKA",
        "OSLO",
        "PETRARCH",
        "PICASSO",
        "PLATO",
        "POLISH",
        "POPPER",
        "PORTO",
        "PRAGUE",
        "PRELUDE",
        "PRESEREN",
        "PUCCINI",
        "PUSHKIN",
        "PYRENEES",
        "QUITO",
        "RAVEL",
        "REMBRANDT",
        "RHINE",
        "RHONE",
        "RIGA",
        "RILKE",
        "ROCOCO",
        "ROUSSEAU",
        "RUSSELL",
        "SALZBURG",
        "SANTIAGO",
        "SARTRE",
        "SAVA",
        "SCHIELE",
        "SCHILLER",
        "SCHOPENHAUER",
        "SCHUBERT",
        "SEINE",
        "SEOUL",
        "SEVILLE",
        "SFORZANDO",
        "SFUMATO",
        "SILESIA",
        "SLOVENE",
        "SLOVENIAN",
        "SMETANA",
        "SOCRATES",
        "SONATA",
        "SPANISH",
        "SPINOZA",
        "STACCATO",
        "STOCKHOLM",
        "STRAVINSKY",
        "SZYMBORSKA",
        "TAGUS",
        "TAIPEI",
        "TALLINN",
        "THAMES",
        "THESSALONIKI",
        "TIBER",
        "TOLEDO",
        "TOLSTOY",
        "TRIESTE",
        "TURIN",
        "TUSCANY",
        "UPPSALA",
        "UTRECHT",
        "VELAZQUEZ",
        "VENICE",
        "VERDI",
        "VERMEER",
        "VIENNA",
        "VILNIUS",
        "VISTULA",
        "VIVALDI",
        "VOLGA",
        "VOLTAIRE",
        "WARSAW",
        "WITTGENSTEIN",
        "WROCLAW",
        "ZURICH",
    }
)

LIVELY_EVERYDAY_ENTRIES: frozenset[str] = frozenset(
    {
        "ALCHEMY",
        "AVATAR",
        "AVOCADO",
        "BADGER",
        "BARISTA",
        "BASIL",
        "BIOME",
        "BISTRO",
        "BRIOCHE",
        "BROWSER",
        "CAFE",
        "CANOPY",
        "CARDAMOM",
        "CINNAMON",
        "COMPASS",
        "CROISSANT",
        "CRYPTO",
        "CYPRESS",
        "DAYDREAM",
        "DRONE",
        "EMOJI",
        "ESPRESSO",
        "ESTUARY",
        "EUPHORIA",
        "FALAFEL",
        "FALCON",
        "FERMENT",
        "FIREFLY",
        "FJORD",
        "FOXGLOVE",
        "GELATO",
        "GLACIER",
        "HASHTAG",
        "HERON",
        "HUMMUS",
        "HYBRID",
        "JASMINE",
        "KALEIDOSCOPE",
        "KINGFISHER",
        "LABYRINTH",
        "LANTERN",
        "LAVENDER",
        "MATCHA",
        "MEADOW",
        "MEME",
        "MONSOON",
        "NOSTALGIA",
        "ORCHARD",
        "ORIGAMI",
        "OTTER",
        "PIXEL",
        "PLAYLIST",
        "PODCAST",
        "QUINOA",
        "RAMEN",
        "REDWOOD",
        "ROAST",
        "ROUTER",
        "SAFFRON",
        "SAVANNA",
        "SELFIE",
        "SENSOR",
        "SEQUOIA",
        "SERENDIPITY",
        "SERVER",
        "SILHOUETTE",
        "SKETCH",
        "SOLAR",
        "SOURDOUGH",
        "STREAM",
        "TAPAS",
        "TAPESTRY",
        "THYME",
        "TUNDRA",
        "TURBINE",
        "UMAMI",
        "VELVET",
        "WANDERLUST",
        "WHISPER",
    }
)


@dataclass(frozen=True)
class CurationReceipt:
    """Counts-only summary of a wordlist curation run."""

    entries_read: int
    entries_written: int
    penalized_count: int
    boosted_count: int
    blocked_count: int
    mean_score_before: float
    mean_score_after: float
    sha256: str

    def to_dict(self) -> dict[str, int | float | str]:
        return {
            "entries_read": self.entries_read,
            "entries_written": self.entries_written,
            "penalized_count": self.penalized_count,
            "boosted_count": self.boosted_count,
            "blocked_count": self.blocked_count,
            "mean_score_before": self.mean_score_before,
            "mean_score_after": self.mean_score_after,
            "sha256": self.sha256,
        }


def is_archaic_roman_numeral(word: str) -> bool:
    """Return True if *word* is an archaic Roman numeral rather than an English word."""
    return (
        3 <= len(word) <= 15
        and word not in _ROMAN_NUMERAL_SAFELIST
        and _ROMAN_NUMERAL_RE.fullmatch(word) is not None
    )


def _clamp_score(score: int) -> int:
    return max(1, min(100, int(score)))


def score_word(
    word: str,
    base_score: int,
    *,
    personal_boosts: Mapping[str, int] | None = None,
) -> tuple[int, int]:
    """Compute ``(new_score, delta_applied)`` deterministically for one entry.

    ``delta_applied`` is ``new_score - clamped_base_score``? No: we return
    ``(final_score, rule_delta)`` where ``rule_delta`` reflects the net adjustment
    from rules + personal boosts before clamping, so callers can tell whether
    an entry was penalized or boosted even when near the ``[1, 100]`` bounds.
    """
    normalized = word.strip().upper()
    clamped_base = _clamp_score(base_score)

    penalty = 0
    if normalized in STALE_CROSSWORDESE:
        penalty = max(penalty, PENALTY_STALE_CROSSWORDESE)
    if normalized in AWKWARD_PARTIALS:
        penalty = max(penalty, PENALTY_AWKWARD_PARTIAL)
    if is_archaic_roman_numeral(normalized):
        penalty = max(penalty, PENALTY_ARCHAIC_ROMAN)
    if normalized in OBSCURE_US_TRIVIA_ABBREVS:
        penalty = max(penalty, PENALTY_US_TRIVIA_ABBREV)

    domain_boost = 0
    if normalized in SCIENCE_NOBEL_ENTRIES:
        domain_boost = max(domain_boost, BOOST_SCIENCE_NOBEL)
    if normalized in WORLD_EUROPEAN_ENTRIES:
        domain_boost = max(domain_boost, BOOST_WORLD_EUROPEAN)
    if normalized in LIVELY_EVERYDAY_ENTRIES:
        domain_boost = max(domain_boost, BOOST_LIVELY_EVERYDAY)

    personal_delta = 0
    if personal_boosts:
        personal_delta = int(personal_boosts.get(normalized, 0))

    net_delta = domain_boost + personal_delta - penalty
    final_score = _clamp_score(clamped_base + net_delta)
    return final_score, net_delta


def _normalize_boosts(personal_boosts: Mapping[str, int] | None) -> dict[str, int]:
    if not personal_boosts:
        return {}
    normalized: dict[str, int] = {}
    for key, value in personal_boosts.items():
        if not isinstance(key, str) or isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"Invalid personal boost entry: {key!r}: {value!r}")
        word = key.strip().upper()
        if not _WORD_RE.fullmatch(word):
            raise ValueError(f"Invalid personal boost word: {key!r}")
        normalized[word] = value
    return normalized


def _normalize_blocklist(blocklist: Iterable[str] | None) -> frozenset[str]:
    if blocklist is None:
        return DEFAULT_BLOCKLIST
    items: set[str] = set()
    for entry in blocklist:
        if not isinstance(entry, str):
            raise ValueError(f"Invalid blocklist word: {entry!r}")
        word = entry.strip().upper()
        if word:
            items.add(word)
    return frozenset(items)


def curate_wordlist_lines(
    lines: Iterable[str],
    *,
    personal_boosts: Mapping[str, int] | None = None,
    blocklist: Iterable[str] | None = None,
) -> tuple[list[str], CurationReceipt]:
    """Curate ``WORD;SCORE`` lines into validated ``WORD;SCORE`` output lines."""
    boosts = _normalize_boosts(personal_boosts)
    blocked_words = _normalize_blocklist(blocklist)

    entries_read = 0
    blocked_count = 0
    penalized_count = 0
    boosted_count = 0
    seen: set[str] = set()
    before_scores: list[int] = []
    after_scores: list[int] = []
    output_lines: list[str] = []

    for raw_line in lines:
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#") or ";" not in stripped:
            continue
        word_part, score_part = stripped.split(";", 1)
        word = word_part.strip().upper()
        try:
            base_score = int(score_part.strip())
        except ValueError:
            continue

        entries_read += 1
        if not _WORD_RE.fullmatch(word):
            continue
        if word in seen:
            continue
        seen.add(word)

        if word in blocked_words:
            blocked_count += 1
            continue

        clamped_base = _clamp_score(base_score)
        final_score, net_delta = score_word(word, clamped_base, personal_boosts=boosts)

        if net_delta < 0:
            penalized_count += 1
        elif net_delta > 0:
            boosted_count += 1

        before_scores.append(clamped_base)
        after_scores.append(final_score)
        output_lines.append(f"{word};{final_score}")

    if not output_lines:
        raise ValueError("Wordlist curation produced zero valid entries")

    encoded = ("\n".join(output_lines) + "\n").encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()
    mean_before = round(sum(before_scores) / len(before_scores), 4)
    mean_after = round(sum(after_scores) / len(after_scores), 4)

    receipt = CurationReceipt(
        entries_read=entries_read,
        entries_written=len(output_lines),
        penalized_count=penalized_count,
        boosted_count=boosted_count,
        blocked_count=blocked_count,
        mean_score_before=mean_before,
        mean_score_after=mean_after,
        sha256=digest,
    )
    return output_lines, receipt


def curate_wordlist_file(
    input_path: str | Path,
    output_path: str | Path,
    *,
    personal_boosts: Mapping[str, int] | None = None,
    blocklist: Iterable[str] | None = None,
) -> CurationReceipt:
    """Read *input_path*, rescore deterministically, and write *output_path*.

    Never mutates *input_path* in place.
    """
    src = Path(input_path).resolve()
    dst = Path(output_path).resolve()
    if src == dst:
        raise ValueError("Refusing to overwrite input wordlist in place")
    if not src.is_file():
        raise FileNotFoundError(f"Input wordlist not found: {src}")

    with src.open("r", encoding="utf-8") as handle:
        output_lines, receipt = curate_wordlist_lines(
            handle,
            personal_boosts=personal_boosts,
            blocklist=blocklist,
        )

    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dst.with_name(f".{dst.name}.tmp")
    tmp_path.write_text("\n".join(output_lines) + "\n", encoding="utf-8")
    tmp_path.replace(dst)
    return receipt
