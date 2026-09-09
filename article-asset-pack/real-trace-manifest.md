# Real trace manifest: analysis observability example

**Artifact:** `data/portfolios/reality-override/decisions/reality-override_20260831_133541_99a7.json`
**Date/time:** 2026-08-31 13:36 local trace start (timestamp in artifact)
**Use:** screenshot/table/diagram source for the mechanics of a recorded analysis run.

## Retained trace facts

| Step | Duration | Concrete fact |
|---|---:|---|
| Watchlist scoring | 48.533 seconds | Host completed deterministic scoring phase. |
| Prompt assembly | 33.615 seconds | 136 candidates; 0 held positions; 130,560 prompt characters. |
| Model call | 237.451 seconds | Model recorded as `claude-opus-4-6`. |
| Parse | 80 ms | Structured-output parse stage recorded. |
| Validate | 50 ms | Deterministic validation stage recorded. |
| Result | — | Zero proposed actions; no error. |

The prompt-block manifest was: `freshness`, `alerts`, `regime`, `macro`, `candidates`.

## Why this is useful

It demonstrates that MCR records a concrete waterfall—from context composition through call, parse, validation, and result—rather than only retaining an after-the-fact recommendation.

## What this is **not**

It is a real **zero-action analysis trace**, not a complete investment decision example. It has no proposals, no approval/rejection event, no simulated fill, and no subsequent outcome in this artifact. Do not use it to imply performance, human approval on this run, or execution.

## Safe visual treatment

Render the five durations as a simple waterfall. Caption it: “A retained zero-action MCR analysis trace; shown to illustrate observability, not a completed trade.” Do not publish the full raw prompt without a specific privacy review.
