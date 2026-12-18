import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { TalkPanelView, EMPTY_LINE } from "../TalkPanel";
import { PlanCardView } from "../PlanCard";
import type { TalkState } from "../useTalk";
import { ANALYZE_BUSY_LINE, APPROVED_LINE, NOTHING_TRADES, editablePlan, latestDraft, transcript } from "../talkModel";
import { answered, ctx, drafted, fellBack, refused, talkState } from "./talkFixtures";

const actions = { setText: vi.fn(), send: vi.fn(), makePlan: vi.fn(), approve: vi.fn(), newChat: vi.fn() };

const render = (state: TalkState, analyzing = false) =>
  renderToStaticMarkup(<TalkPanelView name="MAX" state={state} actions={actions} analyzing={analyzing} onApprove={vi.fn()} onApproveAnalyze={vi.fn()} />);

describe("TalkPanelView", () => {
  it("opens empty with the as-of time, the spend and what the chat cannot do", () => {
    const html = render(talkState());
    expect(html).toContain("Desk data as of Dec 18, 09:30.");
    expect(html).toContain("$0.21 of the $3.00 limit used.");
    expect(html).toContain(NOTHING_TRADES);
    expect(html).toContain(EMPTY_LINE.replace(/'/g, "&#x27;"));
    expect(html).toMatch(/class="make-plan"[^>]*disabled/);
  });

  it("shows the conversation with the PM's text as elements and its thinking folded", () => {
    const html = render(talkState({ items: transcript(answered) }));
    expect(html).toContain("Should we trim FRO before the run?");
    expect(html).toContain("<b>FRO</b>");
    expect(html).toContain("<li><span>The stop is $18.20</span></li>");
    expect(html).toContain("How the PM thought");
    expect(html).toContain("MAX&#x27;s PM");
  });

  it("renders the refusal and fallback lines", () => {
    const html = render(talkState({ items: transcript([ctx, { type: "user", kind: "message", text: "x" }, refused, fellBack]) }));
    expect(html).toContain("The PM declined to answer this. Reason given: cyber.");
    expect(html).toContain("Answered by Claude Opus 4.8 after a fallback.");
  });

  it("shows the thinking while a turn runs, and blocks Send", () => {
    const html = render(talkState({ items: transcript(answered), pendingText: "And HAFN?", running: true, thinking: "Looking at HAFN's stop." }));
    expect(html).toContain("And HAFN?");
    expect(html).toContain("The PM is thinking");
    expect(html).toContain("Looking at HAFN&#x27;s stop.");
    expect(html).toMatch(/class="send"[^>]*disabled/);
    expect(html).toMatch(/class="new-chat"[^>]*disabled/);
  });

  it("states the ceiling in the server's words and stops new messages", () => {
    const ceiling = "This chat has cost $2.90 of its $3.00 limit. The rest is kept for Make a plan; start a new chat to keep talking.";
    const html = render(talkState({ items: transcript(answered), ceiling }));
    expect(html).toContain(ceiling);
    expect(html).toMatch(/<textarea[^>]*disabled/);
    expect(html).not.toMatch(/class="make-plan"[^>]*disabled/);
  });

  it("opens the plan card for a draft and confirms an approval", () => {
    const html = render(talkState({ items: transcript(drafted), draft: latestDraft(drafted) }));
    expect(html).toContain("The PM&#x27;s plan for the next run");
    expect(html).toContain("Keep any single tanker under 20% of the book");
    expect(html).toContain('value="FRO, HAFN"');
    const done = render(talkState({ items: transcript(drafted), approved: {} as never }));
    expect(done).toContain(APPROVED_LINE);
    expect(done).not.toContain("plan-card");
  });

  it("says when the chat could not be opened", () => {
    const html = render(talkState({ phase: "failed", startError: "No Anthropic key is set on this server.", asOf: null, usage: null }));
    expect(html).toContain("The chat could not be opened: No Anthropic key is set on this server.");
  });
});

describe("PlanCardView", () => {
  const draft = latestDraft(drafted)!.draft!;
  const card = (value = editablePlan(draft), analyzing = false) =>
    renderToStaticMarkup(<PlanCardView value={value} onChange={vi.fn()} onApprove={vi.fn()} onApproveAnalyze={vi.fn()} analyzing={analyzing} approving={false} approveError={null} />);

  it("offers Approve and Approve and Analyze for a valid plan", () => {
    const html = card();
    expect(html).not.toMatch(/class="approve"[^>]*disabled/);
    expect(html).not.toMatch(/class="approve-analyze"[^>]*disabled/);
    expect(html).toContain("Limit 1");
    expect(html).toContain("Goal 1");
  });

  it("validation blocks Approve and says why", () => {
    const html = card({ ...editablePlan(draft), limits: [{ text: "", tickers: "FRO" }] });
    expect(html).toMatch(/class="approve"[^>]*disabled/);
    expect(html).toContain("Limit 1 has tickers but no text.");
  });

  it("holds Approve and Analyze while a run is going, and says the plan waits", () => {
    const html = card(editablePlan(draft), true);
    expect(html).toMatch(/class="approve-analyze"[^>]*disabled/);
    expect(html).not.toMatch(/class="approve"[^>]*disabled/);
    expect(html).toContain(ANALYZE_BUSY_LINE);
  });
});
