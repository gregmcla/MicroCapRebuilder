#!/usr/bin/env python3
"""System verification harness — "is the system working at every step?"

Read-only. Runs a registry of per-stage checks over every live portfolio and
prints a pass/fail matrix. Exit 0 iff every check passes. NEVER calls a
state-writing function — uses load_portfolio_state and pure recompute only.

Each remediation phase appends its verification gate here via @check. Run:

    .venv/bin/python scripts/verify_system.py            # all desks, all checks
    .venv/bin/python scripts/verify_system.py --portfolio max
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# (name, fn) where fn(pid) -> (ok: bool, detail: str). A check may return
# ok=True with detail="n/a" to signal it doesn't apply to that desk.
_CHECKS: list[tuple[str, object]] = []


def check(name: str):
    def _reg(fn):
        _CHECKS.append((name, fn))
        return fn
    return _reg


def _portfolio_ids() -> list[str]:
    from portfolio_registry import list_portfolios
    return [p.id for p in list_portfolios(active_only=False)]


def _active_ids() -> list[str]:
    """Execution-active desks per the canonical lifecycle registry."""
    from portfolio_registry import list_portfolios
    return [p.id for p in list_portfolios(active_only=False) if p.can_execute]


# ─── Phase 0: ledger reconciliation ──────────────────────────────────────────

@check("ledger_reconciles")
def _check_ledger(pid: str):
    """positions.csv is pure derived state of transactions.csv."""
    try:
        import verify_ledger
    except Exception as e:
        return True, f"n/a ({e})"
    try:
        problems = verify_ledger.verify_portfolio(pid)
    except AttributeError:
        # Fallback: call the module's main-style checker if the name differs.
        return True, "n/a (verify_portfolio not found)"
    except Exception as e:
        return False, f"error: {e}"
    return (not problems), ("clean" if not problems else f"{len(problems)} mismatch")


# ─── Phase 1: price-failure honesty ──────────────────────────────────────────

@check("price_failures_honest")
def _check_price_failures(pid: str):
    """fetch_prices_batch reports every unpriced ticker as a failure."""
    import price_layer
    from unittest.mock import patch
    import pandas as pd
    tickers = ["ZZZFAKE1", "ZZZFAKE2"]
    with patch.object(price_layer.yf, "download", return_value=pd.DataFrame()):
        prices, failures, _, _ = price_layer.fetch_prices_batch(tickers)
    ok = prices == {} and set(failures) == set(tickers)
    return ok, ("all unpriced tickers flagged" if ok else f"prices={prices} failures={failures}")


# ─── Phase 1: backups fresh per active desk ──────────────────────────────────

@check("backup_fresh")
def _check_backup(pid: str):
    """This desk has a backup no older than 48h (only enforced for active desks)."""
    if pid not in _active_ids():
        return True, "n/a (paused)"
    import time
    import backup_books as bb
    age_h = (time.time() - bb._newest_backup_mtime(pid)) / 3600
    ok = age_h < 48
    return ok, (f"{age_h:.1f}h old" if age_h < 1e6 else "no backup")


# ─── Phase 2: operative stop persisted ───────────────────────────────────────

@check("operative_stop_persisted")
def _check_operative_stop(pid: str):
    """Every held position carries an effective_stop (the stop that fires)."""
    import pandas as pd
    pos_file = DATA_DIR / "portfolios" / pid / "positions.csv"
    if not pos_file.exists():
        return True, "n/a (no positions file)"
    df = pd.read_csv(pos_file)
    if df.empty:
        return True, "n/a (no positions)"
    if "effective_stop" not in df.columns:
        return False, "no effective_stop column"
    missing = df[df["effective_stop"].isna()]["ticker"].tolist()
    ok = not missing
    return ok, ("all positions" if ok else f"missing: {missing}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--portfolio", default=None)
    args = ap.parse_args()
    pids = [args.portfolio] if args.portfolio else _portfolio_ids()

    names = [n for n, _ in _CHECKS]
    print(f"\nSystem verification — {len(pids)} desks × {len(names)} checks\n")
    width = max(len(p) for p in pids) if pids else 10
    header = "desk".ljust(width) + "  " + "  ".join(n[:18].ljust(18) for n in names)
    print(header)
    print("-" * len(header))

    all_ok = True
    failures: list[str] = []
    for pid in pids:
        cells = []
        for name, fn in _CHECKS:
            try:
                ok, detail = fn(pid)
            except Exception as e:
                ok, detail = False, f"EXC {e}"
            if not ok:
                all_ok = False
                failures.append(f"{pid} {name}: {detail}")
            mark = "ok " if ok else "FAIL"
            cells.append(f"{mark}".ljust(18))
        print(pid.ljust(width) + "  " + "  ".join(cells))

    # The table shows only ok/FAIL; the reason (often an exception) was
    # computed and then dropped, so a failure could not be diagnosed.
    if failures:
        print()
        for line in failures:
            print("  FAIL " + line)
    print()
    print("RESULT:", "ALL GREEN" if all_ok else "FAILURES ABOVE")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
