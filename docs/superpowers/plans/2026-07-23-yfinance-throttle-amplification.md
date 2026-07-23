# yfinance Throttle-Amplification Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stop a throttled Yahoo scan from making itself worse, and stop the degraded result from reading as healthy to the PM.

**Architecture:** Three defects compound during a throttled scan. (A) `cached_download` abandons timed-out download threads that keep fetching and keep consuming Yahoo's rate budget, so each timeout raises the odds of the next one. (B) The 1y fallback retries the *same* throttled tickers against the *same* throttled endpoint immediately, costing ~11.5 min to recover 1 ticker. (C) Scan health records the *requested* universe (3000), never the *covered* one (1346), so a 44.9%-coverage scan writes `degraded: false`. We bound download concurrency with a worker-released semaphore, make the 1y fallback conditional on the failure *mode*, and record true coverage as a **throttled** verdict that is deliberately distinct from **starved** — because `analysis_service.py:133` responds to `degraded` with a full-universe rescan, which is the worst possible response to rate limiting.

**Tech Stack:** Python 3.12, pytest, yfinance ≥0.2.50 (curl_cffi), pandas.

## Global Constraints

- `python3`, never `python`. Tests run via `.venv/bin/python -m pytest` — deps live in `.venv`, not system python3.
- `except Exception as e:` — never bare `except:`. Never swallow errors silently.
- `pathlib.Path` for all paths. Import column names from `schema.py`, never hardcode.
- All strategy params come from `data/portfolios/{id}/config.json` — never hardcode thresholds; new keys get a documented default.
- `scripts/yf_session.py` is one of four files that **requires `.venv/bin/python -m pytest tests/integration/ -v` to pass BEFORE and AFTER any change** (CLAUDE.md). Do not skip this.
- Never `git stash` / `reset --hard` / `checkout` another ref in this repo — including inside debug one-liners. `data/portfolios/{id}/*.csv` and `*.jsonl` are gitignored and have **no version history**; destructive operations on them are unrecoverable.
- Do not run a live `mcr analyze` against a real desk as a verification step. All verification here is hermetic.

## Observed Incident (2026-07-23, desk `max`)

The numbers every task is calibrated against. Run started 10:40:12, completed 11:08, 1661.6s total.

| Signal | Value |
|---|---|
| Universe requested | 3000 tickers, 15 chunks × 200 |
| 3mo chunks timed out at 60s | 4 (10:43:30, 10:46:01, 10:47:34, 10:49:31) |
| 3mo coverage | **1345 / 3000 (44.8%)** |
| 1y fallback cost | ~11.5 min (15 more chunks) |
| 1y fallback gain | **1 ticker** (1345 → 1346) |
| Total pre-warm | 1373.9s of the 1661.6s run (**83%**) |
| Process threads | 263 → **536** peak → 4 after |
| Scan health verdict | `{"universe": 3000, "degraded": false, "reasons": []}` |
| Decision impact | 0 BUYs (regime call), 2 SELLs from held-position stops — **watchlist did not affect today's outcome** |

Timeout spacing tightened as threads accumulated (clean through 10:42, then 10:43/10:46/10:47/10:49/10:51), which is the signature of a feedback loop rather than of independent random throttling.

---

### Task 1: Bound in-flight downloads so abandoned fetches displace new work instead of stacking

`t.join(timeout=)` does not cancel a thread — it only stops waiting. The abandoned `yf.download` keeps running, and yfinance fans out its own per-ticker workers underneath, which is why one dead chunk adds dozens of threads. Fix: a process-wide semaphore acquired by the **caller** and released by the **worker's** `finally`. An abandoned download therefore keeps holding its slot until it genuinely finishes, so zombies throttle us instead of amplifying us. `threading.Semaphore` (unlike `Lock`) explicitly permits release from a thread other than the acquirer — that is what makes this ownership split legal.

**Files:**
- Modify: `scripts/yf_session.py:161-176` (the download block) and the module constants near `scripts/yf_session.py:40-52`
- Test: `scripts/tests/test_yf_download_concurrency.py` (create)

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces: module-level `_MAX_INFLIGHT_DOWNLOADS: int`, `_inflight: threading.Semaphore`, `_DOWNLOAD_TIMEOUT: int`, `_SLOT_WAIT_TIMEOUT: int`, and `_note_throttle() -> None` / `get_throttle_events() -> int` / `reset_throttle_stats() -> None` in `scripts/yf_session.py`. Task 2 consumes `get_throttle_events` and `reset_throttle_stats`.

- [ ] **Step 1: Confirm the integration suite is green BEFORE touching the file**

Run: `.venv/bin/python -m pytest tests/integration/ -v`
Expected: all pass. If anything fails here, STOP — it is pre-existing and must be triaged before this change, or you will not be able to tell your change apart from it.

- [ ] **Step 2: Write the failing test**

Create `scripts/tests/test_yf_download_concurrency.py`:

```python
#!/usr/bin/env python3
"""An abandoned yf.download must keep holding its concurrency slot (2026-07-23).

`cached_download` guards yf.download with `t.join(timeout=...)`. That does NOT
cancel the thread — on timeout the download keeps running and keeps competing
for Yahoo's rate budget, so every subsequent chunk grew likelier to time out.
Live on desk `max`: 4 of 15 chunks timed out, process threads went 263 -> 536,
and 3mo bar coverage landed at 1345/3000 (44.8%).

The slot must be released by the WORKER, not by the caller after join, so that
zombies displace new work instead of stacking on top of it.
"""

import sys
import threading
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import yf_session as yfs  # noqa: E402


def test_abandoned_download_still_holds_its_slot(tmp_path):
    yfs._CACHE_DIR = tmp_path
    yfs.reset_throttle_stats()

    release = threading.Event()
    started = []
    started_lock = threading.Lock()

    def _blocking_download(tickers, period=None, **kwargs):
        with started_lock:
            started.append(tickers)
        release.wait(timeout=10)
        return pd.DataFrame({"Close": [1.0]})

    with patch.object(yfs, "_MAX_INFLIGHT_DOWNLOADS", 1), \
         patch.object(yfs, "_inflight", threading.Semaphore(1)), \
         patch.object(yfs, "_DOWNLOAD_TIMEOUT", 0.2), \
         patch.object(yfs, "_SLOT_WAIT_TIMEOUT", 0.5), \
         patch.object(yfs.yf, "download", _blocking_download):

        # First call times out and is abandoned; its worker still holds the slot.
        first = yfs.cached_download("AAA", period="3mo")
        assert first.empty, "an abandoned download must return empty, not block forever"

        # Second call must NOT be able to start a download — no slot is free.
        second = yfs.cached_download("BBB", period="3mo")
        assert second.empty, "no slot was free, so this must return empty"
        with started_lock:
            assert started == ["AAA"], (
                f"the abandoned fetch must still hold its slot; started={started}"
            )

        # Both refusals are throttle signals for the fallback decision (Task 2).
        assert yfs.get_throttle_events() == 2

        # Let the zombie finish and confirm the slot is genuinely returned.
        release.set()
        yfs._inflight.acquire(timeout=5)
        yfs._inflight.release()


def test_successful_download_releases_its_slot(tmp_path):
    yfs._CACHE_DIR = tmp_path
    yfs.reset_throttle_stats()

    with patch.object(yfs, "_MAX_INFLIGHT_DOWNLOADS", 1), \
         patch.object(yfs, "_inflight", threading.Semaphore(1)), \
         patch.object(yfs, "_DOWNLOAD_TIMEOUT", 5), \
         patch.object(yfs.yf, "download",
                      return_value=pd.DataFrame({"Close": [1.0, 2.0]})), \
         patch.object(yfs, "_content_matches_tickers", return_value=True):

        for ticker in ("AAA", "BBB", "CCC"):
            df = yfs.cached_download(ticker, period="3mo")
            assert not df.empty, f"{ticker} should have downloaded cleanly"

        assert yfs.get_throttle_events() == 0, "clean downloads are not throttle events"


def test_empty_response_counts_as_a_throttle_event(tmp_path):
    yfs._CACHE_DIR = tmp_path
    yfs.reset_throttle_stats()

    with patch.object(yfs, "_DOWNLOAD_TIMEOUT", 5), \
         patch.object(yfs.yf, "download", return_value=pd.DataFrame()):
        df = yfs.cached_download("AAA", period="3mo")

    assert df.empty
    assert yfs.get_throttle_events() == 1, (
        "an empty frame is Yahoo's rate-limit tell and must feed the fallback decision"
    )
```

- [ ] **Step 3: Run the test to verify it fails**

Run: `.venv/bin/python -m pytest scripts/tests/test_yf_download_concurrency.py -v`
Expected: FAIL with `AttributeError: module 'yf_session' has no attribute 'reset_throttle_stats'`

- [ ] **Step 4: Add the module-level constants and throttle counter**

In `scripts/yf_session.py`, after the `_log = get_logger("yf_bars")` line (currently `scripts/yf_session.py:52`), add:

```python
# --- Download concurrency + throttle accounting (2026-07-23 incident) ---------
# A chunk that exceeds _DOWNLOAD_TIMEOUT is ABANDONED, not cancelled: Python
# cannot kill a thread and yf.download is opaque to cooperative cancellation.
# The abandoned thread keeps fetching and keeps competing for Yahoo's rate
# budget, so each timeout raised the odds of the next one (desk `max`: threads
# 263 -> 536, 3mo coverage 44.8%). This semaphore is acquired by the CALLER and
# released by the WORKER's finally block, so an abandoned download keeps holding
# its slot until it truly finishes — zombies displace new work instead of
# stacking on top of it. threading.Semaphore (unlike Lock) permits release from
# a thread other than the acquirer, which is what makes that split legal.
_MAX_INFLIGHT_DOWNLOADS = int(os.environ.get("YF_MAX_INFLIGHT", "2"))
_inflight = threading.Semaphore(_MAX_INFLIGHT_DOWNLOADS)
_DOWNLOAD_TIMEOUT = 60      # seconds per batch chunk
_SLOT_WAIT_TIMEOUT = 120    # max wait for a free slot before declaring throttle

_throttle_events = 0
_throttle_lock = threading.Lock()


def _note_throttle() -> None:
    """Record one throttle tell: a timeout, an empty frame, or a slot starvation."""
    global _throttle_events
    with _throttle_lock:
        _throttle_events += 1


def reset_throttle_stats() -> None:
    """Zero the throttle counter. Call once at the start of a pre-warm round."""
    global _throttle_events
    with _throttle_lock:
        _throttle_events = 0


def get_throttle_events() -> int:
    """How many throttle tells since the last reset (drives the 1y fallback call)."""
    with _throttle_lock:
        return _throttle_events
```

- [ ] **Step 5: Replace the download block with the slot-guarded version**

In `scripts/yf_session.py`, replace this block (currently `scripts/yf_session.py:161-176`):

```python
        # Cache miss — download with hard timeout to prevent indefinite hangs
        _DOWNLOAD_TIMEOUT = 60  # seconds per batch chunk
        result = [pd.DataFrame()]

        def _do_download():
            try:
                result[0] = yf.download(tickers, period=period, **kwargs)
            except Exception as e:
                _diag.warning("yf.download failed for %s: %s", tickers, e)

        t = threading.Thread(target=_do_download, daemon=True)
        t.start()
        t.join(timeout=_DOWNLOAD_TIMEOUT)
        if t.is_alive():
            ticker_label = tickers if isinstance(tickers, str) else f"{len(tickers)} tickers"
            _diag.warning("yf.download timed out after %ss for %s", _DOWNLOAD_TIMEOUT, ticker_label)
        df = result[0]
```

with:

```python
        # Cache miss — download with hard timeout to prevent indefinite hangs.
        # The timeout abandons the thread rather than cancelling it, so the slot
        # is released by the worker itself (see _inflight above).
        result = [pd.DataFrame()]
        ticker_label = tickers if isinstance(tickers, str) else f"{len(tickers)} tickers"

        def _do_download():
            try:
                result[0] = yf.download(tickers, period=period, **kwargs)
            except Exception as e:
                _diag.warning("yf.download failed for %s: %s", tickers, e)
            finally:
                _inflight.release()

        if not _inflight.acquire(timeout=_SLOT_WAIT_TIMEOUT):
            _note_throttle()
            _diag.warning(
                "no download slot free within %ss for %s — all %d slots held by "
                "abandoned fetches; treating as throttled",
                _SLOT_WAIT_TIMEOUT, ticker_label, _MAX_INFLIGHT_DOWNLOADS)
            return pd.DataFrame()

        t = threading.Thread(target=_do_download, daemon=True)
        try:
            t.start()
        except Exception as e:
            # Thread.start() can raise under fd/thread exhaustion. The worker's
            # finally never runs in that case, so release the slot here or we
            # leak it permanently and starve every later chunk.
            _inflight.release()
            _note_throttle()
            _diag.warning("could not start download thread for %s: %s", ticker_label, e)
            return pd.DataFrame()

        t.join(timeout=_DOWNLOAD_TIMEOUT)
        timed_out = t.is_alive()
        if timed_out:
            _note_throttle()
            _diag.warning(
                "yf.download timed out after %ss for %s (abandoned; its slot stays "
                "held until it finishes)", _DOWNLOAD_TIMEOUT, ticker_label)
        df = result[0]
        if df.empty and not timed_out:
            # An empty frame is Yahoo's rate-limit tell, not a clean "no data".
            # Guarded by `not timed_out` so one failed chunk counts ONCE: a
            # timeout always leaves result[0] empty, and double-counting it would
            # inflate the counter that Task 2's fallback threshold reads.
            _note_throttle()
```

- [ ] **Step 6: Run the test to verify it passes**

Run: `.venv/bin/python -m pytest scripts/tests/test_yf_download_concurrency.py -v`
Expected: 3 passed

- [ ] **Step 7: Run the guard suites**

Run: `.venv/bin/python -m pytest tests/integration/ scripts/tests/test_cache_no_evict_on_oserror.py tests/test_cache_layer.py -v`
Expected: all pass, same count as Step 1.

- [ ] **Step 8: Commit**

```bash
git add scripts/yf_session.py scripts/tests/test_yf_download_concurrency.py
git commit -m "fix(yf): abandoned downloads hold their slot instead of amplifying throttle

t.join(timeout=) does not cancel the thread. Abandoned yf.download calls kept
fetching and kept competing for Yahoo's rate budget, so each timeout raised the
odds of the next (desk max 2026-07-23: threads 263->536, 3mo coverage 44.8%).
Bound concurrency with a caller-acquired, worker-released semaphore so zombies
displace new work rather than stacking on it."
```

---

### Task 2: Skip the 1y fallback when the 3mo round was throttled

The fallback exists for "3mo unavailable but 1y available." Under throttling it re-requests the same tickers from the same rate-limited endpoint with no backoff, and it fails the same way: on 2026-07-23 it burned ~11.5 min (15 chunks, 83% of the run's wall clock went to pre-warm) to move coverage from 1345 to **1346**. Decide by failure *mode*, not by coverage alone.

**Files:**
- Modify: `scripts/stock_discovery.py:1112-1128`
- Test: `scripts/tests/test_prewarm_fallback.py` (create)

**Interfaces:**
- Consumes: `yf_session.get_throttle_events()` and `yf_session.reset_throttle_stats()` from Task 1.
- Produces: module constant `THROTTLE_FALLBACK_CEILING: int` in `scripts/stock_discovery.py`; sets instance attribute `self._bars_covered: int` consumed by Task 3.

- [ ] **Step 1: Write the failing test**

Create `scripts/tests/test_prewarm_fallback.py`:

```python
#!/usr/bin/env python3
"""The 1y fallback must not retry a throttled endpoint (2026-07-23).

The fallback is for "3mo missing but 1y present". Under Yahoo throttling it
re-requests the same tickers from the same rate-limited endpoint immediately.
Live on desk `max` it cost ~11.5 minutes and recovered exactly one ticker
(1345 -> 1346 of 3000). Low coverage alone must not trigger it — the failure
mode has to look like absence, not like rate limiting.
"""

import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import stock_discovery as sd  # noqa: E402


class _Recorder:
    """Stands in for StockDiscovery, capturing which periods got pre-warmed."""

    def __init__(self, covered_3mo):
        self.scan_universe = [f"T{i:04d}" for i in range(1000)]
        self._price_cache = {f"T{i:04d}_3mo": object() for i in range(covered_3mo)}
        self.periods_fetched = []

    def _prewarm_cache(self, tickers, chunk_size=200, periods=("1y", "3mo")):
        self.periods_fetched.append(tuple(periods))


def _decide(covered_3mo, throttle_events):
    """Run only the fallback decision from _run_score_all against a stub."""
    rec = _Recorder(covered_3mo)
    with patch.object(sd, "get_throttle_events", return_value=throttle_events), \
         patch.object(sd, "reset_throttle_stats", lambda: None):
        sd._prewarm_bars_with_fallback(rec)
    return rec


def test_throttled_low_coverage_skips_the_1y_fallback():
    rec = _decide(covered_3mo=448, throttle_events=4)
    assert rec.periods_fetched == [("3mo",)], (
        "a throttled round must not retry the same endpoint; "
        f"got {rec.periods_fetched}"
    )


def test_clean_low_coverage_still_runs_the_1y_fallback():
    # Low coverage with no throttle tells is the case the fallback was built for:
    # 3mo genuinely absent for these names, 1y plausibly present.
    rec = _decide(covered_3mo=448, throttle_events=0)
    assert rec.periods_fetched == [("3mo",), ("1y",)], (
        f"clean low coverage must still fall back; got {rec.periods_fetched}"
    )


def test_healthy_coverage_never_falls_back():
    rec = _decide(covered_3mo=900, throttle_events=0)
    assert rec.periods_fetched == [("3mo",)]


def test_coverage_is_recorded_on_the_instance_for_scan_health():
    rec = _decide(covered_3mo=448, throttle_events=4)
    assert rec._bars_covered == 448, (
        "scan health needs the covered count, not the requested universe size"
    )
    assert rec._bars_throttled is True
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv/bin/python -m pytest scripts/tests/test_prewarm_fallback.py -v`
Expected: FAIL with `AttributeError: module 'stock_discovery' has no attribute '_prewarm_bars_with_fallback'`

- [ ] **Step 3: Extract the decision into a testable module-level function**

In `scripts/stock_discovery.py`, add the import near the other `yf_session` imports at the top of the module:

```python
from yf_session import get_throttle_events, reset_throttle_stats
```

Then add this module-level function immediately above the `class StockDiscovery` definition:

```python
# How many throttle tells make a 1y retry pointless. On 2026-07-23 desk `max`
# logged 4 timeouts in the 3mo round; the 1y fallback then spent 11.5 minutes to
# recover a single ticker (1345 -> 1346 of 3000).
THROTTLE_FALLBACK_CEILING = 3


def _prewarm_bars_with_fallback(disc) -> None:
    """Pre-warm 3mo bars, falling back to 1y ONLY when the failure looks like
    absence rather than rate limiting.

    Records `disc._bars_covered` (how many tickers actually have usable bars)
    and `disc._bars_throttled` (whether Yahoo rate-limited us) for scan health —
    the requested universe size says nothing about what the scan actually saw.
    """
    reset_throttle_stats()
    disc._prewarm_cache(disc.scan_universe, periods=("3mo",))
    throttled_chunks = get_throttle_events()

    universe_n = len(disc.scan_universe)
    cov = sum(1 for t in disc.scan_universe if f"{t}_3mo" in disc._price_cache)

    if cov < universe_n * 0.5:
        if throttled_chunks >= THROTTLE_FALLBACK_CEILING:
            print(f"  3mo prewarm covered only {cov}/{universe_n} after "
                  f"{throttled_chunks} throttled chunk(s) — SKIPPING the 1y fallback "
                  f"(same tickers, same rate-limited endpoint; on 2026-07-23 it cost "
                  f"11.5 min and recovered 1 ticker)")
        else:
            print(f"  3mo prewarm covered only {cov}/{universe_n} — adding 1y fallback")
            disc._prewarm_cache(disc.scan_universe, periods=("1y",))

    disc._bars_covered = sum(
        1 for t in disc.scan_universe
        if f"{t}_3mo" in disc._price_cache or f"{t}_1y" in disc._price_cache
    )
    disc._bars_throttled = throttled_chunks >= THROTTLE_FALLBACK_CEILING
```

- [ ] **Step 4: Call it from `_run_score_all`**

In `scripts/stock_discovery.py`, replace this block (currently `scripts/stock_discovery.py:1112-1126`):

```python
        t0 = time.time()
        self._prewarm_cache(self.scan_universe, periods=("3mo",))
        # Safety net: if the 3mo batch was largely throttled, fall back to 1y so
        # the price/volume filter still has data (1y is a valid superset for it).
        cov = sum(1 for t in self.scan_universe if f"{t}_3mo" in self._price_cache)
        if cov < len(self.scan_universe) * 0.5:
            print(f"  3mo prewarm covered only {cov}/{len(self.scan_universe)} — adding 1y fallback")
            self._prewarm_cache(self.scan_universe, periods=("1y",))
        print(f"  Price pre-warm done in {time.time() - t0:.1f}s")
        covered = sum(
            1 for t in self.scan_universe
            if f"{t}_3mo" in self._price_cache or f"{t}_1y" in self._price_cache
        )
```

with:

```python
        t0 = time.time()
        _prewarm_bars_with_fallback(self)
        print(f"  Price pre-warm done in {time.time() - t0:.1f}s")
        covered = self._bars_covered
```

- [ ] **Step 5: Run the test to verify it passes**

Run: `.venv/bin/python -m pytest scripts/tests/test_prewarm_fallback.py -v`
Expected: 4 passed

- [ ] **Step 6: Run the score-all guard tests**

Run: `.venv/bin/python -m pytest scripts/tests/test_score_all.py scripts/tests/test_score_first_watchlist.py tests/integration/ -v`
Expected: all pass.

- [ ] **Step 7: Commit**

```bash
git add scripts/stock_discovery.py scripts/tests/test_prewarm_fallback.py
git commit -m "fix(scan): skip the 1y fallback when the 3mo round was throttled

The fallback is for '3mo absent, 1y present'. Under throttling it re-requests
the same tickers from the same rate-limited endpoint: on desk max 2026-07-23 it
burned 11.5 min to move coverage 1345 -> 1346 of 3000. Decide by failure mode."
```

---

### Task 3: Record true bar coverage in scan health

`scripts/stock_discovery.py:1259` writes `"universe": len(self.scan_universe)` — the size of what we *asked for*. The health verdict at `scripts/watchlist_manager.py:753` then compares 3000 against `min_healthy_universe` (150) and rules healthy, while only 1346 tickers had usable bars. The health record measures ambition, not achievement. `covered` is already computed; it is simply never persisted.

**Files:**
- Modify: `scripts/stock_discovery.py:1256-1265` (scan-health write)
- Modify: `scripts/watchlist_manager.py:749-762` (health verdict)
- Test: `tests/integration/test_scan_health.py` (extend)

**Interfaces:**
- Consumes: `disc._bars_covered` and `disc._bars_throttled` from Task 2.
- Produces: scan-health JSON keys `bars_covered: int | None` and `throttled: bool`, plus config key `discovery.min_bar_coverage` (float, default `0.5`). Task 4 consumes `throttled`.

- [ ] **Step 1: Write the failing test**

Append to `tests/integration/test_scan_health.py`:

```python
def test_scan_health_records_covered_bars_not_requested_universe(seed_portfolio):
    """A 3000-ticker request that only fetched 1346 must record 1346 (2026-07-23).

    Desk `max` wrote {"universe": 3000, "degraded": false} while 44.9% of the
    universe had no bars at all. The verdict compared the requested size against
    min_healthy_universe (150) and saw nothing wrong.
    """
    from watchlist_manager import _scan_health_verdict

    verdict = _scan_health_verdict(
        health={"universe": 3000, "bars_covered": 1346, "throttled": True},
        stats={"total_active": 220},
        config={},
    )
    assert verdict["degraded"] is True
    assert verdict["throttled"] is True
    assert any("coverage" in r for r in verdict["reasons"]), verdict["reasons"]


def test_healthy_coverage_is_not_flagged(seed_portfolio):
    from watchlist_manager import _scan_health_verdict

    verdict = _scan_health_verdict(
        health={"universe": 3000, "bars_covered": 2900, "throttled": False},
        stats={"total_active": 220},
        config={},
    )
    assert verdict["degraded"] is False
    assert verdict["reasons"] == []


def test_starvation_is_degraded_but_not_throttled(seed_portfolio):
    """Starvation and throttling are different failures with opposite remedies."""
    from watchlist_manager import _scan_health_verdict

    verdict = _scan_health_verdict(
        health={"universe": 40, "bars_covered": 40, "throttled": False},
        stats={"total_active": 5},
        config={},
    )
    assert verdict["degraded"] is True
    assert verdict["throttled"] is False


def test_coverage_threshold_is_configurable(seed_portfolio):
    from watchlist_manager import _scan_health_verdict

    verdict = _scan_health_verdict(
        health={"universe": 1000, "bars_covered": 600, "throttled": True},
        stats={"total_active": 220},
        config={"discovery": {"min_bar_coverage": 0.9}},
    )
    assert verdict["degraded"] is True, "600/1000 is below a 0.9 floor"
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv/bin/python -m pytest tests/integration/test_scan_health.py -v`
Expected: FAIL with `ImportError: cannot import name '_scan_health_verdict' from 'watchlist_manager'`

- [ ] **Step 3: Persist the covered count in the scan-health write**

In `scripts/stock_discovery.py`, replace the health write body (currently `scripts/stock_discovery.py:1258-1264`):

```python
                hp.write_text(json.dumps({
                    "at": datetime.now().isoformat(timespec="seconds"),
                    "universe": len(self.scan_universe),
                    "survivors": len(survivors),
                    "candidates": len(candidates),
                    "full_universe": bool(self.full_universe),
                }))
```

with:

```python
                hp.write_text(json.dumps({
                    "at": datetime.now().isoformat(timespec="seconds"),
                    "universe": len(self.scan_universe),
                    # What the scan actually SAW, not what it asked for. The
                    # requested size says nothing about coverage: on 2026-07-23
                    # desk `max` requested 3000 and had bars for 1346.
                    "bars_covered": getattr(self, "_bars_covered", None),
                    "throttled": bool(getattr(self, "_bars_throttled", False)),
                    "survivors": len(survivors),
                    "candidates": len(candidates),
                    "full_universe": bool(self.full_universe),
                }))
```

- [ ] **Step 4: Extract and extend the health verdict**

In `scripts/watchlist_manager.py`, add this module-level function immediately above the `WatchlistManager` class definition:

```python
def _scan_health_verdict(health: dict, stats: dict, config: dict) -> dict:
    """Rule on scan degradation from the recorded counts.

    Returns the keys merged onto the scan-health file. `throttled` is kept
    SEPARATE from `degraded` on purpose: a starved scan recovers by rescanning
    the full universe (analysis_service.py), but a throttled scan must back off
    instead — retrying harder against a rate limiter is the failure, not the fix.
    """
    discovery_cfg = (config.get("discovery", {}) or {})
    min_universe = int(discovery_cfg.get("min_healthy_universe", 150))
    min_coverage = float(discovery_cfg.get("min_bar_coverage", 0.5))

    reasons = []
    if stats.get("discovery_error"):
        reasons.append(f"discovery error: {str(stats['discovery_error'])[:120]}")
    if stats.get("degraded_scan"):
        reasons.append("degraded scan (few stocks discovered) — board preserved")

    u = health.get("universe")
    if isinstance(u, int) and u < min_universe:
        reasons.append(f"universe {u} < {min_universe}")

    covered = health.get("bars_covered")
    if isinstance(covered, int) and isinstance(u, int) and u > 0 and covered < min_coverage * u:
        reasons.append(
            f"bar coverage {covered}/{u} ({covered / u:.0%} < {min_coverage:.0%})")

    if int(stats.get("total_active") or 0) < 30:
        reasons.append(f"watchlist thin ({stats.get('total_active')})")

    return {
        "watchlist_active": stats.get("total_active"),
        "degraded": bool(reasons),
        "throttled": bool(health.get("throttled")),
        "reasons": reasons,
    }
```

Then in `WatchlistManager.update_watchlist`, replace the inline verdict block (currently `scripts/watchlist_manager.py:749-762`, from `min_universe = int(` through the `health.update({...})` call) with:

```python
                verdict = _scan_health_verdict(health, stats, self.config)
                health.update(verdict)
                reasons = verdict["reasons"]
```

- [ ] **Step 5: Run the test to verify it passes**

Run: `.venv/bin/python -m pytest tests/integration/test_scan_health.py -v`
Expected: all pass, including the 4 new tests.

- [ ] **Step 6: Confirm the incident would now be caught**

Run:

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder && .venv/bin/python -c "
import sys; sys.path.insert(0, 'scripts')
from watchlist_manager import _scan_health_verdict
v = _scan_health_verdict(
    health={'universe': 3000, 'bars_covered': 1346, 'throttled': True},
    stats={'total_active': 220}, config={})
print(v)
assert v['degraded'] and v['throttled'], v
print('2026-07-23 max run would now be flagged')
"
```

Expected: prints the verdict with `'degraded': True, 'throttled': True` and a `bar coverage 1346/3000 (45% < 50%)` reason, then `2026-07-23 max run would now be flagged`.

- [ ] **Step 7: Commit**

```bash
git add scripts/stock_discovery.py scripts/watchlist_manager.py tests/integration/test_scan_health.py
git commit -m "fix(scan-health): record bars actually covered, not universe requested

Health recorded the REQUESTED universe (3000) and compared it to
min_healthy_universe(150), so desk max's 1346/3000 run wrote degraded:false.
Persist bars_covered + throttled and rule on coverage ratio."
```

---

### Task 4: Make a throttled scan back off instead of rescanning harder

This task is why Task 3 keeps `throttled` separate from `degraded`. `scripts/analysis_service.py:133` sets `_full = "thin" in reason or "degraded" in reason`, so marking today's run degraded would schedule a **full-universe** rescan 30 minutes later. Against a rate limiter that is strictly more load, which throttles harder, which marks it degraded again — the Task 1 feedback loop rebuilt at the scheduling layer. A throttled scan must stay honest to the PM without triggering a retry storm.

**Files:**
- Modify: `scripts/data_freshness.py:80-88` (staleness reason)
- Modify: `scripts/analysis_service.py:130-134` (full-universe decision)
- Test: `tests/integration/test_scan_health.py` (extend)

**Interfaces:**
- Consumes: scan-health key `throttled` from Task 3.
- Produces: module constant `THROTTLE_BACKOFF_SECONDS: int` in `scripts/data_freshness.py`.

- [ ] **Step 1: Write the failing test**

Append to `tests/integration/test_scan_health.py`:

```python
def test_throttled_scan_does_not_trigger_an_early_rescan(seed_portfolio):
    """Retrying harder against a rate limiter is the failure, not the fix.

    A degraded scan re-triggers after DEGRADED_RESCAN_SECONDS and
    analysis_service escalates it to a FULL-universe scan. For a throttled scan
    that is exactly backwards, so throttling gets a longer backoff window.
    """
    sp = seed_portfolio
    from data_freshness import THROTTLE_BACKOFF_SECONDS, watchlist_staleness_reason

    _write_healthy_watchlist(sp)
    scan_health_path(sp.portfolio_id).write_text(json.dumps({
        "universe": 3000, "bars_covered": 1346,
        "degraded": True, "throttled": True,
        "reasons": ["bar coverage 1346/3000 (45% < 50%)"],
    }))

    _age_watchlist(sp, DEGRADED_RESCAN_SECONDS + 60)
    assert watchlist_staleness_reason(sp.portfolio_id) is None, (
        "a throttled scan must ride out its backoff, not rescan in 30 minutes"
    )

    _age_watchlist(sp, THROTTLE_BACKOFF_SECONDS + 60)
    reason = watchlist_staleness_reason(sp.portfolio_id)
    assert reason is not None and "throttled" in reason, reason


def test_throttle_backoff_never_outlives_the_normal_refresh(seed_portfolio):
    """The backoff suppresses the 30-min retry storm, not the 2-hourly refresh."""
    sp = seed_portfolio
    from data_freshness import (
        THROTTLE_BACKOFF_SECONDS,
        WATCHLIST_STALE_SECONDS,
        watchlist_staleness_reason,
    )

    assert THROTTLE_BACKOFF_SECONDS < WATCHLIST_STALE_SECONDS, (
        "a backoff longer than the staleness window can never fire"
    )

    _write_healthy_watchlist(sp)
    scan_health_path(sp.portfolio_id).write_text(json.dumps({
        "universe": 3000, "bars_covered": 1346,
        "degraded": True, "throttled": True, "reasons": ["bar coverage 1346/3000"],
    }))
    _age_watchlist(sp, WATCHLIST_STALE_SECONDS + 60)

    reason = watchlist_staleness_reason(sp.portfolio_id)
    assert reason is not None and "old" in reason, (
        f"past the staleness window a throttled desk still refreshes; got {reason}"
    )


def test_starved_scan_still_rescans_promptly(seed_portfolio):
    """The existing starvation remedy must not regress."""
    sp = seed_portfolio
    from data_freshness import watchlist_staleness_reason

    _write_healthy_watchlist(sp)
    scan_health_path(sp.portfolio_id).write_text(json.dumps({
        "universe": 40, "degraded": True, "throttled": False,
        "reasons": ["universe 40 < 150"],
    }))
    _age_watchlist(sp, DEGRADED_RESCAN_SECONDS + 60)

    reason = watchlist_staleness_reason(sp.portfolio_id)
    assert reason is not None and "degraded" in reason, reason


def test_throttled_rescan_does_not_escalate_to_full_universe():
    """analysis_service escalates degraded -> full universe. Throttle must not."""
    from analysis_service import _wants_full_universe

    assert _wants_full_universe("watchlist thin (5 entries)") is True
    assert _wants_full_universe("last scan degraded (universe 40 < 150)") is True
    assert _wants_full_universe(
        "last scan throttled (bar coverage 1346/3000 (45% < 50%))") is False
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv/bin/python -m pytest tests/integration/test_scan_health.py -v`
Expected: FAIL with `ImportError: cannot import name 'THROTTLE_BACKOFF_SECONDS' from 'data_freshness'`

- [ ] **Step 3: Add the backoff window and branch the staleness reason**

In `scripts/data_freshness.py`, add next to `DEGRADED_RESCAN_SECONDS` (currently `scripts/data_freshness.py:27`):

```python
# A throttled scan needs the OPPOSITE remedy from a starved one. Starvation is
# fixed by rescanning the full universe; throttling is caused by load, so an
# early rescan feeds the rate limiter that caused it. Ride out a longer window.
#
# MUST stay below WATCHLIST_STALE_SECONDS (2h) or it is unreachable dead code:
# the plain age branch above fires first and rescans regardless. That ceiling is
# deliberate — this suppresses the 30-minute retry STORM, not the normal 2-hourly
# refresh, which is ordinary cadence rather than amplification.
THROTTLE_BACKOFF_SECONDS = 90 * 60
assert THROTTLE_BACKOFF_SECONDS < WATCHLIST_STALE_SECONDS, (
    "throttle backoff must fit inside the staleness window or it never fires")
```

Then replace the degraded branch (currently `scripts/data_freshness.py:85-87`):

```python
        health = read_scan_health(portfolio_id)
        if health and health.get("degraded"):
            reasons = "; ".join(health.get("reasons") or []) or "unspecified"
            return f"last scan degraded ({reasons})"
```

with:

```python
        health = read_scan_health(portfolio_id)
        if health and health.get("degraded"):
            reasons = "; ".join(health.get("reasons") or []) or "unspecified"
            if health.get("throttled"):
                # Rate-limited, not starved: rescanning early just feeds the
                # limiter. Stay quiet until the longer backoff window elapses.
                if age >= THROTTLE_BACKOFF_SECONDS:
                    return f"last scan throttled ({reasons})"
                return None
            return f"last scan degraded ({reasons})"
```

- [ ] **Step 4: Stop throttled reasons escalating to a full-universe scan**

In `scripts/analysis_service.py`, add this module-level function above `_refresh_watchlist_if_stale` (the function containing `scripts/analysis_service.py:133`):

```python
def _wants_full_universe(reason: str) -> bool:
    """Thin/starved scans recover by seeing everything; throttled ones do not.

    A full-universe rescan is the heaviest request we make. Issuing it because
    Yahoo just rate-limited us is the amplification loop, not the recovery.
    """
    if "throttled" in reason:
        return False
    return "thin" in reason or "degraded" in reason
```

Then replace the assignment (currently `scripts/analysis_service.py:133`):

```python
        _full = "thin" in reason or "degraded" in reason
```

with:

```python
        _full = _wants_full_universe(reason)
```

- [ ] **Step 5: Run the test to verify it passes**

Run: `.venv/bin/python -m pytest tests/integration/test_scan_health.py -v`
Expected: all pass.

- [ ] **Step 6: Confirm the PM is still told the truth**

The backoff suppresses the *rescan*, never the *disclosure* — `build_freshness_context` (`scripts/data_freshness.py:135`) reads `degraded` independently and puts it in the prompt. Verify:

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder && .venv/bin/python -c "
import sys; sys.path.insert(0, 'scripts')
import inspect, data_freshness
src = inspect.getsource(data_freshness.build_freshness_context)
assert \"_health.get('degraded')\" in src or '_health.get(\"degraded\")' in src, src
assert 'THROTTLE_BACKOFF_SECONDS' not in src, (
    'the backoff must gate the RESCAN only; it must never gate disclosure')
print('build_freshness_context still flags degraded scans to the PM, ungated')
"
```

Expected: `build_freshness_context still flags degraded scans to the PM, ungated`

- [ ] **Step 7: Run the full suite**

Run: `.venv/bin/python -m pytest tests/ scripts/tests/`
Expected: 664 + 15 new = **679 passed**. If the baseline has drifted, the requirement is "baseline count + 15, zero failures."

- [ ] **Step 8: Commit**

```bash
git add scripts/data_freshness.py scripts/analysis_service.py tests/integration/test_scan_health.py
git commit -m "fix(freshness): a throttled scan backs off; only a starved one rescans

analysis_service escalates any 'degraded' reason to a FULL-universe rescan.
Applied to throttling that rebuilds the amplification loop at the scheduling
layer: more load against the limiter that caused the degradation. Throttled
scans get a 3h backoff and never escalate; the PM briefing is unchanged."
```

---

## Verification: does the incident actually get better?

Run after all four tasks. This is hermetic — it does **not** call Yahoo and does **not** touch a live desk.

- [ ] **Replay the incident shape against the new code**

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder && .venv/bin/python -c "
import sys; sys.path.insert(0, 'scripts')
from watchlist_manager import _scan_health_verdict
from data_freshness import watchlist_staleness_reason
from analysis_service import _wants_full_universe

v = _scan_health_verdict(
    health={'universe': 3000, 'bars_covered': 1346, 'throttled': True},
    stats={'total_active': 220}, config={})
print('verdict :', v)
reason = 'last scan throttled (' + '; '.join(v['reasons']) + ')'
print('full?   :', _wants_full_universe(reason))
assert v['degraded'] is True
assert v['throttled'] is True
assert _wants_full_universe(reason) is False
print()
print('BEFORE: degraded=false, PM told nothing, 11.5 min spent on a 1-ticker fallback')
print('AFTER : degraded=true + throttled=true, PM told, fallback skipped, no retry storm')
"
```

Expected: `degraded` and `throttled` both True, `full?` False, and the before/after lines print.

- [ ] **Confirm the guard suite and full suite are green**

Run: `.venv/bin/python -m pytest tests/integration/ -v && .venv/bin/python -m pytest tests/ scripts/tests/`
Expected: integration all pass; full suite baseline + 15, zero failures.

## What this plan does NOT do

Stated so nobody assumes coverage that isn't here.

- **It does not make throttled scans fetch more data.** Coverage on a rate-limited day stays low; the change is that low coverage is now *declared* rather than hidden, and the wasted 11.5 min is reclaimed. If the goal is higher coverage under throttling, that is a separate piece of work (persistent cross-run bar cache, a paid data source, or moving the heavy scan off-peak) and should be planned separately.
- **It does not tune `SCAN_CONCURRENCY`.** That semaphore bounds *portfolios* stampeding Yahoo; `_MAX_INFLIGHT_DOWNLOADS` bounds *chunks* within one scan. They are different axes and this plan only adds the second.
- **It does not change the 60s `_DOWNLOAD_TIMEOUT`.** A shorter timeout produces zombies faster, not fewer. Concurrency bounding is the fix; retune the timeout only with evidence from a run made under Task 1.
- **It does not touch `execute_approved_actions` or any write path.** No trade-data behavior changes.
- **`YF_MAX_INFLIGHT` defaults to 2**, chosen because the observed clean stretch (chunks 1-6, 10:40-10:42) ran without overlap pressure while the degradation set in as abandoned threads accumulated. It is env-tunable specifically so the first post-fix run can be measured rather than argued about.

## Rollback

Each task is a single self-contained commit touching no runtime data files. `git revert <sha>` for the task in question. No migration, no state change, no config rewrite — `discovery.min_bar_coverage` and `YF_MAX_INFLIGHT` both have working defaults, so reverting needs no cleanup.
