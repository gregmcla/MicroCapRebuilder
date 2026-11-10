#!/usr/bin/env python3
"""Yahoo's screener sectors and industries, and a deterministic name resolver.

Yahoo's screener returns nothing for a sector or industry name it does not
know, and says nothing. Desk configs written by an AI interview carried
other-taxonomy names ("Financials", "Consumer Discretionary"), near-spellings
("Drug Manufacturers—Specialty & Generic" with a long dash) and shortened
names ("Logistics"), so whole screens came back empty or tiny (2026-11-09).

The one list of Yahoo's names is the `yfscreen` package's `data/industry.csv`
(columns `sector,value`), already a requirement. Two quirks in that file are
corrected here, both checked against Yahoo:

* The 14 Basic Materials industries are repeated under Consumer Defensive and
  Technology. Each industry belongs to the FIRST sector it is listed under.
* One row holds the untranslated label `FILTERLABEL_TOOLS_ACCESSORIES`. Yahoo's
  screener returns nothing for that string and 33 rows for "Tools & Accessories"
  (read-only probe, 2026-11-09), so the real name is used.

No AI and no network. Names are compared by a KEY: lower case, any dash or
punctuation as a space, "&" as "and", and each word without a plural ending
("Semiconductor" and "Semiconductors" share a key; "Utility" and "Utilities"
too). Rules, first hit wins:

Sectors (`resolve_sector`, one name or None):
1. exact; 2. same key, including a short alias table (GICS-style names and
"Tech"); 3. a unique word match: every word of the given name is in exactly one
sector ("Financial" -> "Financial Services"; "Consumer" fits two, so a miss).

Industries (`expand_industry`, a list, empty for a miss):
1. exact; 2. same key, including a short alias table; 3. a FAMILY: the given
name is the part before " - " of two or more industries, and expands to all of
them ("Software" -> "Software - Application" and "Software - Infrastructure";
"Insurance" -> the five "Insurance - ..." industries, not Insurance Brokers);
4. a unique word-subset match: every word is in exactly one industry
("Logistics" -> "Integrated Freight & Logistics"). Two or more candidates is a
miss, and so is a sector name in the industry list (an industry list holding
"Technology" is a sector in the wrong place, not "Information Technology
Services"). Rule 2 always runs before rule 4, so a plural spelling of a real
industry can never be beaten by a longer name that happens to hold its words.

Anything else is unmatched. A wrong translation is worse than a reported miss,
so nothing here guesses beyond these rules.
"""
from __future__ import annotations

import csv
import re
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Optional


class TaxonomyUnavailable(RuntimeError):
    """Yahoo's list could not be read, so no name can be resolved."""


_LABEL_FIXES = {"FILTERLABEL_TOOLS_ACCESSORIES": "Tools & Accessories"}
_FAMILY_SEP = " - "

# Other taxonomies' sector names whose Yahoo sector is unambiguous.
_SECTOR_ALIASES = {
    "Financials": "Financial Services",
    "Consumer Discretionary": "Consumer Cyclical",
    "Consumer Staples": "Consumer Defensive",
    "Information Technology": "Technology",
    "Tech": "Technology",
    "Health Care": "Healthcare",
    "Materials": "Basic Materials",
    "Telecommunication Services": "Communication Services",
    "Telecommunications": "Communication Services",
    "Communications": "Communication Services",
}

# GICS sub-industry names with one clear Yahoo home that the word rule cannot
# reach (a word of the GICS name is missing from the Yahoo name).
_INDUSTRY_ALIASES = {
    "Oil & Gas Exploration & Production": "Oil & Gas E&P",
    "Oil & Gas Storage & Transportation": "Oil & Gas Midstream",
    "Air Freight & Logistics": "Integrated Freight & Logistics",
    "Electrical Components & Equipment": "Electrical Equipment & Parts",
    "Managed Health Care": "Healthcare Plans",
    "Biotech": "Biotechnology",
}

_DASHES = "‐‑‒–—―−﹘﹣－"
_DASH_RE = re.compile(f"[{_DASHES}]")
_NON_WORD_RE = re.compile(r"[^a-z0-9]+")


def _csv_path() -> Path:
    try:
        import yfscreen
    except ImportError as exc:
        raise TaxonomyUnavailable(f"yfscreen is not installed: {exc}") from exc
    return Path(yfscreen.__file__).parent / "data" / "industry.csv"


@lru_cache(maxsize=1)
def _taxonomy() -> tuple:
    """``(sectors in file order, {industry: sector} in file order)``."""
    path = _csv_path()
    sectors: list = []
    industry_sector: dict = {}
    try:
        with path.open(newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                sector = (row.get("sector") or "").strip()
                industry = (row.get("value") or "").strip()
                if not sector or not industry:
                    continue
                industry = _LABEL_FIXES.get(industry, industry)
                if sector not in sectors:
                    sectors.append(sector)
                industry_sector.setdefault(industry, sector)
    except (OSError, csv.Error) as exc:
        raise TaxonomyUnavailable(f"cannot read {path}: {exc}") from exc
    if not sectors or not industry_sector:
        raise TaxonomyUnavailable(f"{path} holds no sectors or industries")
    return tuple(sectors), dict(industry_sector)


def sectors() -> tuple:
    """Yahoo's sector names."""
    return _taxonomy()[0]


def industry_sectors() -> dict:
    """``{industry: sector}`` for every Yahoo industry."""
    return dict(_taxonomy()[1])


def industries_by_sector() -> dict:
    """``{sector: [industries]}`` in Yahoo's order."""
    out: dict = {sector: [] for sector in sectors()}
    for industry, sector in _taxonomy()[1].items():
        out[sector].append(industry)
    return out


def normalise(name: str) -> str:
    """Lower case, any dash or punctuation as a space, "&" as "and", single
    spaces. Word endings are kept; see `key` for the comparison form."""
    text = _DASH_RE.sub(" ", str(name or "")).lower().replace("&", " and ")
    return " ".join(_NON_WORD_RE.sub(" ", text).split())


def _singular(word: str) -> str:
    """One word without a plural ending: "utilities" -> "utility",
    "semiconductors" -> "semiconductor". Short words ("gas") and "-ss" words
    ("business") are left alone."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def key(name: str) -> str:
    """Comparison key: `normalise`, then each word singular."""
    return " ".join(_singular(word) for word in normalise(name).split())


def _words(name: str) -> frozenset:
    return frozenset(word for word in key(name).split() if word != "and")


@lru_cache(maxsize=1)
def _indexes() -> dict:
    sector_list, industry_sector = _taxonomy()
    sector_by_key = {key(s): s for s in sector_list}
    for alias, target in _SECTOR_ALIASES.items():
        sector_by_key.setdefault(key(alias), target)
    industry_by_key = {key(i): i for i in industry_sector}
    for alias, target in _INDUSTRY_ALIASES.items():
        industry_by_key.setdefault(key(alias), target)
    families: dict = {}
    for industry in industry_sector:
        if _FAMILY_SEP in industry:
            families.setdefault(key(industry.split(_FAMILY_SEP)[0]), []).append(industry)
    return {
        "sector_by_key": sector_by_key,
        "sector_words": [(s, _words(s)) for s in sector_list],
        "industry_by_key": industry_by_key,
        "industry_words": [(i, _words(i)) for i in industry_sector],
        "families": {k: v for k, v in families.items() if len(v) >= 2},
    }


def _sector_by_name(name: str) -> Optional[str]:
    """Exact, same key or alias; no word rule."""
    if name in sectors():
        return name
    return _indexes()["sector_by_key"].get(key(name))


def resolve_sector(name) -> Optional[str]:
    """Yahoo's exact sector name for `name`, or None."""
    if not isinstance(name, str) or not name.strip():
        return None
    found = _sector_by_name(name)
    if found:
        return found
    wanted = _words(name)
    if not wanted:
        return None
    candidates = [s for s, words in _indexes()["sector_words"] if wanted <= words]
    return candidates[0] if len(candidates) == 1 else None


def expand_industry(name) -> list:
    """Yahoo's industry names for `name`: one, several (a family), or none."""
    if not isinstance(name, str) or not name.strip():
        return []
    if name in _taxonomy()[1]:
        return [name]
    index = _indexes()
    name_key = key(name)
    found = index["industry_by_key"].get(name_key)
    if found:
        return [found]
    family = index["families"].get(name_key)
    if family:
        return list(family)
    if _sector_by_name(name):
        return []
    wanted = _words(name)
    if not wanted:
        return []
    candidates = [i for i, words in index["industry_words"] if wanted <= words]
    return candidates if len(candidates) == 1 else []


def resolve_industry(name) -> Optional[str]:
    """Yahoo's exact industry name when `name` means exactly one, else None
    (a family that expands to several is None here; see `expand_industry`)."""
    found = expand_industry(name)
    return found[0] if len(found) == 1 else None


def resolve_names(sector_names: Iterable, industry_names: Iterable) -> dict:
    """Translate a screener config's names.

    Returns::

        {"sectors": [...], "industries": [...],      # Yahoo's names, given order
         "translated": [{"kind", "given", "yahoo": [names]}],
         "unmatched": [{"kind", "given"}],
         "sector_added": [{"industry", "sector"}]}

    An exact name passes through untouched (duplicates included), so an
    already-correct config yields the same lists. A translated name adds only
    Yahoo names not already in its list. `sector_added` lists each matched
    industry whose sector the desk did not name although it named sectors:
    Yahoo ANDs the two, so the screen searches that sector too.
    """
    out = {"sectors": [], "industries": [], "translated": [], "unmatched": [], "sector_added": []}
    for kind, field, given_names in (("sector", "sectors", sector_names),
                                     ("industry", "industries", industry_names)):
        # Names a translation added; an exact name already among them is not
        # repeated. Exact names are otherwise kept as written, duplicates
        # included, so an all-exact config keeps its lists and its cache key.
        added_by_translation: set = set()
        for given in given_names or []:
            yahoo = [resolve_sector(given)] if kind == "sector" else expand_industry(given)
            yahoo = [n for n in yahoo if n]
            if not yahoo:
                out["unmatched"].append({"kind": kind, "given": str(given)})
            elif yahoo == [given]:
                if given not in added_by_translation:
                    out[field].append(given)
            else:
                for name in yahoo:
                    if name not in out[field]:
                        out[field].append(name)
                        added_by_translation.add(name)
                out["translated"].append({"kind": kind, "given": str(given), "yahoo": yahoo})
    if out["sectors"]:
        sector_of = _taxonomy()[1]
        for industry in dict.fromkeys(out["industries"]):
            sector = sector_of[industry]
            if sector not in out["sectors"]:
                out["sector_added"].append({"industry": industry, "sector": sector})
    return out


def rewrite_names(sector_names: Iterable, industry_names: Iterable) -> tuple:
    """``(sectors, industries, report)`` for storing a NEW config: each matched
    name replaced by Yahoo's (a family by all its members), each unmatched one
    kept as written so it stays visible, no name twice. `report` is
    `resolve_names` without the two lists."""
    names = resolve_names(sector_names, industry_names)
    lookup = {(t["kind"], t["given"]): t["yahoo"] for t in names["translated"]}
    stored: dict = {"sector": [], "industry": []}
    for kind, given_list in (("sector", sector_names), ("industry", industry_names)):
        for given in given_list or []:
            for name in lookup.get((kind, str(given)), [str(given)]):
                if name not in stored[kind]:
                    stored[kind].append(name)
    report = {k: names[k] for k in ("translated", "unmatched", "sector_added")}
    return stored["sector"], stored["industry"], report


def _quoted_list(names: list) -> str:
    quoted = [f'"{n}"' for n in names]
    return quoted[0] if len(quoted) == 1 else ", ".join(quoted[:-1]) + " and " + quoted[-1]


def describe_translation(item: dict) -> str:
    """'Industry "Software" is read as Yahoo's "Software - Application" and
    "Software - Infrastructure"'."""
    return (f'{str(item.get("kind", "")).title()} "{item.get("given")}" is read as '
            f"Yahoo's {_quoted_list(list(item.get('yahoo') or []))}")


def describe_sector_added(item: dict) -> str:
    """'Insurance Brokers is in Financial Services, which this desk did not
    list; it is searched anyway'."""
    return (f"{item.get('industry')} is in {item.get('sector')}, which this desk did not "
            f"list; it is searched anyway")


def describe_unmatched(unmatched: Iterable) -> Optional[str]:
    """The one plain operator line for unmatched names, or None."""
    names = [str(item.get("given")) for item in unmatched or [] if isinstance(item, dict)]
    if not names:
        return None
    return "These search names matched nothing on Yahoo: " + ", ".join(names)


def prompt_list() -> str:
    """Yahoo's list for an AI prompt: each sector, then its industries."""
    return "\n".join(
        f"- {sector}: {'; '.join(industries)}"
        for sector, industries in industries_by_sector().items()
    )
