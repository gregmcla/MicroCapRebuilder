"""Governed observation-hypothesis generator.

After every execute that produced trades, Opus reviews:
  - the portfolio's current observations.json
  - the global shared_observations.json
  - this cycle's recent trades, both per-trade and clustered by dominant entry factor

…and emits curation proposals.  New or revised claims enter SHADOW state.  A
reflection may request retirement, but it cannot delete, transition, validate,
or promote any record.  Only explicitly promoted observations can influence an
analysis prompt.

Cross-portfolio transfer is disabled by default.  Shared observations need an
explicit same-DNA target and PROMOTED state before prompt use.

Fails soft: any API / parse / IO error swallowed with a log line so execute
never breaks because of reflection.
"""
import json
import os
import re
import uuid
import fcntl
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from ai_review import get_ai_client
from learning_state import (
    operator_approval_is_valid,
    LearningState,
    _atomic_write_json,
    _learning_lock,
    dna_fingerprint,
    observation_is_live,
    observation_state,
    utc_now,
)
_REFLECTION_MODEL = "claude-sonnet-4-6"

MAX_OBSERVATIONS_PER_PORTFOLIO = 25
MAX_SHARED_OBSERVATIONS = 30
OBSERVATIONS_IN_PROMPT = 10
SHARED_IN_PROMPT = 5
MIN_SAMPLE_FOR_NEW = 3
MAX_EVIDENCE_TICKERS = 10
MAX_TOKENS = 1500
TIMEOUT_SECONDS = 60.0


def _data_dir() -> Path:
    return Path(os.environ.get("MCR_DATA_DIR") or (Path(__file__).parent.parent / "data"))


def _obs_file(portfolio_id: str) -> Path:
    return _data_dir() / "portfolios" / portfolio_id / "observations.json"


def _shared_file() -> Path:
    return _data_dir() / "shared_observations.json"


@contextmanager
def _shared_lock():
    lock_path = _data_dir() / "shared_observations.json.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _read_json_file(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text())
    except (json.JSONDecodeError, OSError) as e:
        print(f"  [reflection] Could not read {path}: {e}")
        return default


def read_observations(portfolio_id: str) -> List[Dict[str, Any]]:
    data = _read_json_file(_obs_file(portfolio_id), {"observations": []})
    return list(data.get("observations") or [])


def _write_observations_unlocked(
    portfolio_id: str,
    observations: List[Dict[str, Any]],
) -> None:
    f = _obs_file(portfolio_id)
    f.parent.mkdir(parents=True, exist_ok=True)
    existing = _read_json_file(f, {"cycle_count": 0})
    payload = {
        "updated": utc_now(),
        "cycle_count": int(existing.get("cycle_count") or 0) + 1,
        "observations": observations,
    }
    _atomic_write_json(f, payload)


def write_observations(portfolio_id: str, observations: List[Dict[str, Any]]) -> None:
    """Replace observations atomically under the desk's learning lock."""
    with _learning_lock(portfolio_id):
        _write_observations_unlocked(portfolio_id, observations)


def read_shared_observations() -> List[Dict[str, Any]]:
    data = _read_json_file(_shared_file(), {"observations": []})
    return list(data.get("observations") or [])


def write_shared_observations(observations: List[Dict[str, Any]]) -> None:
    f = _shared_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated": utc_now(),
        "observations": observations,
    }
    _atomic_write_json(f, payload)


_TRENDS = ("UP", "DOWN")
# Legacy 3-way tags read under the Trend view (regime.pm_view: trend_weather):
# BULL is an up trend and BEAR a down one. SIDEWAYS mixed uptrend pullbacks with
# downtrend rallies (about half each, 2026-11 regime review), so it matches either.
_TREND_OF_LABEL = {"BULL": "UP", "BEAR": "DOWN"}


def regime_tag_matches(tag: Optional[str], current: Optional[str]) -> bool:
    """Whether a lesson tagged ``tag`` applies under ``current`` (None: everything does)."""
    if current is None or tag in (current, "ALL"):
        return True
    if current in _TRENDS:
        return _TREND_OF_LABEL.get(tag) == current or tag == "SIDEWAYS"
    return _TREND_OF_LABEL.get(current) == tag


def format_observations_block(observations: List[Dict[str, Any]], regime: Optional[str],
                              shared: Optional[List[Dict[str, Any]]] = None,
                              *, target_dna_id: Optional[str] = None,
                              allow_cross_dna: bool = False) -> str:
    """Render observations for the prompt.

    Audit 4.4: the old code filtered to the current regime (+ ALL), but every
    observation on every desk is tagged BULL, so a SIDEWAYS tape dropped ALL of
    them — including max's ledger-grounded rules, on the exact days around the
    APPF incident when the model was described as "overriding its own rules" it
    could not actually see. LEDGER-GROUNDED observations are empirical rules
    from the desk's own trades and apply across regimes, so they are always
    shown (tagged with their origin regime when it differs). Model-asserted
    observations stay regime-gated to avoid cross-regime noise.

    ``regime=None`` means the desk has the regime switched off: nothing is
    gated on the label and the block doesn't mention it. ``regime`` UP or DOWN
    is the Trend view's filter (``regime_tag_matches``); UNKNOWN shows only
    ALL-tagged and ledger-grounded lessons.
    """
    def _regime_ok(o):
        return regime_tag_matches(o.get("regime"), regime)

    def _is_ledger(o):
        return o.get("stats_source") == "ledger"

    def _operator_approved(o):
        return operator_approval_is_valid(o, target_dna_id=target_dna_id)

    # State is fail-closed: legacy records with no state are QUARANTINED.  New
    # reflection output is SHADOW.  Neither reaches a PM prompt.
    matches = [
        o for o in observations
        if _operator_approved(o) or (
            observation_is_live(
                o,
                target_dna_id=target_dna_id,
                allow_cross_dna=False,
            )
            and (_regime_ok(o) or _is_ledger(o))
        )
    ]
    # Prioritize ledger-grounded, then sample size — so grounded rules are never
    # crowded out of the prompt by the OBSERVATIONS_IN_PROMPT cap.
    matches.sort(key=lambda o: (_operator_approved(o), _is_ledger(o), o.get("sample_size") or 0),
                 reverse=True)
    take = matches[:OBSERVATIONS_IN_PROMPT]
    if not take and not shared:
        return ""
    lines = []
    # Honesty tag: stats recomputed from the ledger are silent; anything else
    # (pre-grounding legacy observations) is flagged so the PM never mistakes
    # a model-asserted number for an audited one.
    def _verified(o: Dict[str, Any]) -> str:
        return "" if o.get("stats_source") == "ledger" else ", UNVERIFIED"

    if take:
        _current = (f"current trend {regime}" if regime in _TRENDS else f"current regime {regime}")
        lines.append("\nOBSERVATIONS FROM YOUR OWN HISTORY:" if regime is None else
                     f"\nOBSERVATIONS FROM YOUR OWN HISTORY ({_current} + ALL + ledger-grounded rules from any regime):")
        for o in take:
            _origin = o.get("regime")
            _approved_note = ", approved by your operator" if _operator_approved(o) else ""
            _regime_note = (f", from {_origin}"
                            if regime is not None and _origin and _origin not in (regime, "ALL") else "")
            lines.append(
                f"  [{o['id']}] (n={o.get('sample_size',0)}, win={o.get('win_rate',0):.0%}{_verified(o)}{_approved_note}{_regime_note}) "
                f"{o.get('claim','')}"
            )
    if shared:
        s_matches = [
            o for o in shared
            if _regime_ok(o)
            and observation_is_live(
                o,
                target_dna_id=target_dna_id,
                allow_cross_dna=allow_cross_dna,
            )
        ]
        s_matches.sort(key=lambda o: -(o.get("sample_size") or 0))
        s_take = s_matches[:SHARED_IN_PROMPT]
        if s_take:
            lines.append("\nCROSS-PORTFOLIO OBSERVATIONS (pooled from other portfolios' evidence):")
            for o in s_take:
                src = ", ".join(o.get("portfolios", [])) or "?"
                lines.append(
                    f"  [{o['id']}] (n={o.get('sample_size',0)}, win={o.get('win_rate',0):.0%}{_verified(o)}, from: {src}) "
                    f"{o.get('claim','')}"
                )
    if not lines:
        return ""
    lines.append("Weigh these as evidence — not as commandments. Apply when relevant.")
    return "\n".join(lines) + "\n"


def build_reflection_prompt(portfolio_id: str, regime: str,
                            portfolio_observations: List[Dict[str, Any]],
                            shared_observations: List[Dict[str, Any]],
                            clustered_history: str,
                            per_trade_history: str) -> str:
    # Storage is append-only audit history; model context is deliberately not.
    # Prefer currently promoted records, then the newest review candidates.
    def _review_slice(records: List[Dict[str, Any]], limit: int) -> list[dict]:
        return sorted(
            records,
            key=lambda item: (
                observation_state(item) is LearningState.PROMOTED,
                str(item.get("last_updated") or item.get("updated_at")
                    or item.get("first_seen") or ""),
            ),
            reverse=True,
        )[:limit]

    portfolio_observations = _review_slice(
        portfolio_observations,
        MAX_OBSERVATIONS_PER_PORTFOLIO,
    )
    shared_observations = _review_slice(shared_observations, MAX_SHARED_OBSERVATIONS)
    obs_lines = "\n".join(
        f"  [{o['id']}] state={observation_state(o).value} regime={o.get('regime','?')} n={o.get('sample_size',0)} "
        f"win={o.get('win_rate',0):.0%} stats={o.get('stats_source','model')} :: {o.get('claim','')}"
        for o in portfolio_observations
    ) or "  (none yet — first cycle)"
    shared_lines = "\n".join(
        f"  [{o['id']}] state={observation_state(o).value} regime={o.get('regime','?')} n={o.get('sample_size',0)} "
        f"win={o.get('win_rate',0):.0%} from={','.join(o.get('portfolios',[]))} :: {o.get('claim','')}"
        for o in shared_observations
    ) or "  (none yet)"
    if regime == "ALL":
        _regime_line = "This desk does not use a market regime. Tag every new observation ALL."
        _tags = "BULL|BEAR|SIDEWAYS|ALL"
        _tag_kind = "regime"
    elif regime in _TRENDS:
        _regime_line = f"Current market trend: {regime}"
        _tags = "UP|DOWN|ALL"
        _tag_kind = "trend (UP or DOWN)"
    else:
        _regime_line = f"Current market regime: {regime}"
        _tags = "BULL|BEAR|SIDEWAYS|ALL"
        _tag_kind = "regime"
    return f"""You are curating the trading memory for portfolio "{portfolio_id}".
{_regime_line}

These observations are statistical claims you've previously made about your own
behavior. Each one has an id, a regime tag, a sample size, a win rate, and a
falsifiable claim. Your job is to keep this memory accurate, specific, and small.

YOUR PORTFOLIO'S CURRENT OBSERVATIONS:
{obs_lines}

CROSS-PORTFOLIO SHARED OBSERVATIONS (factor-level patterns from other portfolios):
{shared_lines}

{clustered_history}
{per_trade_history}

EMIT CURATION OPERATIONS. Output ONLY valid JSON matching this schema:

{{
  "retire": ["obs-id-1", ...],              // ids to delete (stale, contradicted, redundant)
  "update": [                                // refresh existing observations with new evidence
    {{"id": "obs-id-2", "claim": "...", "sample_size": <int>, "win_rate": <float 0-1>, "evidence_tickers": ["A","B"]}}
  ],
  "add": [                                   // new portfolio-specific observations
    {{"regime": "{_tags}", "claim": "...", "sample_size": <int ≥ {MIN_SAMPLE_FOR_NEW}>, "win_rate": <float>, "evidence_tickers": [...]}}
  ],
  "add_shared": [                            // observations that apply across portfolios (factor-level, no business-specific context)
    {{"regime": "{_tags}", "claim": "...", "sample_size": <int ≥ {MIN_SAMPLE_FOR_NEW}>, "win_rate": <float>, "evidence_tickers": [...]}}
  ]
}}

RULES FOR OBSERVATIONS:
- You are proposing hypotheses only. Every add/update is stored as SHADOW and
  cannot influence portfolio decisions until independent validation and explicit
  promotion. You cannot change an observation's lifecycle state.
- evidence_tickers is MANDATORY for every add / add_shared / update. sample_size and
  win_rate are NOT taken from you — they are recomputed mechanically from the closed-trade
  ledger over the evidence_tickers you cite. An add whose cited evidence has fewer than
  {MIN_SAMPLE_FOR_NEW} closed trades in the ledger is rejected. Cite the tickers that
  actually back the claim; your asserted numbers are advisory only.
- A good observation cites BOTH conditions AND a measurable outcome. Example:
  GOOD: "BULL momentum entries with price_momentum≥80 AND volume≥75 won 71% (10/14, +6.2% avg); without volume confirmation (vol<60), 27% (3/11, -2.1% avg)."
  BAD:  "Momentum trades work in BULL."  (no sample, no criterion, no falsifiable claim)
- Tag each with the {_tag_kind} it was OBSERVED IN. Use "ALL" only when the pattern truly does not depend on regime.
- An `add_shared` observation must be about factor behavior (e.g., "quality<30 had 28% win rate across 67 trades"), NOT about a specific business or sector strategy.
- Request retirement for an observation whose claim is no longer supported. The
  request is recorded for review; the observation is retained and its lifecycle
  state is not changed by this reflection.
- Update an existing observation when you have meaningfully more evidence — refresh the sample size, win rate, and (if the wording needs work) the claim.
- Be conservative on adding. Prefer updating an existing observation to adding a duplicate.

NO PREAMBLE. NO MARKDOWN OUTSIDE THE CODE FENCE. ONLY JSON.
"""


_JSON_BLOCK = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


def parse_reflection_response(text: str) -> Dict[str, list]:
    """Extract JSON object from response (handles raw or fenced)."""
    empty: Dict[str, list] = {"retire": [], "update": [], "add": [], "add_shared": []}
    if not text:
        return empty
    candidates = []
    m = _JSON_BLOCK.search(text)
    if m:
        candidates.append(m.group(1))
    candidates.append(text.strip())
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start:end + 1])
    for c in candidates:
        try:
            obj = json.loads(c)
            return {
                "retire": list(obj.get("retire") or []),
                "update": list(obj.get("update") or []),
                "add": list(obj.get("add") or []),
                "add_shared": list(obj.get("add_shared") or []),
            }
        except (json.JSONDecodeError, ValueError, TypeError):
            continue
    return empty


def ledger_stats(portfolio_id: str, evidence_tickers: List[str]) -> Optional[tuple]:
    """(n, win_rate) computed from post_mortems.csv over the cited evidence tickers.

    The grounding layer (2026-07-09 integrity audit): observation sample_size /
    win_rate used to be stored exactly as the model asserted them — Claude
    quoting Claude, with confidence intervals it made up. Now every stat is
    recomputed from the ledger over the evidence the model cites. Each closed
    trade counts once (a ticker traded 3 times = 3 samples). Returns None when
    there is no ledger, no evidence, or no matching closed trades.
    """
    if not portfolio_id or not evidence_tickers:
        return None
    pm_file = _data_dir() / "portfolios" / portfolio_id / "post_mortems.csv"
    if not pm_file.exists():
        return None
    wanted = {str(t).strip().upper() for t in evidence_tickers if t}
    if not wanted:
        return None
    import csv
    n = 0
    wins = 0
    try:
        with pm_file.open(newline="") as f:
            for row in csv.DictReader(f):
                if str(row.get("ticker") or "").strip().upper() not in wanted:
                    continue
                try:
                    pnl_pct = float(row.get("pnl_pct") or "")
                except (TypeError, ValueError):
                    continue
                n += 1
                if pnl_pct > 0:
                    wins += 1
    except (OSError, csv.Error) as e:
        print(f"  [reflection] ledger_stats read failed (non-fatal): {e}")
        return None
    if n == 0:
        return None
    return n, wins / n


def _new_id(now: str) -> str:
    return f"obs-{now[:10]}-{uuid.uuid4().hex[:6]}"


def _clean_evidence(raw: Any) -> list:
    if not isinstance(raw, list):
        return []
    return [str(x) for x in raw if x][:MAX_EVIDENCE_TICKERS]


def _source_context(portfolio_id: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    if not portfolio_id:
        return None, None
    cfg_file = _data_dir() / "portfolios" / portfolio_id / "config.json"
    try:
        config = json.loads(cfg_file.read_text())
    except (OSError, json.JSONDecodeError):
        return portfolio_id, None
    return portfolio_id, dna_fingerprint(config)


def _shadow_history(now: str, reason: str) -> list[dict]:
    return [{
        "from": None,
        "to": LearningState.SHADOW.value,
        "at": now,
        "actor": "reflection",
        "reason": reason,
    }]


def apply_curation_operations(existing: List[Dict[str, Any]], ops: Dict[str, list],
                              now: Optional[str] = None,
                              portfolio_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """Store model curation output without granting it lifecycle authority.

    When portfolio_id is given, stats are GROUNDED: sample_size / win_rate are
    recomputed from the ledger over the op's evidence_tickers via ledger_stats().
    Asserted numbers are never stored. Updates without groundable evidence keep
    their previous stats (claim rewording still applies); adds without
    groundable evidence of at least MIN_SAMPLE_FOR_NEW closed trades are
    rejected outright. Without portfolio_id (legacy/test path) asserted stats
    are accepted as before.
    """
    now = now or utc_now()
    source_portfolio_id, source_dna_id = _source_context(portfolio_id)
    by_id = {o["id"]: dict(o) for o in existing if "id" in o}

    for rid in ops.get("retire", []):
        if rid in by_id:
            # A model can recommend retirement, not perform it.  Keeping the
            # record makes the proposal reviewable and reversible.
            by_id[rid]["retirement_proposed_at"] = now
            by_id[rid]["retirement_proposed_by"] = "reflection"

    for upd in ops.get("update", []):
        oid = upd.get("id")
        if not oid or oid not in by_id:
            continue
        original = by_id[oid]
        target = dict(original)
        if "claim" in upd:
            target["claim"] = upd["claim"]
        if "evidence_tickers" in upd:
            target["evidence_tickers"] = _clean_evidence(upd["evidence_tickers"])
        if portfolio_id:
            evidence = _clean_evidence(upd.get("evidence_tickers")) or \
                list(target.get("evidence_tickers") or [])
            computed = ledger_stats(portfolio_id, evidence)
            if computed:
                target["sample_size"], target["win_rate"] = computed[0], computed[1]
                target["stats_source"] = "ledger"
            # else: keep prior stats — an asserted refresh with no ledger
            # backing is exactly the failure mode grounding exists to stop.
        else:
            if "sample_size" in upd:     target["sample_size"] = int(upd["sample_size"])
            if "win_rate" in upd:        target["win_rate"] = float(upd["win_rate"])
        target["last_updated"] = now
        target.setdefault("first_seen", target.get("first_seen") or now)
        target.setdefault("source_portfolio_id", source_portfolio_id)
        target.setdefault("source_dna_id", source_dna_id)
        # Reflection never overwrites evidence, even in non-live states. Every
        # revision is a distinct SHADOW proposal that points at its predecessor.
        target["id"] = _new_id(now)
        target["artifact_type"] = "observation"
        target["state"] = LearningState.SHADOW.value
        target["supersedes"] = oid
        target.pop("operator_approval", None)  # Approval is for what the operator read.
        target["first_seen"] = now
        target["state_history"] = _shadow_history(
            now, "reflection proposed an observation revision",
        )
        by_id[target["id"]] = target

    for add in ops.get("add", []):
        evidence = _clean_evidence(add.get("evidence_tickers"))
        if portfolio_id:
            computed = ledger_stats(portfolio_id, evidence)
            if not computed or computed[0] < MIN_SAMPLE_FOR_NEW:
                continue  # claim not supported by the ledger evidence it cites
            n, win_rate = computed[0], computed[1]
            stats_source = "ledger"
        else:
            try:
                n = int(add.get("sample_size") or 0)
            except (TypeError, ValueError):
                continue
            if n < MIN_SAMPLE_FOR_NEW:
                continue
            win_rate = float(add.get("win_rate") or 0.0)
            stats_source = "model"
        new = {
            "id": _new_id(now),
            "artifact_type": "observation",
            "regime": str(add.get("regime") or "ALL").upper(),
            "claim": str(add.get("claim") or "").strip(),
            "sample_size": n,
            "win_rate": win_rate,
            "stats_source": stats_source,
            "state": LearningState.SHADOW.value,
            "source_portfolio_id": source_portfolio_id,
            "source_dna_id": source_dna_id,
            "first_seen": now,
            "last_updated": now,
            "evidence_tickers": evidence,
            "state_history": _shadow_history(now, "reflection proposed a new hypothesis"),
        }
        if not new["claim"]:
            continue
        by_id[new["id"]] = new

    # Do not truncate: RETIRED and QUARANTINED records are audit history.  The
    # prompt has its own display cap, so retained history cannot pollute context.
    return list(by_id.values())


def _apply_shared_operations(existing: List[Dict[str, Any]], add_shared: list,
                             portfolio_id: str, now: str,
                             ground: bool = True) -> List[Dict[str, Any]]:
    """Same shape as apply_curation_operations but for the shared pool. Only adds.

    Grounded like the per-portfolio pool: stats are recomputed from the
    contributing portfolio's ledger over the cited evidence_tickers; adds
    without ledger backing of at least MIN_SAMPLE_FOR_NEW closes are rejected.
    Pass ground=False for the legacy asserted-stats behavior (tests).
    """
    by_id = {o["id"]: dict(o) for o in existing if "id" in o}
    source_portfolio_id, source_dna_id = _source_context(portfolio_id)
    for add in add_shared or []:
        evidence = _clean_evidence(add.get("evidence_tickers"))
        if ground:
            computed = ledger_stats(portfolio_id, evidence)
            if not computed or computed[0] < MIN_SAMPLE_FOR_NEW:
                continue  # claim not supported by the contributing ledger
            n, win_rate = computed[0], computed[1]
            stats_source = "ledger"
        else:
            try:
                n = int(add.get("sample_size") or 0)
            except (TypeError, ValueError):
                continue
            if n < MIN_SAMPLE_FOR_NEW:
                continue
            win_rate = float(add.get("win_rate") or 0.0)
            stats_source = "model"
        claim = str(add.get("claim") or "").strip()
        if not claim:
            continue
        # Merge only within the same source DNA.  Similar prose from a different
        # strategy is a different hypothesis, not cross-desk validation.
        match = next((o for o in by_id.values()
                      if o.get("claim") == claim
                      and o.get("source_dna_id") == source_dna_id
                      and observation_state(o) is not LearningState.PROMOTED), None)
        if match:
            revision = dict(match)
            revision["id"] = _new_id(now)
            revision["artifact_type"] = "observation"
            revision["supersedes"] = match["id"]
            revision["state"] = LearningState.SHADOW.value
            revision["sample_size"] = max(int(match.get("sample_size") or 0), n)
            revision["win_rate"] = win_rate
            revision["stats_source"] = stats_source
            revision["first_seen"] = now
            revision["last_updated"] = now
            revision["state_history"] = _shadow_history(
                now, "reflection proposed a shared-observation revision",
            )
            ports = set(match.get("portfolios") or [])
            ports.add(portfolio_id)
            revision["portfolios"] = sorted(ports)
            by_id[revision["id"]] = revision
            continue
        new = {
            "id": _new_id(now),
            "artifact_type": "observation",
            "regime": str(add.get("regime") or "ALL").upper(),
            "claim": claim,
            "sample_size": n,
            "win_rate": win_rate,
            "stats_source": stats_source,
            "state": LearningState.SHADOW.value,
            "source_portfolio_id": source_portfolio_id,
            "source_dna_id": source_dna_id,
            "first_seen": now,
            "last_updated": now,
            "evidence_tickers": evidence,
            "portfolios": [portfolio_id],
            "state_history": _shadow_history(
                now, "reflection proposed a shared factor hypothesis",
            ),
        }
        by_id[new["id"]] = new
    return list(by_id.values())


def commit_shared_operations(add_shared: list, portfolio_id: str, now: str) -> None:
    """Merge under a process lock so concurrent desk reflections cannot clobber."""
    with _shared_lock():
        latest = read_shared_observations()
        updated = _apply_shared_operations(latest, add_shared, portfolio_id, now)
        write_shared_observations(updated)


def commit_portfolio_operations(
    portfolio_id: str,
    ops: Dict[str, list],
    now: str,
) -> None:
    """Re-read and merge under one lock so concurrent reflections cannot clobber."""
    with _learning_lock(portfolio_id):
        latest = read_observations(portfolio_id)
        updated = apply_curation_operations(
            latest,
            ops,
            now=now,
            portfolio_id=portfolio_id,
        )
        _write_observations_unlocked(portfolio_id, updated)


def run_reflection(portfolio_id: str, regime: str,
                   recent_trades: List[Dict[str, Any]]) -> bool:
    """Run one reflection cycle. Returns True if the memory was updated."""
    if not recent_trades:
        return False
    client = get_ai_client()
    if client is None:
        return False

    from recent_trades import format_clustered_history_block, format_trade_history_block

    portfolio_obs = read_observations(portfolio_id)
    shared_obs = read_shared_observations()
    clustered = format_clustered_history_block(recent_trades)
    detailed = format_trade_history_block(recent_trades)

    prompt = build_reflection_prompt(
        portfolio_id=portfolio_id, regime=regime,
        portfolio_observations=portfolio_obs, shared_observations=shared_obs,
        clustered_history=clustered, per_trade_history=detailed,
    )

    try:
        response = client.messages.create(
            model=_REFLECTION_MODEL,
            max_tokens=MAX_TOKENS,
            messages=[{"role": "user", "content": prompt}],
            timeout=TIMEOUT_SECONDS,
        )
        text = response.content[0].text if response.content else ""
    except Exception as e:
        print(f"  [reflection] Claude call failed (non-fatal): {e}")
        return False

    ops = parse_reflection_response(text)
    if not any([ops["retire"], ops["update"], ops["add"], ops["add_shared"]]):
        print("  [reflection] No operations parsed (non-fatal)")
        return False

    now = utc_now()
    commit_portfolio_operations(portfolio_id, ops, now)

    if ops["add_shared"]:
        commit_shared_operations(ops["add_shared"], portfolio_id, now)

    print(f"  [reflection] curated {portfolio_id}: -{len(ops['retire'])} +{len(ops['add'])} "
          f"~{len(ops['update'])} shared+{len(ops['add_shared'])}")
    return True
