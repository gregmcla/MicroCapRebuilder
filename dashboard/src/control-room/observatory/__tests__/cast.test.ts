import { describe, expect, it } from "vitest";
import { buildCast, buildLenses, fundingPairs, pmText, type ObsBuy, type ObsSell } from "../cast";
import type { DecisionTraceDoc, FactorEfficacyDoc } from "../../lib/types";

describe("fundingPairs — engine-order cash attribution", () => {
  it("buys draw from sells in engine sequence (sells first, proposal order)", () => {
    const sells: ObsSell[] = [
      { t: "AAA", shares: 100, px: 10, frac: 1 }, // $1000
      { t: "BBB", shares: 100, px: 5, frac: 1 }, // $500
    ];
    const buys: ObsBuy[] = [
      { t: "XXX", shares: 80, px: 10, from: [] }, // $800 ← AAA
      { t: "YYY", shares: 60, px: 10, from: [] }, // $600 ← AAA($200)+BBB($400)
    ];
    fundingPairs(sells, buys);
    expect(buys[0].from).toEqual(["AAA"]);
    expect(buys[1].from).toEqual(["AAA", "BBB"]);
  });
  it("no sells → empty funding path, never invented", () => {
    const buys: ObsBuy[] = [{ t: "XXX", shares: 10, px: 10, from: [] }];
    fundingPairs([], buys);
    expect(buys[0].from).toEqual([]);
  });
});

describe("pmText — machine blocks stripped, PM words kept", () => {
  it("removes ledger stamps and execution records", () => {
    const src = [
      "> `[LEDGER AT WRITE TIME 2026-07-29T08:34: 23 open position(s)]`",
      "",
      "<!--MCR:BEGIN EXECUTION RECORD-->",
      "> EXECUTED · BUY 7000 CSX",
      "<!--MCR:END-->",
      "## Thesis",
      "Subtraction first. **Volume** leads.",
    ].join("\n");
    const out = pmText(src);
    expect(out).not.toContain("LEDGER AT WRITE TIME");
    expect(out).not.toContain("EXECUTED");
    expect(out).toContain("§ Thesis");
    expect(out).toContain("Subtraction first. Volume leads.");
  });
});

describe("buildLenses — measured ICs only, INVERTED stands down", () => {
  it("marks inverted factors disarmed with FLOOR SUSPENDED", () => {
    const eff: FactorEfficacyDoc = {
      portfolio_id: "t",
      generated_at: "2026-07-23",
      factors: {
        momentum: { ic_mean: -0.0243, n: 390, verdict: "INVERTED" },
        volume: { ic_mean: 0.09, n: 390, verdict: "PREDICTIVE" },
      },
    };
    const { lenses, factorIC } = buildLenses(eff);
    const mom = lenses.find((l) => l.name === "MOMENTUM")!;
    expect(mom.disarmed).toBe(true);
    expect(mom.ic).toContain("FLOOR SUSPENDED");
    expect(lenses.find((l) => l.name === "VOLUME")!.disarmed).toBeFalsy();
    expect(factorIC["momentum"]).toContain("inverted");
  });
  it("no efficacy → no lenses, never invented", () => {
    expect(buildLenses(undefined).lenses).toEqual([]);
  });
});

describe("buildCast — completed decision trace replay", () => {
  it("replays real proposals and reverses recorded fills to the pre-decision book", () => {
    const trace: DecisionTraceDoc = {
      trace_id: "desk_20260729_abcd",
      portfolio_id: "desk",
      steps: [
        {
          step_name: "watchlist_scoring",
          total_scored: 487,
        },
        {
          step_name: "ai_allocator_parse",
          journal_draft: "## Thesis\n\n**Subtraction first.** The board earned concentration.",
          parsed_buys: [
            {
              _proposal_id: "buy-1",
              ticker: "BUYME",
              shares: 10,
              price: 10,
              reasoning: "Measured volume led.",
            },
          ],
          parsed_sells: [
            {
              _proposal_id: "sell-1",
              ticker: "REMAIN",
              shares: 5,
              price: 20,
              reasoning: "Released funding first.",
            },
          ],
        },
        {
          step_name: "ai_allocator_validate",
          validations: [
            {
              proposal_id: "buy-1",
              ticker: "BUYME",
              action_type: "BUY",
              shares: 10,
              price: 10,
              accepted: true,
            },
            {
              proposal_id: "sell-1",
              ticker: "REMAIN",
              action_type: "SELL",
              shares: 5,
              price: 20,
              accepted: true,
            },
          ],
        },
      ],
      execute_step: {
        transactions_written: [
          { ticker: "REMAIN", action: "SELL", shares: 5, price: 20 },
          { ticker: "BUYME", action: "BUY", shares: 10, price: 10 },
        ],
      },
    };

    const data = buildCast({
      pid: "desk",
      name: "DESK",
      state: {
        cash: 100,
        total_equity: 300,
        positions: [
          {
            ticker: "BUYME",
            shares: 10,
            market_value: 100,
            unrealized_pnl_pct: 0,
          },
          {
            ticker: "REMAIN",
            shares: 5,
            market_value: 100,
            unrealized_pnl_pct: 0,
          },
        ],
      } as never,
      slot: undefined,
      watchlist: [],
      efficacy: undefined,
      journalContent: "",
      universeTotal: null,
      filteredTotal: null,
      prevCandidates: [],
      trace,
    });

    expect(data.traceShort).toBe("abcd");
    expect(data.pendingReview).toBe(false);
    expect(data.recordedExecuted).toBe(true);
    expect(data.tickets.map((ticket) => ticket.tk)).toEqual(["BUYME", "REMAIN"]);
    expect(data.holdings.find((holding) => holding.t === "BUYME")).toBeUndefined();
    expect(data.holdings.find((holding) => holding.t === "REMAIN")?.value).toBe(200);
    expect(data.cashNow).toBe(100);
    expect(data.filteredTotal).toBe(487);
    expect(data.stream).toContain("Subtraction first.");
    expect(data.thesis).toBe("Subtraction first.");
  });
});
