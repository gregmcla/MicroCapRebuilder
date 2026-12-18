import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { EMPTY_LINE_WORLD, PlanCardWorldView, TalkWindowView } from "../windows/TalkWindow";
import type { TalkState } from "../../talk/useTalk";
import { ANALYZE_BUSY_LINE, NOTHING_TRADES, editablePlan, latestDraft, transcript } from "../../talk/talkModel";
import { answered, drafted, fellBack, refused, talkState } from "../../talk/__tests__/talkFixtures";

const actions = { setText: vi.fn(), send: vi.fn(), makePlan: vi.fn(), approve: vi.fn(), newChat: vi.fn() };
const render = (state: TalkState, analyzing = false) =>
  renderToStaticMarkup(
    <TalkWindowView name="MAX" state={state} actions={actions} analyzing={analyzing} onApprove={vi.fn()} onApproveAnalyze={vi.fn()} onClose={vi.fn()} />,
  );

describe("TalkWindowView", () => {
  it("opens with the same words as Classic, title case in the heading and buttons", () => {
    const html = render(talkState());
    expect(html).toContain("<h2>Talk First</h2>");
    expect(html).toContain("With MAX&#x27;s PM. Desk data as of Dec 18, 09:30. $0.21 of the $3.00 limit used.");
    expect(html).toContain(NOTHING_TRADES);
    expect(html).toContain(EMPTY_LINE_WORLD.replace(/'/g, "&#x27;"));
    expect(html).toContain(">Make A Plan<");
    expect(html).toContain(">Start A New Chat<");
  });

  it("renders the PM's text, its thinking, the refusal and the fallback lines", () => {
    const html = render(talkState({ items: transcript([...answered, { type: "user", kind: "message", text: "x" }, refused, fellBack]) }));
    expect(html).toContain("<b>FRO</b>");
    expect(html).toContain("How The PM Thought");
    expect(html).toContain("The PM declined to answer this. Reason given: cyber.");
    expect(html).toContain("Answered by Claude Opus 4.8 after a fallback.");
  });

  it("shows the live thinking while a plan is written", () => {
    const html = render(talkState({ items: transcript(answered), running: true, makingPlan: true, thinking: "Turning the 20% cap into a limit." }));
    expect(html).toContain("The PM Is Writing The Plan");
    expect(html).toContain("Turning the 20% cap into a limit.");
    expect(html).toMatch(/class="lm-btn pri send"[^>]*disabled/);
  });

  it("shows the plan card for a draft, and the approval after it", () => {
    const html = render(talkState({ items: transcript(drafted), draft: latestDraft(drafted) }));
    expect(html).toContain("The PM&#x27;s Plan For The Next Run");
    expect(html).toContain(">Approve And Analyze<");
    const done = render(talkState({ items: transcript(drafted), approved: {} as never }));
    expect(done).toContain("<b>Plan Approved</b> It will steer the next Analyze.");
  });
});

describe("PlanCardWorldView", () => {
  const draft = latestDraft(drafted)!.draft!;
  const card = (value = editablePlan(draft), analyzing = false) =>
    renderToStaticMarkup(<PlanCardWorldView value={value} onChange={vi.fn()} onApprove={vi.fn()} onApproveAnalyze={vi.fn()} analyzing={analyzing} approving={false} approveError={null} />);

  it("validation blocks Approve and says why", () => {
    const html = card({ ...editablePlan(draft), goals: [{ text: "Buy", tickers: "12AB" }] });
    expect(html).toMatch(/class="lm-btn pri approve"[^>]*disabled/);
    expect(html).toContain("Goal 1: “12AB” is not a ticker.");
  });

  it("holds Approve And Analyze while a run is going", () => {
    const html = card(editablePlan(draft), true);
    expect(html).toMatch(/class="lm-btn approve-analyze"[^>]*disabled/);
    expect(html).toContain(ANALYZE_BUSY_LINE);
  });
});
