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

`resolve_sector` and `resolve_industry` return Yahoo's exact name or None.
No AI and no network. In order:

1. exact match;
2. normalised match: case, whitespace, any dash form, "&" versus "and", and
   stray punctuation are ignored;
3. a short alias table for other taxonomies' names (GICS and the like);
4. industries only: a unique word-subset match. If every word of the given
   name appears in exactly one Yahoo industry, that industry. Two or more
   candidates is not a match, and neither is a name that is one of Yahoo's
   sectors (an industry list holding "Technology" is a sector in the wrong
   place, not "Information Technology Services").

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

# Other taxonomies' sector names whose Yahoo sector is unambiguous.
_SECTOR_ALIASES = {
    "Financials": "Financial Services",
    "Consumer Discretionary": "Consumer Cyclical",
    "Consumer Staples": "Consumer Defensive",
    "Information Technology": "Technology",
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
    """Comparison key: lower case, any dash or punctuation as a space, "&" as
    "and", single spaces."""
    text = _DASH_RE.sub(" ", str(name or "")).lower().replace("&", " and ")
    return " ".join(_NON_WORD_RE.sub(" ", text).split())


def _words(name: str) -> frozenset:
    return frozenset(w for w in normalise(name).split() if w != "and")


@lru_cache(maxsize=1)
def _indexes() -> tuple:
    sector_list, industry_sector = _taxonomy()
    sector_by_key = {normalise(s): s for s in sector_list}
    for alias, target in _SECTOR_ALIASES.items():
        sector_by_key.setdefault(normalise(alias), target)
    industry_by_key = {normalise(i): i for i in industry_sector}
    for alias, target in _INDUSTRY_ALIASES.items():
        industry_by_key.setdefault(normalise(alias), target)
    industry_words = [(i, _words(i)) for i in industry_sector]
    return sector_by_key, industry_by_key, industry_words


def resolve_sector(name) -> Optional[str]:
    """Yahoo's exact sector name for `name`, or None."""
    if not isinstance(name, str) or not name.strip():
        return None
    if name in sectors():
        return name
    return _indexes()[0].get(normalise(name))


def resolve_industry(name) -> Optional[str]:
    """Yahoo's exact industry name for `name`, or None."""
    if not isinstance(name, str) or not name.strip():
        return None
    if name in _taxonomy()[1]:
        return name
    _sector_by_key, industry_by_key, industry_words = _indexes()
    found = industry_by_key.get(normalise(name))
    if found:
        return found
    if resolve_sector(name):
        return None
    wanted = _words(name)
    if not wanted:
        return None
    candidates = [industry for industry, words in industry_words if wanted <= words]
    return candidates[0] if len(candidates) == 1 else None


def resolve_names(sector_names: Iterable, industry_names: Iterable) -> dict:
    """Translate a screener config's names.

    Returns ``{"sectors": [...], "industries": [...], "translated": [...],
    "unmatched": [...]}``. The two lists hold Yahoo's names in the given order
    (an exact name passes through untouched, so an already-correct config
    yields the same lists); `translated` holds ``{"kind", "given", "yahoo"}``
    for each name that was changed and `unmatched` ``{"kind", "given"}`` for
    each name that matched nothing.
    """
    out = {"sectors": [], "industries": [], "translated": [], "unmatched": []}
    for kind, names, resolve in (("sector", sector_names, resolve_sector),
                                 ("industry", industry_names, resolve_industry)):
        for given in names or []:
            yahoo = resolve(given)
            if yahoo is None:
                out["unmatched"].append({"kind": kind, "given": str(given)})
                continue
            out["sectors" if kind == "sector" else "industries"].append(yahoo)
            if yahoo != given:
                out["translated"].append({"kind": kind, "given": str(given), "yahoo": yahoo})
    return out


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
