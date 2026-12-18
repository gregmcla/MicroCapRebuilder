import { describe, expect, it, vi } from "vitest";
import {
  approveThenAnalyze, asOfLine, ceilingMessage, editablePlan, latestDraft, modelName, parseTickers,
  planErrors, planFromEditable, pmBlocks, talkErrorText, transcript, usageLine,
} from "../talkModel";
import { answered, ctx, drafted, fellBack, refused } from "./talkFixtures";

describe("talk words", () => {
  it("names models, times and spend", () => {
    expect(modelName("claude-opus-4-8")).toBe("Claude Opus 4.8");
    expect(modelName("claude-opus-5")).toBe("Claude Opus 5");
    expect(modelName("gpt-x")).toBe("gpt-x");
    expect(asOfLine("2026-12-18T09:30:00")).toBe("Desk data as of Dec 18, 09:30.");
    expect(usageLine(0.018, 3)).toBe("$0.02 of the $3.00 limit used");
    expect(usageLine(2.9, 3)).toBe("$2.90 of the $3.00 limit used");
  });

  it("tells the ceiling apart from other errors", () => {
    const ceiling = { status: 409, message: "This chat has cost $2.90 of its $3.00 limit. The rest is kept for Make a plan; start a new chat to keep talking." };
    expect(ceilingMessage(ceiling)).toBe(ceiling.message);
    expect(ceilingMessage({ status: 409, message: "The PM is still answering the last message." })).toBeNull();
    expect(talkErrorText({ status: 503, message: "No Anthropic key is set on this server." })).toBe("No Anthropic key is set on this server.");
    expect(talkErrorText({ status: 404, message: "no chat" })).toBe("This chat is no longer on the server. Start a new chat.");
    expect(talkErrorText(new TypeError("Failed to fetch"))).toBe("The server could not be reached (Failed to fetch).");
  });
});

describe("transcript", () => {
  it("shows Greg's words and the PM's answer with its thinking, not the context", () => {
    const items = transcript(answered);
    expect(items.map((i) => i.kind)).toEqual(["you", "pm"]);
    expect(items[1]).toMatchObject({ thinking: "Checking FRO's weight against the 20% cap.", note: null });
  });

  it("says plainly when the PM declined, with the reason given", () => {
    const items = transcript([ctx, { type: "user", kind: "message", text: "x" }, refused]);
    expect(items[1]).toMatchObject({ kind: "notice", tone: "warn", text: "The PM declined to answer this. Reason given: cyber." });
    const noReason = transcript([ctx, { ...refused, stop_details: null }]);
    expect(noReason[0]).toMatchObject({ text: "The PM declined to answer this. Reason given: none." });
  });

  it("names the model that answered after a fallback", () => {
    expect(transcript([ctx, fellBack])[0]).toMatchObject({ kind: "pm", note: "Answered by Claude Opus 4.8 after a fallback." });
    const drafts = transcript([ctx, { type: "user", kind: "make_plan" }, { ...fellBack, kind: "make_plan" }, { type: "plan_draft", draft_id: "d".repeat(32), model: "claude-opus-4-8", draft: { limits: [], goals: [], notes: "x" } }]);
    expect(drafts.at(-1)).toMatchObject({ text: "Claude Opus 4.8 drafted the plan after a fallback." });
  });

  it("shows a plan request and its draft as notices, never the raw JSON", () => {
    const items = transcript(drafted);
    expect(items.slice(2).map((i) => i.kind === "notice" && i.text)).toEqual([
      "You asked the PM to make a plan.", "The PM drafted a plan.",
    ]);
    expect(JSON.stringify(items)).not.toContain("{}");
    expect(latestDraft(drafted)?.draft_id).toBe("d".repeat(32));
    expect(latestDraft(answered)).toBeNull();
  });

  it("says when a plan could not be drafted, and when a message failed", () => {
    const failed = transcript([ctx, { type: "user", kind: "make_plan" }, { type: "assistant", kind: "make_plan", stop_reason: "end_turn", text: "{}" }]);
    expect(failed[1]).toMatchObject({ tone: "warn", text: "The PM's plan could not be used, so nothing was drafted." });
    const err = transcript([ctx, { type: "user", kind: "message", text: "hi" }, { type: "error", kind: "message", text: "network down" }]);
    expect(err[1]).toMatchObject({ text: "That did not go through: network down" });
  });
});

describe("pmBlocks", () => {
  it("keeps paragraphs, lists and bold, and nothing else", () => {
    const blocks = pmBlocks("Not yet. **FRO** is 14%.\n\n- The stop is $18.20\n- It closed at <b>$21.40</b>\n\n## Next");
    expect(blocks[0]).toEqual({ kind: "p", spans: [{ text: "Not yet. ", bold: false }, { text: "FRO", bold: true }, { text: " is 14%.", bold: false }] });
    expect(blocks[1]).toMatchObject({ kind: "list" });
    expect(blocks[1].kind === "list" && blocks[1].items[1][0].text).toBe("It closed at <b>$21.40</b>");
    expect(blocks[2]).toEqual({ kind: "h", spans: [{ text: "Next", bold: false }] });
  });
});

describe("plan card", () => {
  const draft = latestDraft(drafted)!.draft!;

  it("round-trips a draft through the editor", () => {
    const e = editablePlan(draft);
    expect(e.limits[0].tickers).toBe("FRO, HAFN");
    expect(planFromEditable(e)).toEqual(draft);
    expect(parseTickers(" fro,hafn  FRO stng")).toEqual(["FRO", "HAFN", "STNG"]);
  });

  it("drops blank rows and checks the server's rules", () => {
    const e = editablePlan(draft);
    e.goals.push({ text: "", tickers: "" });
    expect(planErrors(e)).toEqual([]);
    expect(planFromEditable(e).goals).toHaveLength(1);
    e.limits.push({ text: "", tickers: "ZIM" });
    e.limits[0].tickers = "FRO, 12AB";
    e.goals[0].text = "x".repeat(401);
    expect(planErrors(e)).toEqual([
      "Limit 1: “12AB” is not a ticker.",
      "Limit 2 has tickers but no text.",
      "Goal 1 is 401 characters; at most 400.",
    ]);
    expect(planErrors({ limits: [], goals: [{ text: " ", tickers: "" }], notes: "  " })).toEqual([
      "A plan needs at least one limit, one goal or some notes.",
    ]);
    const many = { limits: Array.from({ length: 13 }, (_, i) => ({ text: `L${i}`, tickers: "" })), goals: [], notes: "" };
    expect(planErrors(many)).toEqual(["At most 12 limits; this plan has 13."]);
  });

  it("starts Analyze only after the approval succeeds", async () => {
    const order: string[] = [];
    await approveThenAnalyze(async () => { order.push("approve"); }, () => order.push("launch"));
    expect(order).toEqual(["approve", "launch"]);
    const launch = vi.fn();
    await expect(approveThenAnalyze(async () => { throw new Error("409"); }, launch)).rejects.toThrow("409");
    expect(launch).not.toHaveBeenCalled();
  });
});
