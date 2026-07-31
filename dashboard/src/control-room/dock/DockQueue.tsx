/** Decision Dock (queue mode) — port of b-common.js dockQueue().
 *  Summary + CTA always visible; the batch list scrolls; the live-cycle panel
 *  is real pipeline state, never fiction. */

import { useMemo, useState } from "react";
import { useObligations, usePending, useAnalyzeProgress } from "../lib/hooks";
import type { Obligation, PendingSlot, ReviewedAction } from "../lib/types";
import { age, num, usd } from "../lib/format";
import { to } from "../router";

function itemHref(o: Obligation): string {
  if (o.kind === "pending_batch") return to.review(o.portfolio_id);
  if (o.kind === "analysis_running") return to.observatory(o.portfolio_id);
  return to.desk(o.portfolio_id);
}

function itemLed(o: Obligation): string {
  if (o.kind === "analysis_running") return "led info";
  if (o.kind === "pending_batch") return "led warn pulse";
  return "led warn";
}

function rowsOf(slot: PendingSlot | undefined): ReviewedAction[] {
  if (!slot || slot.pending === false) return [];
  return [...(slot.approved ?? []), ...(slot.modified ?? [])];
}

function BatchLine({ r }: { r: ReviewedAction }) {
  const o = r.original;
  const isBuy = o.action_type === "BUY";
  const shares = r.modified_shares ?? o.shares;
  return (
    <div
      style={{
        display: "flex",
        gap: 10,
        alignItems: "baseline",
        padding: "4.5px 0",
        borderBottom: "1px solid rgba(39,46,56,0.5)",
      }}
    >
      <span
        className={"act " + (isBuy ? "b" : "s")}
        style={{ fontSize: 10, fontWeight: 700, color: isBuy ? "var(--green)" : "var(--red)", width: 34 }}
      >
        {o.action_type}
      </span>
      <span style={{ fontWeight: 600, fontSize: 12.5 }}>{o.ticker}</span>
      <span className="mono" style={{ fontSize: 10.5, color: "var(--ink-3)" }}>
        {num(shares)} @ {o.price.toFixed(2)}
      </span>
      <span className="mono" style={{ marginLeft: "auto", fontSize: 11, color: "var(--ink-2)" }}>
        {usd(shares * o.price, { compact: true })}
      </span>
    </div>
  );
}

function LiveCycle({ pid, name }: { pid: string; name: string }) {
  const { data: prog } = useAnalyzeProgress(pid, true);
  const stages = prog?.stages ?? [];
  const has = (n: string) => stages.some((s) => s.name === n);
  const scored = stages.find((s) => s.name === "scan_scored" || s.name === "scored");
  const scoredN = (scored?.payload?.scored as number) ?? (scored?.payload?.total_scored as number);
  const reading = has("pm_reading");
  const decided = has("pm_decided") || has("done");
  const promptChars = stages.find((s) => s.name === "pm_reading")?.payload?.prompt_char_count as
    | number
    | undefined;
  return (
    <div className="livecycle">
      <div className="lch">
        <b>{name} — live cycle</b>
        <span className="mono">real pipeline state, never fiction</span>
      </div>
      <div className="st">
        <span className={"m " + (has("books_loaded") ? "ok" : "wait")}>
          {has("books_loaded") ? "✓" : "○"}
        </span>
        <span>Watchlist fresh · books loaded · stops checked</span>
      </div>
      <div className="st">
        <span className={"m " + (scored ? "ok" : "wait")}>{scored ? "✓" : "○"}</span>
        <span>Board scored{scoredN ? ` ${num(scoredN)}` : ""} · gates run</span>
      </div>
      <div className="st">
        <span className={"m " + (decided ? "ok" : reading ? "run" : "wait")}>
          {decided ? "✓" : reading ? "●" : "○"}
        </span>
        <span>
          PM reading{promptChars ? ` — ${num(promptChars)}-char prompt` : ""}
          {prog?.output_chars ? ` · ${num(prog.output_chars)} chars written` : ""}
        </span>
      </div>
      <div className="st">
        <span className={"m " + (has("done") ? "ok" : "wait")}>{has("done") ? "✓" : "○"}</span>
        <span>Parse → validate → this dock</span>
      </div>
      <a className="openlink" href={to.observatory(pid)}>
        OPEN THE ANALYZE SCREEN →
      </a>
    </div>
  );
}

export default function DockQueue({
  selectedPid,
  defaultCollapsed = false,
}: {
  selectedPid?: string | null;
  defaultCollapsed?: boolean;
}) {
  const [collapsed, setCollapsed] = useState(
    () =>
      defaultCollapsed ||
      (typeof window !== "undefined" && window.matchMedia("(max-width: 1180px)").matches),
  );
  const { data: obligations } = useObligations();
  const items = obligations?.items ?? [];
  const running = items.find((o) => o.kind === "analysis_running");
  const batches = items.filter((o) => o.kind === "pending_batch");
  const primary = batches[0] ?? null;
  const { data: slot } = usePending(primary?.portfolio_id ?? null);
  const rows = useMemo(() => rowsOf(slot), [slot]);
  const sells = rows.filter((r) => r.original.action_type === "SELL");
  const buys = rows.filter((r) => r.original.action_type === "BUY");

  const openCount = batches.length + items.filter((o) => o.kind !== "pending_batch" && o.kind !== "analysis_running").length;
  const thesis = slot?.portfolio_thesis || null;

  if (collapsed) {
    return (
      <aside className="dock collapsed" aria-label="Decision dock, collapsed">
        <button
          type="button"
          className="dock-collapsed-control"
          onClick={() => setCollapsed(false)}
          aria-label={`Open Decision Dock${openCount ? `, ${openCount} items` : ""}`}
        >
          <span>Decision Dock</span>
          <b>{openCount}</b>
        </button>
      </aside>
    );
  }

  return (
    <aside className="dock" aria-label="Decision dock">
      <div className="dockhead">
        <h2>Decision Dock</h2>
        <span className="count">
          {openCount} OPEN{running ? " · ANALYSIS RUNNING" : ""}
        </span>
        <button
          type="button"
          className="dock-toggle"
          onClick={() => setCollapsed(true)}
          aria-label="Collapse Decision Dock"
        >
          Collapse
        </button>
      </div>
      <div className="dockitems">
        {items.slice(0, 4).map((o) => (
          <a
            key={o.kind + o.portfolio_id}
            className={"dockitem" + (selectedPid === o.portfolio_id && o.kind === "pending_batch" ? " sel" : "")}
            href={itemHref(o)}
          >
            <span className={itemLed(o)} aria-hidden="true"></span>
            <span>
              <span className="t1">{o.headline}</span>
              <br />
              <span className="t2">{o.detail}</span>
            </span>
            <span className="age">{o.age_s != null ? age(o.age_s) : "—"}</span>
          </a>
        ))}
        {items.length === 0 ? (
          <div className="dockitem" aria-disabled="true">
            <span className="led ok" aria-hidden="true"></span>
            <span>
              <span className="t1">Nothing awaits you</span>
              <br />
              <span className="t2">no pending batches, no degraded scans, no frozen quotes</span>
            </span>
            <span className="age"></span>
          </div>
        ) : null}
      </div>
      {running && !primary ? (
        <div className="dockbody">
          <LiveCycle pid={running.portfolio_id} name={running.name.toUpperCase()} />
          <p className="docknote">
            When validation completes, {running.name.toUpperCase()}&rsquo;s proposed trades land here
            as an <b>undecided</b> batch — every line needs your explicit approve or reject before
            execution can be armed.
          </p>
        </div>
      ) : primary ? (
        <>
          <div className="dockbody" style={{ display: "flex", flexDirection: "column", overflow: "hidden" }}>
            <div className="batchsum">
              <b>{primary.name.toUpperCase()} asks:</b>{" "}
              {thesis ? thesis : `${sells.length} sells fund ${buys.length} buys.`}{" "}
              <b>Every proposed trade starts undecided.</b>
            </div>
            <div className="docklist">
              {sells.length ? (
                <>
                  <div className="groupmicro" style={{ marginTop: 2 }}>
                    Sells — executed first
                  </div>
                  {sells.map((r) => (
                    <BatchLine key={r.original.proposal_id} r={r} />
                  ))}
                </>
              ) : null}
              {buys.length ? (
                <>
                  <div className="groupmicro">Buys — funded by the sells</div>
                  {buys.map((r) => (
                    <BatchLine key={r.original.proposal_id} r={r} />
                  ))}
                </>
              ) : null}
            </div>
          </div>
          <div className="dockfoot">
            <a
              href={to.review(primary.portfolio_id)}
              style={{
                display: "block",
                textAlign: "center",
                padding: 11,
                background: "var(--amber)",
                color: "#17110A",
                borderRadius: 3,
                fontSize: 12.5,
                fontWeight: 700,
                letterSpacing: "0.09em",
              }}
            >
              OPEN TRADE REVIEW — DECIDE EACH →
            </a>
            <p className="docknote">
              Full reasoning, validator record and feasibility math live in Trade Review. Only your
              commit executes.
            </p>
          </div>
        </>
      ) : (
        <div className="dockbody">
          {running ? (
            <LiveCycle pid={running.portfolio_id} name={running.name.toUpperCase()} />
          ) : (
            <p className="docknote">
              Proposed trades land here when an analysis completes. Nothing is awaiting review right
              now — the fleet is nominal or its exceptions are listed above.
            </p>
          )}
        </div>
      )}
    </aside>
  );
}
