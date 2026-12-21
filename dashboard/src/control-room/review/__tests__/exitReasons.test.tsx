import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { ReviewedAction } from "../../lib/types";
import ProposalRow from "../ProposalRow";
import { EXIT_REASON_LABELS, REASON_NOT_GIVEN, exitReasonLabel } from "../exitReasons";

const text = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");

const row = (action_type: string, exit_reason?: string | null) =>
  ({
    original: { proposal_id: "p1", ticker: "ABC", action_type, shares: 10, price: 5, stop_loss: action_type === "BUY" ? 4 : null, take_profit: action_type === "BUY" ? 7 : null },
    decision: "APPROVE", ai_reasoning: "why", confidence: 0.5, exit_reason,
  }) as unknown as ReviewedAction;

const render = (r: ReviewedAction, phone: boolean) =>
  text(renderToStaticMarkup(
    <ProposalRow r={r} row={undefined} locked={false} dependent={false} fundCut={false} expanded={false}
      onToggleWhy={vi.fn()} dispatch={vi.fn()} phone={phone} />,
  ));

describe("exit reason labels", () => {
  it("reads each reason in plain words", () => {
    expect(exitReasonLabel("stop_hit")).toBe("Stop hit");
    expect(exitReasonLabel("thesis_broken")).toBe("Thesis broken");
    expect(exitReasonLabel("lock_gains")).toBe("Trim to lock gains");
    expect(exitReasonLabel("make_room")).toBe("Make room for a buy");
    expect(exitReasonLabel("risk_flag")).toBe("Agreeing with a risk flag");
    expect(exitReasonLabel("mandate_drift")).toBe("No longer fits the mandate");
    expect(exitReasonLabel("sprint_close_out")).toBe("Sprint close-out");
    expect(exitReasonLabel("risk_layer")).toBe("Flagged by the risk layer");
  });

  it("says the reason was not given for a missing or unknown one", () => {
    for (const v of [undefined, null, "", "because", "STOP_HIT"]) expect(exitReasonLabel(v)).toBe("Reason not given");
    expect(REASON_NOT_GIVEN).toBe("Reason not given");
  });
});

describe.each([false, true])("trade row reason (phone=%s)", (phone) => {
  it.each(Object.entries(EXIT_REASON_LABELS))("shows %s on a sell", (id, label) => {
    expect(render(row("SELL", id), phone)).toContain(`· ${label}`);
  });
  it("shows 'Reason not given' on a sell with none", () => {
    expect(render(row("SELL"), phone)).toContain("· Reason not given");
    expect(render(row("SELL", null), phone)).toContain("· Reason not given");
  });
  it("shows nothing on a buy", () => {
    const t = render(row("BUY", "thesis_broken"), phone);
    expect(t).not.toContain("Thesis broken");
    expect(t).not.toContain("Reason not given");
  });
});
