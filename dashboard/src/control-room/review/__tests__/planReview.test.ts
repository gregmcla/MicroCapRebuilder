import { describe, expect, it } from "vitest";
import { departureText, flagsByProposal, planOrigin, planRows, planStamp } from "../planReview";
import { missing, notUsed, plan, steered, unreadable } from "./planFixtures";

describe("planRows", () => {
  it("puts a missing response first, then departures, flags, items and the plan as written", () => {
    const kinds = planRows(missing).map((r) => r.kind);
    expect(kinds).toEqual(["missing", "departure", "flag", "item", "item", "item", "written"]);
    const first = planRows(missing)[0];
    expect(first).toMatchObject({ kind: "missing", text: "The PM did not respond to the plan." });
    expect(first.kind === "missing" && first.detail).toContain("did not match its format");
  });

  it("marks unanswered items No answer and answered ones with their status and why", () => {
    const items = planRows(steered).filter((r) => r.kind === "item");
    expect(items).toEqual([
      { kind: "item", label: "Limit 1", text: "Leave IBEX alone", status: "Not followed", why: "The stop broke overnight." },
      { kind: "item", label: "Limit 2", text: "No new energy names", status: "No answer", why: undefined },
      { kind: "item", label: "Goal 1", text: "Trim FRO below 10%", status: "Done", why: "Sold 2,000 FRO." },
    ]);
  });

  it("says plainly when the plan could not be read, and nothing else", () => {
    const rows = planRows(unreadable);
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ kind: "notice", detail: "active_plan.json is not valid JSON" });
    expect(rows[0].kind === "notice" && rows[0].text).toMatch(/^The desk's plan could not be read/);
  });

  it("shows a plan this run did not use, without statuses", () => {
    expect(planRows(notUsed).map((r) => r.kind)).toEqual(["notice", "written"]);
  });

  it("does not repeat the generic missing-response reason", () => {
    const rows = planRows({ ...missing, problem: "The PM did not include a plan response." });
    expect(rows[0]).toEqual({ kind: "missing", text: "The PM did not respond to the plan.", detail: undefined });
  });
});

describe("wording", () => {
  it("words PM and system departures", () => {
    expect(departureText(steered.departures[0])).toBe(
      "The plan said leave IBEX alone; I proposed selling IBEX because its stop broke at $10.90.",
    );
    expect(departureText(steered.departures[1])).toBe(
      "Your plan named FRO; a safety check removed the sell because it failed validation (not-held / phantom stop-breach / share-cap).",
    );
    expect(departureText({ source: "system", ticker: "IBEX", action_type: "BUY", proposal_id: null, because: "constraint engine: max positions" })).toBe(
      "Your plan named IBEX; a safety check removed the buy because the portfolio limits refused it (max positions).",
    );
  });

  it("stamps the approval and the conversation time, or says it was written by hand", () => {
    expect(planStamp("2026-12-11T16:05:00")).toBe("Dec 11, 16:05");
    expect(planOrigin(plan)).toBe("Approved Dec 11, 16:05, conversation as of Dec 11, 15:58.");
    expect(planOrigin({ ...plan, chat_id: null })).toBe("Approved Dec 11, 16:05. Written by hand, not in a chat.");
  });

  it("groups the trades that touch each limit into one line", () => {
    const flags = planRows({
      ...steered,
      limit_flags: [
        { kind: "names_limited_ticker", limit: 1, limit_text: "Tankers under 12%", proposal_id: "a", ticker: "FRO", action_type: "BUY" },
        { kind: "names_limited_ticker", limit: 1, limit_text: "Tankers under 12%", proposal_id: "b", ticker: "HAFN", action_type: "BUY" },
        { kind: "names_limited_ticker", limit: 2, limit_text: "Leave IBEX alone", proposal_id: "c", ticker: "IBEX", action_type: "SELL" },
        { kind: "pm_reported_not_followed", limit: 2, limit_text: "Leave IBEX alone", why: "Stop broke." },
      ],
    }).filter((r) => r.kind === "flag");
    expect(flags.map((r) => r.kind === "flag" && r.text)).toEqual([
      "Buy FRO and buy HAFN touch a name your plan limited: “Tankers under 12%”",
      "Sell IBEX touches a name your plan limited: “Leave IBEX alone”",
    ]);
  });

  it("maps flagged proposals to one plain line each", () => {
    const flags = flagsByProposal(steered);
    expect([...flags.keys()]).toEqual(["p-ibex"]);
    expect(flags.get("p-ibex")).toEqual(["Touches a name your plan limited: “Leave IBEX alone”"]);
    expect(flagsByProposal(null).size).toBe(0);
  });
});
