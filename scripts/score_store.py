#!/usr/bin/env python3
"""
ScoreStore — per-portfolio daily composite score persistence.

Stores one score per ticker per day as a JSONL log. A changed same-day
rescore replaces that day's row atomically; prior days remain untouched.
Enables score-delta detection: surface tickers whose signal improved overnight.

Data file: data/portfolios/{id}/daily_scores.jsonl
Line format (one per ticker per day):
  {"date": "2026-04-02", "ticker": "AAPL", "composite": 72.5,
   "momentum": 80.0, "quality": 65.0, "earnings": 55.0,
   "volume": 70.0, "volatility": 60.0, "value_timing": 75.0}
"""

import json
import os
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import AbstractSet, Dict, List, Optional, Tuple

from portfolio_lock import portfolio_lock

SCRIPT_DIR = Path(__file__).parent
DEFAULT_DATA_DIR = SCRIPT_DIR.parent / "data"

# Scores older than this are considered stale and excluded from ranking. A
# ticker in the scan universe is re-scored every ~3 days (rotating extended
# tier), so 7 days tolerates a missed cycle while dropping genuine fossils:
# tickers that scored once and then fell out of scoring (filtered or delisted)
# would otherwise stay frozen at their old score and haunt the rankings
# indefinitely (e.g. MGTX sitting #1 for 6 weeks on a 43-day-old score).
STALE_SCORE_DAYS = 7


class ScoreStore:
    """Manages daily score persistence and delta computation for one portfolio."""

    def __init__(self, portfolio_id: str, data_dir: Path = None):
        self.portfolio_id = portfolio_id
        _data_dir = data_dir or DEFAULT_DATA_DIR
        self._path = _data_dir / "portfolios" / portfolio_id / "daily_scores.jsonl"
        self._path.parent.mkdir(parents=True, exist_ok=True)

    def save_scores(self, scores: List[Dict]) -> None:
        """Save today's scores, correcting changed same-day results.

        An unchanged rescan is idempotent. A rescan after an upstream bar
        repair must replace the earlier score so today's board does not keep
        ranking names from stale price history.

        Args:
            scores: List of dicts with keys: ticker, composite, momentum, quality,
                    earnings, volume, volatility, value_timing
        """
        today = date.today().isoformat()

        incoming = {}
        for s in scores:
            ticker = s.get("ticker", "")
            if not ticker:
                continue
            incoming[ticker] = {
                "date": today,
                "ticker": ticker,
                "composite": round(float(s.get("composite", 0)), 2),
                "momentum": round(float(s.get("momentum", 0)), 2),
                "quality": round(float(s.get("quality", 0)), 2),
                "earnings": round(float(s.get("earnings", 0)), 2),
                "volume": round(float(s.get("volume", 0)), 2),
                "volatility": round(float(s.get("volatility", 0)), 2),
                "value_timing": round(float(s.get("value_timing", 0)), 2),
            }
        if not incoming:
            return

        with portfolio_lock(self.portfolio_id):
            existing_lines = self._path.read_text().splitlines(keepends=True) if self._path.exists() else []
            written_today = {}
            for line in existing_lines:
                try:
                    row = json.loads(line)
                    if row.get("date") == today and row.get("ticker") in incoming:
                        written_today[row["ticker"]] = row
                except (TypeError, ValueError):
                    continue
            changed = {ticker: row for ticker, row in incoming.items()
                       if written_today.get(ticker) != row}
            if not changed:
                return
            new_lines = [json.dumps(row) + "\n" for row in changed.values()]
            revised = set(changed) & set(written_today)
            if not revised:
                with self._path.open("a") as handle:
                    handle.writelines(new_lines)
                return

            kept = []
            for line in existing_lines:
                try:
                    row = json.loads(line)
                    if row.get("date") == today and row.get("ticker") in revised:
                        continue
                except (TypeError, ValueError):
                    pass
                kept.append(line)
            tmp = self._path.with_suffix(".jsonl.tmp")
            try:
                with tmp.open("w") as handle:
                    handle.writelines(kept)
                    handle.writelines(new_lines)
                os.replace(tmp, self._path)
            finally:
                tmp.unlink(missing_ok=True)

    def get_ticker_history(self, ticker: str, days: int = 90) -> List[Dict]:
        """Return per-day score history for a ticker, oldest first.

        Each row: {date, composite, momentum, quality, earnings, volume,
        volatility, value_timing}. Used by position_lineage to emit ScoredEvents.
        """
        if not self._path.exists():
            return []
        cutoff = (date.today() - timedelta(days=days)).isoformat() if days else None
        rows: List[Dict] = []
        with open(self._path) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except Exception:
                    continue
                if row.get("ticker") != ticker:
                    continue
                if cutoff and row.get("date", "") < cutoff:
                    continue
                rows.append(row)
        rows.sort(key=lambda r: r.get("date", ""))
        return rows

    def get_latest_scores(self, max_age_days: int = None) -> Dict[str, float]:
        """Return most recent composite score per ticker.

        Args:
            max_age_days: If set, exclude tickers whose most-recent score is
                older than this many days (i.e. tickers no longer being scored).
                None = no recency filter (returns every ticker ever scored).
        """
        by_ticker: Dict[str, Tuple[str, float]] = {}  # ticker -> (date, composite)
        if not self._path.exists():
            return {}
        with open(self._path) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                    ticker = row["ticker"]
                    d = row["date"]
                    comp = float(row["composite"])
                    if ticker not in by_ticker or d > by_ticker[ticker][0]:
                        by_ticker[ticker] = (d, comp)
                except Exception:
                    continue
        if max_age_days is not None:
            cutoff = (date.today() - timedelta(days=max_age_days)).isoformat()
            return {t: v[1] for t, v in by_ticker.items() if v[0] >= cutoff}
        return {ticker: v[1] for ticker, v in by_ticker.items()}

    def get_all_deltas(self) -> Dict[str, float]:
        """Return today_score - prev_score for every ticker.

        Returns 0.0 for tickers with only one day of history.
        """
        # Collect last two entries per ticker (sorted by date)
        by_ticker: Dict[str, List[Tuple[str, float]]] = defaultdict(list)
        if not self._path.exists():
            return {}
        with open(self._path) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                    by_ticker[row["ticker"]].append((row["date"], float(row["composite"])))
                except Exception:
                    continue

        deltas: Dict[str, float] = {}
        for ticker, entries in by_ticker.items():
            entries.sort(key=lambda x: x[0])  # ascending by date
            if len(entries) < 2:
                deltas[ticker] = 0.0
            else:
                deltas[ticker] = round(entries[-1][1] - entries[-2][1], 2)
        return deltas

    def get_top_by_blended(
        self,
        n: Optional[int],
        delta_weight: float = 0.3,
        max_age_days: int = STALE_SCORE_DAYS,
        allowed: Optional[AbstractSet[str]] = None,
    ) -> List[Tuple[str, float, float]]:
        """Return top-N tickers by blended rank: composite + delta_weight * delta.

        Only ranks tickers scored within `max_age_days` (default STALE_SCORE_DAYS)
        so stale/frozen scores can't dominate the watchlist. Pass None to disable.

        `allowed` (the mandate gate's eligible set) is applied BEFORE the sort
        and the cut, never after: filtering a top-2N list would drop in-mandate
        names that sit far down the generic ranking. None keeps every name.
        `n=None` returns every ranked row.

        Returns list of (ticker, composite, delta) sorted by blended score desc.
        """
        latest = self.get_latest_scores(max_age_days=max_age_days)
        deltas = self.get_all_deltas()

        blended = []
        for ticker, composite in latest.items():
            if allowed is not None and ticker not in allowed:
                continue
            delta = deltas.get(ticker, 0.0)
            blended_score = composite + delta_weight * delta
            blended.append((ticker, composite, delta, blended_score))

        blended.sort(key=lambda x: x[3], reverse=True)
        ranked = blended if n is None else blended[:n]
        return [(t, c, d) for t, c, d, _ in ranked]

    def cleanup(self, keep_days: int = 30) -> int:
        """Remove entries older than keep_days. Returns number of lines removed."""
        if not self._path.exists():
            return 0
        cutoff = (date.today() - timedelta(days=keep_days)).isoformat()
        kept = []
        removed = 0
        with portfolio_lock(self.portfolio_id):
            with open(self._path) as f:
                for line in f:
                    stripped = line.strip()
                    if not stripped:
                        continue
                    try:
                        row = json.loads(stripped)
                        if row.get("date", "") >= cutoff:
                            kept.append(stripped)
                        else:
                            removed += 1
                    except Exception:
                        kept.append(stripped)
            if removed:
                tmp = self._path.with_suffix(".jsonl.tmp")
                try:
                    tmp.write_text("\n".join(kept) + "\n")
                    os.replace(tmp, self._path)
                finally:
                    tmp.unlink(missing_ok=True)
        return removed
