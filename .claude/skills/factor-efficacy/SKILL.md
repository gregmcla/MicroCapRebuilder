---
name: factor-efficacy
description: How to tell whether a scoring factor still predicts, in MicroCapRebuilder. Load before adding, raising, or removing a candidate gate or factor floor; when a desk stops buying or looks "afraid to buy"; when interpreting mcr factors output; or when working in factor_efficacy.py, candidate gates, or scoring weights.
---

# Factor efficacy — does a factor still work?

**A factor floor is a standing bet that the factor predicts.**

Momentum inverted the week of 2026-06-22. On `max`, the top `price_momentum`
decile ran **−5.5% alpha at 10d, IC −0.075** — and the desk's
`price_momentum ≥ 70` gate hard-wired it into exactly that. Gated top-20 was
**−1.83% alpha vs −0.53% ungated**, and survivors fell from 32–40% of the board
to **5.6–12.8%**. That was the "afraid to buy."

**Those figures are a historical failure example, not a current reading.** A factor's verdict describes the tape at the time it was measured — before treating momentum, or any factor, as inverted or healthy today, run a refreshed efficacy report (`mcr factors --refresh`) and read that.

## Measuring it

`compute_efficacy(portfolio_id)` measures each factor's IC against
**benchmark-relative** forward returns.

- **Never use raw returns.** In a down tape every factor looks inverted.
- **Cached, batched bars only.** Per-ticker `cached_download` MISSES
  scan-universe names — the scan prewarms with a batch call, so 600 tickers
  becomes 600 round-trips.

## How gates respond

`apply_candidate_gates(candidates, config, efficacy=None)` **suspends** the floor
on an `INVERTED` factor.

**Fail-open is to ARMED.** Absent, `None`, or malformed efficacy enforces every
gate, so a stale report can never silently disarm one. `UNKNOWN` also keeps gates
armed.

## Two factor namespaces

Gate config and a candidate's `factor_scores` use the scorer's public names
(`price_momentum`, `earnings_growth`). `daily_scores.jsonl` and `ScoreStore` use
`momentum`, `earnings`. Mapped in exactly one place: `GATE_FACTOR_ALIASES`.

## Surfaces

`mcr factors [--refresh]`, `GET /api/{id}/factor-efficacy`, and the
`FACTOR EFFICACY` allocator prompt block. Recompute runs every night for every
active desk at the end of `cron/ingest.sh` (`factor_efficacy.py --refresh-all`,
bounded, never fails the ingest); a desk keeps its prior verdicts, marked
`stale`, when a run measures nothing. The PM block is a per-desk opt-in
(`factor_efficacy_prompt`, off when absent, never on MAX).

## Reading a verdict

A verdict describes **the tape, not the desk's skill**, and it is not permanent.
A factor can come back.
