import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ledgerCheckStatement } from "../../lib/journalCheck";
import JournalPane from "../JournalPane";

type Q = { data?: unknown; isLoading: boolean; isError: boolean; error?: unknown; refetch: () => void };
let query: Q = { isLoading: true, isError: false, refetch: () => {} };

vi.mock("../../lib/hooks", () => ({ useJournal: () => query }));

const reconciled = { ts: "2026-12-18T15:48:00", source: "ai_allocator", content: "## Thesis\n\nHolding.", journal_contract: 2, trace_id: "max_20261218_154800_ab12", outcome: "FULL" };
const legacy = { ts: "2026-07-01T15:48:00", source: "ai_allocator", content: "## Thesis\n\nOld entry." };
const loaded = (version: Record<string, unknown>): Q => ({
  data: { content: String(version.content), versions: [version], total_versions: 1 },
  isLoading: false,
  isError: false,
  refetch: () => {},
});

const text = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
const CHECK = "matched to ledger transactions";

describe("journal ledger check", () => {
  beforeEach(() => {
    query = { isLoading: true, isError: false, refetch: () => {} };
  });

  it("states a check only for an entry that carries a reconciled outcome", () => {
    expect(ledgerCheckStatement(reconciled)).toContain(CHECK);
    expect(ledgerCheckStatement(legacy)).toBeNull();
    expect(ledgerCheckStatement({ ...reconciled, outcome: "" })).toBeNull();
    expect(ledgerCheckStatement({ ...reconciled, journal_contract: 1 })).toBeNull();
    expect(ledgerCheckStatement({ ...reconciled, trace_id: undefined })).toBeNull();
    expect(ledgerCheckStatement(null)).toBeNull();
  });

  it("shows no badge, no source line and no session number while loading, in both layouts", () => {
    for (const phone of [false, true]) {
      const t = text(renderToStaticMarkup(<JournalPane deskId="max" deskName="MAX" phone={phone} />));
      expect(t).toContain("Loading the journal");
      expect(t).not.toContain(CHECK);
      expect(t).not.toContain("verified");
      expect(t).not.toContain("source unavailable");
      expect(t).not.toContain("Session —");
      expect(t).not.toContain("session —");
    }
  });

  it("names what was checked on a reconciled entry, and says nothing on a legacy one", () => {
    query = loaded(reconciled);
    expect(text(renderToStaticMarkup(<JournalPane deskId="max" deskName="MAX" />))).toContain(`Execution record ${CHECK}`);
    expect(text(renderToStaticMarkup(<JournalPane deskId="max" deskName="MAX" phone />))).toContain(CHECK);
    query = loaded(legacy);
    for (const phone of [false, true]) {
      const t = text(renderToStaticMarkup(<JournalPane deskId="max" deskName="MAX" phone={phone} />));
      expect(t).not.toContain(CHECK);
      expect(t).not.toContain("verified");
      expect(t).not.toContain("checked against");
    }
  });

  it("shows no check on an error", () => {
    query = { isLoading: false, isError: true, error: new Error("boom"), refetch: () => {} };
    const t = text(renderToStaticMarkup(<JournalPane deskId="max" deskName="MAX" />));
    expect(t).toContain("Journal unavailable");
    expect(t).not.toContain(CHECK);
  });
});
