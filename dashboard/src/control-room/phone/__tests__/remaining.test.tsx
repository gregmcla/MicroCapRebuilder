import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { splitJournal } from "../journalText";

const JOURNAL = [
  "> `[LEDGER AT WRITE TIME 2026-10-24T15:48: 0 open position(s)]`",
  "",
  "<!--MCR:BEGIN EXECUTION RECORD-->",
  "> `[EXECUTION RECORD 2026-10-24T15:48 · outcome=INTENTIONAL_HOLD]`",
  "> No actions were proposed this cycle.",
  "<!--MCR:END EXECUTION RECORD-->",
  "",
  "## Thesis",
  "",
  "No exposure thesis is active.",
].join("\n");

vi.mock("../../lib/hooks", async (orig) => ({
  ...(await orig<typeof import("../../lib/hooks")>()),
  useJournal: () => ({
    data: {
      content: JOURNAL,
      total_versions: 47,
      versions: Array.from({ length: 47 }, (_, i) => ({ ts: `2026-10-${String(1 + (i % 28)).padStart(2, "0")}T15:48:${String(i).padStart(2, "0")}`, content: JOURNAL })),
    },
    isLoading: false,
    isError: false,
    refetch: vi.fn(),
  }),
}));

describe("splitJournal", () => {
  it("separates the PM's prose from the ledger stamp and execution record", () => {
    const { prose, ledger } = splitJournal(JOURNAL);
    expect(prose.trim().startsWith("## Thesis")).toBe(true);
    expect(prose).not.toContain("LEDGER AT WRITE TIME");
    expect(ledger).toContain("LEDGER AT WRITE TIME");
    expect(ledger).toContain("EXECUTION RECORD");
  });
});

describe("Journal on a phone", () => {
  it("puts the prose first, folds the ledger record and trace, and pages in words", async () => {
    const { default: JournalPane } = await import("../../desk/JournalPane");
    const html = renderToStaticMarkup(<JournalPane deskId="max" deskName="MAX" phone />);
    expect(html.indexOf("No exposure thesis")).toBeGreaterThan(-1);
    expect(html.indexOf("No exposure thesis")).toBeLessThan(html.indexOf("LEDGER AT WRITE TIME"));
    expect(html).toMatch(/<details[^>]*>\s*<summary[^>]*>Ledger Record and Trace/);
    expect(html).toContain("47 of 47");
    expect(html).toContain("Session 46");
    expect(html).not.toContain("Back to dock");
  });
});

describe("Intelligence on a phone", () => {
  it("stacks Snapshot, Learning and Record on one page with no tab row", async () => {
    const { default: IntelligenceShell } = await import("../../intelligence/IntelligenceShell");
    const html = renderToStaticMarkup(
      <QueryClientProvider client={new QueryClient()}>
        <IntelligenceShell pid="max" portfolioName="MAX" section="snapshot" backHref="#/portfolio/max" phone />
      </QueryClientProvider>,
    );
    const order = ["Snapshot", "Learning", "Record"].map((h) => html.indexOf(`<h3 class="phone-intel-head">${h}</h3>`));
    expect(order.every((i) => i >= 0)).toBe(true);
    expect([...order].sort((a, b) => a - b)).toEqual(order);
    expect(html).not.toContain("intelligence-tabs");
  });
});
