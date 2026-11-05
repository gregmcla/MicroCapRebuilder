import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { OverviewData, PortfolioState, PortfolioSummary, SessionFigures } from "../../../lib/types";
import type { Obligation } from "../../lib/types";
import { PhoneDeskView } from "../PhoneDesk";
import { PhoneHomeView } from "../PhoneHome";

const desk = (id: string, name: string, equity: number, ret: number): PortfolioSummary =>
  ({ id, name, equity, total_return_pct: ret, num_positions: 0, sparkline: [100, 101, 102], status: "active" }) as PortfolioSummary;

const desks = [
  { ...desk("max", "MAX", 5690441, 13.81), session: { session_date: "2026-10-28", is_today: false, regular_pnl: 14000, regular_pct: 0.25, extended_pnl: 0, extended_pct: 0, extended_kind: null } } as PortfolioSummary,
  desk("asymmetric-catalyst-hunters", "Asymmetric Catalyst", 1158261, 15.83),
  desk("max2", "MAX2", 5573834, 11.48),
  desk("agenteconomy", "Agentic Economy", 1002530, 0.25),
  desk("stranger", "Stranger", 998490, -0.15),
];

const state = (positions: Partial<PortfolioState["positions"][number]>[], spx: number | null): PortfolioState =>
  ({ positions, snapshots: [], spx_return_pct: spx }) as unknown as PortfolioState;

const stateById = new Map<string, PortfolioState>([
  ["max", state([{ ticker: "HCI", stop_distance_pct: 5.36 }, { ticker: "FRO", stop_distance_pct: 8.85 }], 13.88)],
  ["asymmetric-catalyst-hunters", state([{ ticker: "APEI", stop_distance_pct: 1.79 }], 17.35)],
  ["max2", state([{ ticker: "TRMD", stop_distance_pct: 1.73 }], 8.64)],
  ["agenteconomy", state([{ ticker: "V", stop_distance_pct: 3.19 }], 0.6)],
  ["stranger", state([], null)],
]);

const overview = {
  total_equity: 14423555.88,
  total_cash: 1920209.91,
  total_all_time_pnl: 1423555.88,
  total_return_pct: 10.95,
  total_day_pnl: 0,
  session_status: "closed",
  portfolios: desks,
} as unknown as OverviewData;

const pending = { kind: "pending_batch", portfolio_id: "max", name: "MAX", headline: "", batch: { mode: "full", trace_id: null, buys: 7, sells: 0, total: 7 } } as unknown as Obligation;

const figures: SessionFigures = { session_date: "2026-10-28", is_today: false, regular_pnl: 50646, regular_pct: 0.35, extended_pnl: 0, extended_pct: 0, extended_kind: null };

function render(obligations: Obligation[] = [pending], f: SessionFigures = figures) {
  return renderToStaticMarkup(
    <PhoneHomeView
      overview={overview}
      desks={desks}
      stateById={stateById}
      obligations={obligations}
      headline={{ ytd: 10.95, figures: f }}
      curve={{ book: [100, 110, 120.31], spy: [100, 105, 114.54] }}
      range="ALL"
      onRange={() => {}}
    />,
  );
}

describe("PhoneHomeView", () => {
  it("leads with Net P&L, then Today with percent and dollars", () => {
    const html = render();
    expect(html).toContain("Net P&amp;L, All Time");
    expect(html.indexOf("Net P&amp;L")).toBeLessThan(html.indexOf(">Wed<") === -1 ? html.length : html.indexOf(">Wed<"));
    expect(html).toContain("+0.35%");
    expect(html).toContain("+$50,646");
  });

  it("does not show the gap to the S&P", () => {
    expect(render()).not.toContain("vs S&amp;P");
  });

  it("lists every desk in roster order with Today and a labelled All-Time", () => {
    const html = render();
    const order = desks.map((d) => html.indexOf(`>${d.name}<`));
    expect(order.every((i) => i >= 0)).toBe(true);
    expect([...order].sort((a, b) => a - b)).toEqual(order);
    expect(html).toContain("$5.69M");
    expect(html).toContain("All-Time");
    expect(html).toContain("+13.8%");
    expect(html).toContain("+0.25%");
  });

  it("never truncates a desk name in the markup", () => {
    expect(render()).toContain(">Asymmetric Catalyst<");
  });

  it("keeps the book chart behind a Performance row", () => {
    expect(render()).toContain("Performance");
  });

  it("shows the after-hours line only with an extended kind", () => {
    expect(render()).not.toContain("After Hours");
    const withExt = { ...figures, extended_kind: "after_hours" as const, extended_pnl: 10, extended_pct: 0.1 };
    expect(render([pending], withExt)).toContain("After Hours");
  });

  it("puts the waiting trades and the near-stop holdings under the numbers", () => {
    const html = render();
    expect(html).toContain("7 trades waiting for your review");
    expect(html).toContain("TRMD");
    expect(html).toContain("1.7%");
    expect(html.indexOf("waiting for your review")).toBeGreaterThan(html.indexOf("+$1,423,556"));
  });

  it("links a running Analyze back to its live view", () => {
    const running = { kind: "analysis_running", portfolio_id: "max", name: "MAX", headline: "" } as unknown as Obligation;
    const html = render([running]);
    expect(html).toContain('href="#/observatory/max?phase=running"');
    expect(html).toContain("is analyzing now");
  });
});

describe("PhoneDeskView", () => {
  const deskView = (obligations: Obligation[], pid = "max") =>
    renderToStaticMarkup(
      <PhoneDeskView
        pid={pid}
        summary={desks.find((d) => d.id === pid)}
        state={stateById.get(pid)}
        obligations={obligations}
        journal={null}
      />,
    );
  const running = { kind: "analysis_running", portfolio_id: "max", name: "MAX", headline: "" } as unknown as Obligation;

  it("links back to the desk's running Analyze", () => {
    expect(deskView([running])).toContain('href="#/observatory/max?phase=running"');
  });

  it("does not show another desk's running Analyze", () => {
    expect(deskView([running], "max2")).not.toContain("/observatory/");
  });
});
