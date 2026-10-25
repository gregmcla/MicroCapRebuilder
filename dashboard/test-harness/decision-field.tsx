import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "../src/index.css";
import "../src/control-room/control-room.css";
import DecisionField from "../src/control-room/observatory/DecisionField";
import {
  fixtureProps,
  fixtureStages,
  fixtureTrace,
} from "../src/control-room/observatory/__tests__/fieldFixtures";

export default function Harness() {
  const [fixtureEpoch] = useState(() => Date.now());
  const [step, setStep] = useState(7);
  const [auto, setAuto] = useState(false);
  const [scenario, setScenario] = useState("standard");
  const [mentionStep, setMentionStep] = useState(0);
  useEffect(() => {
    if (!auto) return;
    const timer = setTimeout(() => {
      if (step >= 7) setAuto(false);
      else setStep((s) => s + 1);
    }, 2100);
    return () => clearTimeout(timer);
  }, [step, auto]);
  const props = fixtureProps(step);
  // Rebase only the fixture clock so elapsed is representative in the browser.
  if (props.progress)
    props.progress.started_at = new Date(
      fixtureEpoch - (props.progress.elapsed_ms ?? 0),
    ).toISOString();
  if (scenario === "failed") {
    props.running = false;
    props.failed = true;
    props.packet = undefined;
    props.trace = undefined;
    props.progress = {
      ...props.progress,
      status: "failed",
      stages: [
        ...fixtureStages.slice(0, 6),
        {
          name: "failed",
          at_ms: 49000,
          payload: { error: "Fixture provider disconnected." },
        },
      ],
    };
  }
  if (scenario === "hold") {
    props.running = false;
    props.packet = undefined;
    props.trace = {
      ...fixtureTrace,
      final_summary: { total_proposed: 0 },
      steps: [
        {
          step_name: "ai_allocator_parse",
          journal_draft: "Hold the current book. No new proposal is justified.",
        },
        { step_name: "ai_allocator_validate", validations: [] },
      ],
    };
    props.progress = {
      ...props.progress,
      status: "complete",
      thinking: "",
      stages: [
        ...fixtureStages.slice(0, 6),
        {
          name: "done",
          at_ms: 90000,
          payload: { trace_id: "fixture-trace", proposed: 0 },
        },
      ],
    };
  }
  if (scenario === "quiet") {
    props.running = true;
    props.packet = undefined;
    props.trace = undefined;
    props.progress = {
      ...props.progress,
      status: "running",
      stages: fixtureStages.slice(0, 6),
      thinking: "",
      output_chars: 0,
    };
  }
  if (scenario === "mentions") {
    props.running = true;
    props.packet = undefined;
    props.trace = undefined;
    const sentences = [
      "ALFA has a catalyst worth considering. ",
      "Compare ALFA with HOLD-A before committing capital. ",
      "HOLD-B and BRVO have different risks. ",
      "Return to ALFA and HOLD-A for the final comparison. ",
    ];
    props.progress = {
      ...props.progress,
      started_at: new Date(fixtureEpoch).toISOString(),
      status: "running",
      stages: fixtureStages.slice(0, 6),
      thinking: sentences.slice(0, mentionStep + 1).join(""),
    };
    props.watchlist = {
      total: 3,
      candidates: ["ALFA", "BRVO", "HOLD-A"].map((ticker) => ({
        ticker,
        score: 80,
        sector: "Fixture",
        source: "fixture",
        notes: "Synthetic",
        added_date: "2026-09-06",
      })),
    };
  }
  if (scenario === "seven") {
    // Synthetic density check shaped like a full-deployment run: seven buys,
    // long reasons, several notes, a short provider summary.
    const names = ["ALFA", "BRVO", "CRWN", "DLTA", "ECHO", "FLNT", "GOLF"];
    const reason = (t: string) =>
      `${t} sample reasoning: the dated catalyst is inside the holding window, the stop sits below the last higher low, and the size keeps the loss at the stop under the configured risk budget. Principal risk is a sector-wide reversal; invalidated by a close below the stop.`;
    const buys = names.map((t, i) => ({
      _proposal_id: `fx-${t}`,
      ticker: t,
      shares: 100 + i * 20,
      price: 90 - i * 6,
      reasoning: reason(t),
    }));
    props.progress = {
      ...props.progress,
      thinking:
        "Short provider summary: ALFA and BRVO lead the board; CRWN adds a second driver. Sizing to conviction.",
    };
    props.trace = {
      ...fixtureTrace,
      final_summary: { total_proposed: 7 },
      steps: [
        {
          step_name: "ai_allocator_call",
          raw_response: JSON.stringify({
            portfolio_thesis:
              "Sample thesis: deploy most of the cash across seven names with dated catalysts, led by ALFA and BRVO. Every stop keeps the loss under the risk budget, and the three energy names together stay under half the book.",
            decision_notes: [1, 2, 3, 4].map((n) => ({
              subject: `Sample note ${n}`,
              hypothesis: "Sample hypothesis about a shared driver across the energy names.",
              watch_condition: "Sample watch condition.",
              invalidation: "Sample invalidation.",
            })),
          }),
          finish_reason: "end_turn",
          duration_ms: 212000,
        },
        { step_name: "ai_allocator_parse", parsed_buys: buys },
        {
          step_name: "ai_allocator_validate",
          validations: buys.map((b, i) => ({
            proposal_id: b._proposal_id,
            ticker: b.ticker,
            action_type: "BUY",
            shares: b.shares,
            price: b.price,
            accepted: i !== 6,
            ...(i === 6 ? { rejection_reason: "Sample cap breach." } : {}),
          })),
        },
      ],
    };
    props.packet = {
      ...props.packet!,
      summary: { total_proposed: 7, approved: 6, modified: 0, vetoed: 1, can_execute: true },
      approved: buys.slice(0, 6).map((b) => ({
        original: {
          proposal_id: b._proposal_id,
          ticker: b.ticker,
          action_type: "BUY",
          shares: b.shares,
          price: b.price,
          stop_loss: null,
          take_profit: null,
        },
        decision: "APPROVE",
        ai_reasoning: "Sample.",
        confidence: 80,
      })),
    };
  }
  if (scenario === "sealing") {
    props.running = false;
    props.sealing = true;
    props.packet = undefined;
    props.trace = undefined;
  }
  return (
    <div className="cr-root">
      <div
        style={{
          display: "flex",
          flexWrap: "wrap",
          alignItems: "center",
          gap: 12,
          padding: 12,
          borderBottom: "1px solid var(--line)",
          color: "var(--signal)",
          fontFamily: "var(--mono)",
          fontSize: 11,
        }}
      >
        <b>FIXTURE QA · NO LIVE CONNECTION</b>
        <button
          onClick={() => {
            setScenario("standard");
            setStep(0);
            setAuto(true);
          }}
        >
          Play fixture
        </button>
        <button
          onClick={() => {
            setAuto(false);
            setStep(7);
            setScenario("standard");
          }}
        >
          Complete
        </button>
        <label>
          Scenario{" "}
          <select
            value={scenario}
            onChange={(e) => {
              setAuto(false);
              setScenario(e.target.value);
            }}
            style={{
              color: "var(--ink)",
              background: "var(--panel)",
              padding: 5,
            }}
          >
            <option value="standard">Standard</option>
            <option value="seven">Seven trades</option>
            <option value="quiet">Quiet PM</option>
            <option value="mentions">Streaming mentions</option>
            <option value="hold">Hold</option>
            <option value="failed">Failure</option>
            <option value="sealing">Packet delay</option>
          </select>
        </label>
        {scenario === "mentions" && (
          <button
            onClick={() => setMentionStep((s) => Math.min(3, s + 1))}
            disabled={mentionStep === 3}
          >
            Next PM receipt
          </button>
        )}
        <span>Stage {step + 1}/8</span>
      </div>
      <DecisionField key={`${scenario}:${fixtureEpoch}`} {...props} />
    </div>
  );
}
if (import.meta.env.DEV)
  createRoot(document.getElementById("root")!).render(<Harness />);
