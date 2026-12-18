#!/usr/bin/env python3
"""
Portfolio factory — hiring a PM, not filling out a config form.

The one guarded path for the full portfolio lifecycle (2026-07-06 redesign):

    interview_mandate()  the desk reads your mandate (the DNA — the single
                         most load-bearing input) and derives every config
                         parameter WITH its reasoning, plus a crisper
                         restatement of the mandate itself
    birth()              atomic creation: birth-certificate config (every
                         current safety rail ON, schema_version, lineage),
                         journal entry #1, registry entry, optional day-zero
                         (first scan only; no Analyze until the operator
                         starts one) — a failed birth
                         never leaves a half-born portfolio
    fork()               new desk from a parent: inherits the parent's
                         LEARNED factor weights (warm-starts the 10-trade
                         cold start) and a digest of its journal wisdom
    promote/pause/resume/retire()
                         lifecycle verbs, each journaled
    recapitalize()       deposits/withdrawals as LEDGER EVENTS, so return
                         math stays true when capital moves

API routes and the mcr CLI are thin shims over this module — same rule as
analysis_service: one path, every surface.
"""
import json
import re
import shutil
import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

_REPO_DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def data_dir() -> Path:
    """Resolved per call from `MCR_DATA_DIR`, never bound at import.

    The same `data/portfolios/` path system `portfolio_registry` resolves, just
    reached through a second module — and it has to move with it. With the
    registry following `MCR_DATA_DIR` while this stayed pinned to the repo root,
    a desk born under a test root would write its registry entry to the temp
    tree and its DIRECTORY to production: the integration suite was minting real
    `data/portfolios/_test_pipeline_fact_*/` desks and deleting them again on
    every run. Half-isolating is worse than not starting.

    With the variable absent this returns exactly the previous path.
    """
    return Path(os.environ.get("MCR_DATA_DIR") or _REPO_DATA_DIR)


def portfolios_dir() -> Path:
    """Desk-directory root. NOT created here — creation belongs to `_birth`."""
    return data_dir() / "portfolios"

# Creation defines the strategy — use the trade-decision tier (project rule:
# Opus for decisions that shape real money; local constant, not CLAUDE_MODEL).
_INTERVIEW_MODEL = "claude-opus-4-8"

from portfolio_config import (
    CONFIG_SCHEMA_VERSION, atomic_write_config, migrate_config_document,
)

SCHEMA_VERSION = CONFIG_SCHEMA_VERSION

# Leading underscore allowed (the integration suite's _test_pipeline_ ids);
# still no dots/slashes — ids build filesystem paths.
_ID_RE = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_-]{0,63}")


class FactoryError(ValueError):
    """User-facing factory failure (maps to HTTP 400)."""


def _validate_id(portfolio_id: str) -> str:
    if not _ID_RE.fullmatch(portfolio_id or ""):
        raise FactoryError(
            "id must be alphanumeric/dash/underscore, 1-64 chars"
        )
    return portfolio_id


def _config_path(portfolio_id: str) -> Path:
    return portfolios_dir() / portfolio_id / "config.json"


def _load_config(portfolio_id: str) -> dict:
    with open(_config_path(portfolio_id)) as f:
        return migrate_config_document(json.load(f))


def _save_config(portfolio_id: str, config: dict) -> None:
    atomic_write_config(_config_path(portfolio_id), config, migrate=True)


def _journal_enabled(portfolio_id: str) -> bool:
    """Read the per-desk journal switch without making lifecycle writes brittle."""
    try:
        return bool(_load_config(portfolio_id).get("journal_enabled", True))
    except Exception as exc:
        print(f"[factory] journal policy unavailable; preserving default behavior: {exc}")
        return True


# ── the interview ─────────────────────────────────────────────────────────────

_INTERVIEW_PROMPT = """You are the chief operating officer of an AI-run trading desk, \
onboarding a new portfolio manager. The human wrote a MANDATE (freeform — respect its \
spirit; vague mandates are allowed and often outperform over-specified ones). Your job:

1. Restate the mandate crisply as refined_dna (keep the author's voice and intent; \
tighten, don't sanitize — this text is handed verbatim to the PM before every trading \
decision).
2. Derive the operating parameters a real desk would set for this mandate, each WITH a \
one-sentence reason grounded in the mandate's own words.

Starting capital: ${starting_capital:,.0f}

Return ONLY strict JSON (no markdown fences):
{{
  "refined_dna": "...",
  "name": "short display name (2-4 words)",
  "id_suggestion": "kebab-case-id",
  "universe": "microcap|smallcap|midcap|largecap|allcap",
  "universe_why": "...",
  "params": {{
    "stop_loss_pct": {{"value": 15.0, "why": "..."}},
    "risk_per_trade_pct": {{"value": 2.0, "why": "target allocation percentage; not loss-at-stop"}},
    "max_loss_at_stop_pct": {{"value": 0.5, "why": "maximum portfolio loss if the stop fills"}},
    "max_position_pct": {{"value": 20.0, "why": "..."}},
    "max_positions": {{"value": 12, "why": "..."}}
  }},
  "screener": {{"sectors": [], "industries": [], "market_cap_min": 50000000,
               "market_cap_max": 2000000000, "why": "..."}},
  "curated_tickers": [{{"ticker": "XYZ", "sector": "...", "rationale": "..."}}],
  "watchlist_note": "one sentence on what the discovery scan should favor"
}}

curated_tickers: 5-15 plausible creation seeds for the day-zero SCAN UNIVERSE.
They receive no special score and do not bypass live listing, liquidity, price,
metadata, or mandate filters; some or all may be absent from the resulting watchlist.
Only include names you are confident currently exist and trade.

screener.sectors and screener.industries search Yahoo Finance's screener, which knows
ONLY the names below and returns nothing for any other name. Copy names exactly as
written here; never invent, shorten, or rename one (no "Financials", no "Logistics").
Each industry belongs to the sector it is listed under. If the mandate wants a kind of
company that no listed industry covers, leave it out of the screener and name such
companies in curated_tickers instead.

YAHOO SECTORS AND THEIR INDUSTRIES:
{yahoo_list}"""


def _interview_system_prompt(starting_capital: float) -> str:
    import yahoo_taxonomy
    try:
        yahoo_list = yahoo_taxonomy.prompt_list()
    except yahoo_taxonomy.TaxonomyUnavailable as exc:
        raise FactoryError(f"Yahoo's sector and industry list is unavailable: {exc}") from exc
    return _INTERVIEW_PROMPT.format(starting_capital=starting_capital, yahoo_list=yahoo_list)


def resolve_interview_screener(interview: dict) -> Optional[dict]:
    """Rewrite the interview's screener names as Yahoo's names, in place.

    Translated names are stored as Yahoo's. Names that match nothing stay in
    the list as written (the screen leaves them out and the desk's Watchlist
    shows them) and are reported under `screener_names`, so the operator sees
    every one: never silently dropped, never silently kept. A family name
    ("Software") is stored as all its Yahoo industries. Returns the report
    ``{"translated", "unmatched", "sector_added"}`` (see
    `yahoo_taxonomy.resolve_names`), or None when there is no screener block.
    The stored sectors are the desk's own; the screen adds the sector of an
    industry the desk did not list, as `sector_added` says.
    """
    scr = interview.get("screener")
    if not isinstance(scr, dict):
        return None
    import yahoo_taxonomy
    try:
        sectors, industries, report = yahoo_taxonomy.rewrite_names(
            [str(s) for s in scr.get("sectors") or []], [str(i) for i in scr.get("industries") or []])
    except yahoo_taxonomy.TaxonomyUnavailable as exc:
        raise FactoryError(f"Yahoo's sector and industry list is unavailable: {exc}") from exc
    scr["sectors"], scr["industries"] = sectors, industries
    interview["screener_names"] = report
    return report


def interview_mandate(mandate: str, starting_capital: float) -> dict:
    """One Opus call: mandate → derived config with per-parameter reasoning."""
    if not (mandate or "").strip():
        raise FactoryError("mandate is empty — the mandate is the product; write one")
    import os
    import anthropic
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        from strategy_generator import get_api_key
        api_key = get_api_key()
    if not api_key:
        raise FactoryError("Anthropic API key not configured")

    client = anthropic.Anthropic(api_key=api_key, timeout=120.0)
    response = client.messages.create(
        model=_INTERVIEW_MODEL,
        max_tokens=4096,
        system=_interview_system_prompt(starting_capital),
        messages=[{"role": "user", "content": f"MANDATE:\n{mandate}"}],
    )
    if getattr(response, "stop_reason", "") == "max_tokens":
        raise FactoryError("interview truncated — retry")

    from strategy_generator import _clean_json_response
    try:
        data = json.loads(_clean_json_response(response.content[0].text))
    except (json.JSONDecodeError, IndexError) as e:
        raise FactoryError(f"interview returned unparseable JSON: {e}")

    from portfolio_registry import UNIVERSE_PRESETS
    if data.get("universe") not in UNIVERSE_PRESETS:
        data["universe"] = "allcap"
    data.setdefault("params", {})
    data.setdefault("curated_tickers", [])
    data["mandate_original"] = mandate
    resolve_interview_screener(data)
    return data


# ── birth ─────────────────────────────────────────────────────────────────────

def _param(interview: dict, key: str, default: float) -> float:
    try:
        return float(interview["params"][key]["value"])
    except Exception:
        return default


def _reasoning_digest(interview: dict) -> dict:
    """Flatten {param: why} for the birth certificate."""
    out = {}
    for k, v in (interview.get("params") or {}).items():
        if isinstance(v, dict) and v.get("why"):
            out[k] = str(v["why"])
    if interview.get("universe_why"):
        out["universe"] = str(interview["universe_why"])
    scr = interview.get("screener") or {}
    if isinstance(scr, dict) and scr.get("why"):
        out["screener"] = str(scr["why"])
    return out


def birth(
    portfolio_id: str,
    starting_capital: float,
    mandate: str = "",
    interview: Optional[dict] = None,
    name: Optional[str] = None,
    incubate: bool = False,
    fork_from: Optional[str] = None,
    run_day_zero: bool = True,
    ai_model: Optional[str] = None,
) -> dict:
    """Create a portfolio atomically. Returns {meta, day_zero} summary.

    Either pass a completed `interview` (possibly user-edited) or a raw
    `mandate` (we run the interview here). On ANY failure the directory and
    registry entry are removed — no half-born portfolios.
    """
    _validate_id(portfolio_id)
    if starting_capital <= 0:
        raise FactoryError("starting_capital must be positive")
    model_keys: dict = {}
    if ai_model:
        from pm_models import model_config
        try:
            model_keys = model_config(ai_model)
        except ValueError as exc:
            raise FactoryError(str(exc)) from exc
    pdir = portfolios_dir() / portfolio_id
    if pdir.exists():
        raise FactoryError(f"portfolio '{portfolio_id}' already exists")

    from portfolio_registry import (
        create_portfolio, load_registry, save_registry,
    )

    parent_config = None
    if fork_from:
        if not _config_path(fork_from).exists():
            raise FactoryError(f"fork parent '{fork_from}' not found")
        parent_config = _load_config(fork_from)
        if not mandate and not interview:
            mandate = parent_config.get("strategy_dna") or ""

    if interview is None:
        interview = interview_mandate(mandate, starting_capital)
    refined_dna = str(interview.get("refined_dna") or mandate or "").strip()
    if not refined_dna:
        raise FactoryError("no DNA — provide a mandate or an interview with refined_dna")
    display_name = name or str(interview.get("name") or portfolio_id)
    universe = str(interview.get("universe") or "allcap")
    # An interview passed in may have been edited after it was resolved.
    screener_names = resolve_interview_screener(interview)

    created_registry_entry = False
    try:
        # 1) Base creation through the existing preset plumbing — always
        # ai_driven (the mechanical path is dead code; no new corpses).
        ai_config = {
            "strategy_name": display_name,
            "curated_tickers": interview.get("curated_tickers") or [],
        }
        scr = interview.get("screener") or {}
        if isinstance(scr, dict) and (scr.get("sectors") or scr.get("industries")):
            ai_config["screener"] = {
                "enabled": True,
                "sectors": [str(s) for s in scr.get("sectors") or []],
                "industries": [str(i) for i in scr.get("industries") or []],
                "market_cap_min": int(scr.get("market_cap_min") or 50_000_000),
                "market_cap_max": int(scr.get("market_cap_max") or 20_000_000_000),
                "region": "us",
            }
        create_portfolio(
            portfolio_id=portfolio_id,
            name=display_name,
            universe=universe,
            starting_capital=starting_capital,
            ai_config=ai_config,
            ai_driven=True,
            strategy_dna=refined_dna,
            initial_status="incubating" if incubate else "active",
        )
        created_registry_entry = True
        _write_empty_books(portfolio_id)

        # 2) Birth certificate + interview-derived rails on top.
        config = _load_config(portfolio_id)
        config["schema_version"] = SCHEMA_VERSION
        config["created_at"] = datetime.now().isoformat(timespec="seconds")
        # No choice keeps the allocator's default model (no ai_model key).
        config.update(model_keys)
        config["default_stop_loss_pct"] = _param(
            interview, "stop_loss_pct", float(config.get("default_stop_loss_pct", 15.0)))
        config["risk_per_trade_pct"] = _param(
            interview, "risk_per_trade_pct", float(config.get("risk_per_trade_pct", 2.0)))
        config["risk_per_trade_basis"] = "target_allocation_pct"
        _explicit_loss_limit = "max_loss_at_stop_pct" in (interview.get("params") or {})
        config["max_loss_at_stop_pct"] = _param(
            interview, "max_loss_at_stop_pct",
            config["risk_per_trade_pct"] * config["default_stop_loss_pct"] / 100.0,
        )
        config["max_loss_at_stop_source"] = (
            "explicit" if _explicit_loss_limit
            else "derived_legacy_allocation_x_stop"
        )
        config["max_position_pct"] = _param(
            interview, "max_position_pct", float(config.get("max_position_pct", 20.0)))
        config["max_positions"] = int(_param(interview, "max_positions",
                                             float(config.get("max_positions", 12))))
        config["enforce_max_positions"] = True  # every new book gets the rail
        config.setdefault("constraint_enforcement", {})["max_positions"] = "hard"
        # New desks scan their FULL universe daily. The 3-day rotation is a
        # fossil of the scan-timeout era (pre-2026-06-26 overhaul); it slices
        # the universe and makes the score-store recency filter churn the
        # watchlist by rotation slot instead of merit. Existing portfolios
        # keep their configured behavior (opt-in at creation, per house rule).
        config.setdefault("universe", {}).setdefault("tiers", {}).setdefault(
            "extended", {})["scan_frequency"] = "daily"
        # New desks judge their candidates against the DNA from birth (Greg,
        # 2026-12-18): the mandate gate enforces. A fork gets its own block
        # and none of its parent's verdicts (desks stay separate).
        from mandate_gate import DEFAULTS as _MANDATE_DEFAULTS
        config["mandate_gate"] = dict(_MANDATE_DEFAULTS, mode="enforce")
        config["birth"] = {
            "mandate_original": interview.get("mandate_original") or mandate,
            "reasoning": _reasoning_digest(interview),
            "lineage": fork_from,
            "interview_model": _INTERVIEW_MODEL,
        }
        if screener_names is not None:
            config["birth"]["screener_names"] = screener_names

        # 3) Fork inheritance: the parent's LEARNED weights, not the defaults.
        inherited_note = ""
        if parent_config is not None:
            parent_weights = ((parent_config.get("scoring") or {}).get("default_weights"))
            if isinstance(parent_weights, dict) and parent_weights:
                config.setdefault("scoring", {})["default_weights"] = dict(parent_weights)
                inherited_note = (
                    f"\n\nInherited from {fork_from}: learned factor weights "
                    f"{json.dumps(parent_weights)}"
                )
        _save_config(portfolio_id, config)

        # The desk's first DNA version, so the history starts at birth. A
        # history failure must not abort an otherwise valid atomic birth.
        try:
            import dna_history
            dna_history.record_birth(
                _config_path(portfolio_id), _load_config(portfolio_id),
                source="forked" if fork_from else "created", parent_id=fork_from)
        except Exception as he:
            print(f"[factory] DNA history not recorded for {portfolio_id} (non-fatal): {he}")

        # 4) Journal entry #1 — mandate received.
        try:
            from portfolio_journal import write_journal, read_journal
            entry = (
                f"[{datetime.now().date().isoformat()}] MANDATE RECEIVED — desk opened"
                f"{' (incubating: analyze-only until promoted)' if incubate else ''}.\n"
                f"My mandate: {refined_dna}"
            )
            if fork_from:
                parent_journal = read_journal(fork_from) or ""
                if parent_journal.strip():
                    entry += (
                        f"\n\nWisdom inherited from {fork_from} (parent journal tail):\n"
                        + parent_journal.strip()[-1500:]
                    )
            entry += inherited_note
            write_journal(portfolio_id, entry, source="factory")
        except Exception as je:
            print(f"[factory] journal seed failed (non-fatal): {je}")

    except Exception:
        # No half-born portfolios: remove everything this birth created.
        shutil.rmtree(pdir, ignore_errors=True)
        if created_registry_entry:
            try:
                registry = load_registry(strict=True)
                registry.get("portfolios", {}).pop(portfolio_id, None)
                if registry.get("default_portfolio") == portfolio_id:
                    registry["default_portfolio"] = next(
                        iter(registry.get("portfolios", {})), None)
                save_registry(registry)
            except Exception as cleanup_exc:
                print(f"[factory] registry cleanup failed: {cleanup_exc}")
        raise

    day_zero_result = None
    if run_day_zero:
        day_zero_result = day_zero(portfolio_id)

    return {
        "id": portfolio_id,
        "name": display_name,
        "universe": universe,
        "status": "incubating" if incubate else "active",
        "lineage": fork_from,
        "refined_dna": refined_dna,
        "reasoning": _reasoning_digest(interview),
        "screener_names": screener_names,
        "day_zero": day_zero_result,
    }


def _write_empty_books(portfolio_id: str) -> None:
    """Header-only positions and transaction ledger, so a desk exists as a
    complete book before its first fill. hosted_startup refuses an active
    desk without transactions.csv; on 2026-10-29 an unfilled new desk failed
    the v29 deploy and kept the v28 rollback from starting."""
    from schema import POSITION_COLUMNS, TRANSACTION_COLUMNS
    from portfolio_lock import portfolio_lock

    base = portfolios_dir() / portfolio_id
    with portfolio_lock(portfolio_id):
        for name, columns in (("positions.csv", POSITION_COLUMNS),
                              ("transactions.csv", TRANSACTION_COLUMNS)):
            path = base / name
            if path.exists():
                continue
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(",".join(columns) + "\n")
            tmp.replace(path)


def day_zero(portfolio_id: str) -> dict:
    """First scan only: a live watchlist exists before dollar #1 moves. No
    Analyze runs — a new desk has no PM run, journal note or pending proposal
    until the operator starts one. Failures are reported, never fatal — the
    portfolio is already validly born.

    A desk whose mandate gate enforces scans first (scores everything and
    fills missing company facts), then runs the full judging pass, then
    rebuilds the board from the verdicts without scanning again. If the pass
    fails the desk is still born with an empty board; the Mandate panel's
    "Run a full pass" is the retry. An empty board is honest; a board of
    unjudged names is not.
    """
    out = {"scan": None}
    try:
        from watchlist_manager import update_watchlist
        import mandate_gate
        try:
            enforcing = mandate_gate.gate_config(_load_config(portfolio_id))["mode"] == "enforce"
        except (OSError, ValueError) as ce:  # no readable config: scan exactly as before
            print(f"[factory] day zero reads no config for {portfolio_id}: {ce}")
            enforcing = False
        # First look is always the FULL universe — never a rotation slice.
        if enforcing:
            stats = update_watchlist(run_discovery=True, portfolio_id=portfolio_id,
                                     full_universe=True, mandate_judge=False) or {}
        else:
            stats = update_watchlist(run_discovery=True, portfolio_id=portfolio_id,
                                     full_universe=True) or {}
        if enforcing:
            pass_doc = mandate_gate.run_full_pass(portfolio_id)
            built = None
            if pass_doc.get("status") == "complete":
                built = update_watchlist(run_discovery=False, portfolio_id=portfolio_id,
                                         mandate_judge=False) or {}
                try:
                    import scan_health
                    scan_health.finish(portfolio_id, config=_load_config(portfolio_id),
                                       board_after=built.get("total_active"), force_rebuild=True,
                                       mandate=built.get("mandate"))
                except Exception as he:
                    print(f"[factory] day-zero health write failed for {portfolio_id} (non-fatal): {he}")
            out["mandate"] = {"pass": pass_doc,
                              "board": (built or stats).get("total_active")}
            if built is not None:
                stats = {**stats, "total_active": built.get("total_active")}
        _seed_path = portfolios_dir() / portfolio_id / "curated_universe.json"
        _seeds: set[str] = set()
        if _seed_path.exists():
            _curated = json.loads(_seed_path.read_text())
            _seeds = {
                str(t).upper()
                for section in _curated.values() if isinstance(section, dict)
                for tier in ("tier_1_core", "tier_2_extended")
                for t in section.get(tier, [])
            }
        _active: set[str] = set()
        _watchlist_path = portfolios_dir() / portfolio_id / "watchlist.jsonl"
        if _watchlist_path.exists():
            for _line in _watchlist_path.read_text().splitlines():
                try:
                    _row = json.loads(_line)
                except ValueError:
                    continue
                if _row.get("status") == "ACTIVE" and _row.get("ticker"):
                    _active.add(str(_row["ticker"]).upper())
        out["scan"] = {
            "discovered": stats.get("discovered"),
            "active": stats.get("total_active"),
            "creation_seeds": len(_seeds),
            "creation_seeds_survived": len(_seeds & _active),
            "surviving_seed_tickers": sorted(_seeds & _active),
        }
    except Exception as e:
        out["scan"] = {"error": str(e)[:200]}
    return out


def fork(
    parent_id: str,
    portfolio_id: str,
    starting_capital: float,
    mandate_tweak: str = "",
    incubate: bool = True,
    run_day_zero: bool = True,
) -> dict:
    """New desk from a parent. Forks default to incubation — audition first."""
    if not _config_path(parent_id).exists():
        raise FactoryError(f"fork parent '{parent_id}' not found")
    parent_config = _load_config(parent_id)
    parent_dna = parent_config.get("strategy_dna") or ""
    mandate = parent_dna
    if mandate_tweak.strip():
        mandate = f"{parent_dna}\n\nAMENDMENT for this fork: {mandate_tweak.strip()}"

    # A fork inherits the parent's rails VERBATIM — no re-interview. The
    # parent's config is the interview, already battle-tested; only the
    # mandate amendment changes what the child PM reads.
    from portfolio_registry import get_portfolio_meta
    parent_meta = get_portfolio_meta(parent_id)
    interview = {
        "refined_dna": mandate,
        "name": f"{parent_meta.name} Fork",
        "universe": parent_meta.universe,
        "universe_why": f"inherited from {parent_id}",
        "params": {
            "stop_loss_pct": {"value": float(parent_config.get("default_stop_loss_pct", 15.0)),
                              "why": f"inherited from {parent_id}"},
            "risk_per_trade_pct": {"value": float(parent_config.get("risk_per_trade_pct", 2.0)),
                                   "why": f"inherited from {parent_id}"},
            "max_loss_at_stop_pct": {"value": float(parent_config["max_loss_at_stop_pct"]),
                                      "why": f"inherited from {parent_id}"},
            "max_position_pct": {"value": float(parent_config.get("max_position_pct", 20.0)),
                                 "why": f"inherited from {parent_id}"},
            "max_positions": {"value": int(parent_config.get("max_positions") or 12),
                              "why": f"inherited from {parent_id}"},
        },
        "curated_tickers": [],
        "mandate_original": mandate,
    }
    return birth(
        portfolio_id=portfolio_id,
        starting_capital=starting_capital,
        mandate=mandate,
        interview=interview,
        incubate=incubate,
        fork_from=parent_id,
        run_day_zero=run_day_zero,
    )


# ── lifecycle verbs ───────────────────────────────────────────────────────────

def get_status(portfolio_id: str) -> str:
    from portfolio_registry import RegistryError, get_portfolio_status
    try:
        return get_portfolio_status(portfolio_id)
    except RegistryError as exc:
        raise FactoryError(str(exc)) from exc


def set_status(portfolio_id: str, status: str, journal: bool = True) -> dict:
    """Change the canonical registry status and journal the transition."""
    from portfolio_registry import RegistryError, set_portfolio_status
    try:
        previous, _meta = set_portfolio_status(portfolio_id, status)
    except RegistryError as exc:
        raise FactoryError(str(exc)) from exc

    if journal and _journal_enabled(portfolio_id) and previous != status:
        try:
            from portfolio_journal import append_factory_entry
            if status == "active" and previous == "incubating":
                line = "PROMOTED TO ACTIVE — proposals now reach execution."
            elif status == "active" and previous == "paused":
                line = ("DESK RESUMED — returned to scan/analyze rotation; "
                        "canonical execution enabled.")
            else:
                line = {
                    "active": "MOVED TO ACTIVE — proposals now reach execution.",
                    "incubating": "MOVED TO INCUBATION — analyze-only until promoted.",
                    "paused": "DESK PAUSED — removed from scan/analyze rotation; canonical execution disabled.",
                    "retired": "DESK RETIRED — removed from rotation; canonical execution disabled.",
                }[status]
            append_factory_entry(
                portfolio_id,
                f"[{datetime.now().date().isoformat()}] {line}",
                source="factory",
            )
        except Exception as je:
            print(f"[factory] lifecycle journal failed (non-fatal): {je}")
    return {"id": portfolio_id, "status": status, "previous": previous}


def promote(portfolio_id: str) -> dict:
    if get_status(portfolio_id) != "incubating":
        raise FactoryError("only an incubating portfolio can be promoted")
    return set_status(portfolio_id, "active")


def pause(portfolio_id: str) -> dict:
    if get_status(portfolio_id) != "active":
        raise FactoryError("only an active portfolio can be paused")
    return set_status(portfolio_id, "paused")


def resume(portfolio_id: str) -> dict:
    if get_status(portfolio_id) != "paused":
        raise FactoryError("only a paused portfolio can be resumed")
    return set_status(portfolio_id, "active")


def retire(portfolio_id: str) -> dict:
    if get_status(portfolio_id) == "retired":
        raise FactoryError("portfolio is already retired")
    return set_status(portfolio_id, "retired")


def delete(portfolio_id: str) -> dict:
    """Permanently remove a paused or retired desk: registry entry, then files.

    There is no undo. A live desk must be paused first, and a desk with an
    analysis or execution claim in flight is refused. The registry entry goes
    before the directory: a registered desk without its books stops
    hosted_startup (the 2026-10-29 outage), an unregistered folder does not.
    """
    status = get_status(portfolio_id)
    if status not in ("paused", "retired"):
        raise FactoryError(f"cannot delete a {status} portfolio; pause it first")
    pdir = portfolios_dir() / portfolio_id
    from portfolio_lock import portfolio_lock
    from portfolio_registry import RegistryError, remove_portfolio_record

    with portfolio_lock(portfolio_id):
        claims = sorted(p.name for pattern in (".executing*", ".analyzing*")
                        for p in pdir.glob(pattern))
        if claims:
            raise FactoryError(
                f"cannot delete while a run is in flight ({', '.join(claims)})"
            )
        try:
            meta = remove_portfolio_record(portfolio_id)
        except RegistryError as exc:
            raise FactoryError(str(exc)) from exc
    # Out of the registry, nothing schedules or loads this desk; move the
    # folder aside in one step, then remove it.
    if pdir.exists():
        doomed = pdir.with_name(f".deleted-{portfolio_id}-{uuid.uuid4().hex[:8]}")
        pdir.rename(doomed)
        shutil.rmtree(doomed)
    # Per-desk files kept outside the desk folder.
    for sidecar in (data_dir() / "pipeline_status" / f"{portfolio_id}.json",
                    data_dir() / "shared_scan_cache" / f"{portfolio_id}.json"):
        sidecar.unlink(missing_ok=True)
    return {"id": portfolio_id, "name": meta.name, "previous": status, "deleted": True}


# ── recapitalize: deposits/withdrawals as ledger events ───────────────────────

def recapitalize(portfolio_id: str, amount: float, note: str = "") -> dict:
    """Record a DEPOSIT (amount > 0) or WITHDRAW (amount < 0) in the ledger.

    Capital moves are transactions, not config edits — cash, equity, and the
    return denominators all derive from the ledger, so the books stay true.
    """
    if not amount or amount == 0:
        raise FactoryError("amount must be nonzero (positive=deposit, negative=withdraw)")
    if not _config_path(portfolio_id).exists():
        raise FactoryError(f"portfolio '{portfolio_id}' not found")
    from portfolio_registry import RegistryError, get_portfolio_meta
    try:
        lifecycle = get_portfolio_meta(portfolio_id)
    except RegistryError as exc:
        raise FactoryError(str(exc)) from exc
    if not lifecycle.in_rotation:
        raise FactoryError(
            f"cannot recapitalize a {lifecycle.status} portfolio; resume it first"
        )

    import pandas as pd
    from pandas_compat import concat_rows
    from schema import TRANSACTION_COLUMNS, Action
    from portfolio_lock import portfolio_lock
    from portfolio_state import load_portfolio_state

    action = Action.DEPOSIT if amount > 0 else Action.WITHDRAW
    with portfolio_lock(portfolio_id):
        state = load_portfolio_state(fetch_prices=False, portfolio_id=portfolio_id)
        if amount < 0 and abs(amount) > state.cash + 1e-6:
            raise FactoryError(
                f"cannot withdraw ${abs(amount):,.2f} — only ${state.cash:,.2f} cash available"
            )
        tx_file = portfolios_dir() / portfolio_id / "transactions.csv"
        row = {c: "" for c in TRANSACTION_COLUMNS}
        row.update({
            "transaction_id": uuid.uuid4().hex[:8],
            "date": datetime.now().isoformat(timespec="seconds"),
            "ticker": "CASH",
            "action": action,
            "shares": 0,
            "price": 0,
            "total_value": abs(float(amount)),
            "reason": note or "RECAPITALIZE",
        })
        if tx_file.exists():
            df = pd.read_csv(tx_file)
            df = concat_rows([df, pd.DataFrame([row])])
        else:
            df = pd.DataFrame([row], columns=TRANSACTION_COLUMNS)
        tmp = tx_file.with_name(tx_file.name + ".tmp")
        df.to_csv(tmp, index=False)
        tmp.replace(tx_file)

    if _journal_enabled(portfolio_id):
        try:
            from portfolio_journal import append_factory_entry
            verb = "DEPOSIT" if amount > 0 else "WITHDRAWAL"
            append_factory_entry(
                portfolio_id,
                f"[{datetime.now().date().isoformat()}] {verb} ${abs(amount):,.2f}"
                + (f" — {note}" if note else ""),
                source="factory",
            )
        except Exception as je:
            print(f"[factory] recapitalize journal failed (non-fatal): {je}")

    state = load_portfolio_state(fetch_prices=False, portfolio_id=portfolio_id)
    return {"id": portfolio_id, "action": action, "amount": abs(float(amount)),
            "cash": round(state.cash, 2)}
