// The Operations window: System, Record, Desk Performance, Latest PM Calls. Real readings only.
import { useQueries, useQuery } from "@tanstack/react-query";
import { useMemo, useRef, useState } from "react";
import { setWorldOn } from "./worldSwitch";
import { useIntegrity } from "../chrome/useIntegrity";
import { crApi } from "../lib/api";
import { pct, usd } from "../lib/format";
import { sliceByRange } from "../lib/range";
import { useFleetHealth, useMarketView, useObligations, useOperatorHealth, useSystemEvents, useSystemLogs } from "../lib/hooks";
import type { Obligation } from "../lib/types";
import {
  eventRows,
  filterOperations,
  jobLabel,
  marketViewHealth,
  pipelineRows,
  scopedMarketViews,
  type OperationsStream,
} from "../operations/derive";
import { useFleetTradeRows } from "../operations/useFleetTrades";
import { to } from "../router";
import type { SceneDesk } from "./engine/scene";

type Tab = "system" | "record" | "race" | "calls";
const titleCase = (s: string) => s.toLowerCase().replace(/_/g, " ").replace(/\b[a-z]/g, (c) => c.toUpperCase());
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const shortD = (s: string | null | undefined) => (s && s.length >= 10 ? `${MON[+s.slice(5, 7) - 1]} ${+s.slice(8, 10)}` : "");
const clock = (s: string | null | undefined) => {
  const m = String(s ?? "").match(/[T ](\d\d):(\d\d)/);
  if (!m) return "";
  let h = +m[1];
  const ap = h >= 12 ? "PM" : "AM";
  h = h % 12 || 12;
  return `${h}:${m[2]} ${ap}`;
};
const STREAMS: [OperationsStream, string][] = [
  ["ALL", "All"],
  ["TRADES", "Trades"],
  ["ANALYZE", "Analyze"],
  ["EXECUTE", "Execute"],
  ["SCAN", "Scan"],
  ["BOOKS", "Books"],
  ["MAINT", "Maintenance"],
  ["WARNINGS", "Warnings"],
];

function SystemTab({ obligations, desks }: { obligations: Obligation[]; desks: SceneDesk[] }) {
  const lights = useIntegrity();
  const operator = useOperatorHealth();
  const fleet = useFleetHealth();
  const market = useMarketView();
  const logs = useSystemLogs();
  const oblQ = useObligations();
  const narrative = useQuery({ queryKey: ["cr", "operational-narrative"], queryFn: () => crApi.systemNarrative(), enabled: false, retry: false, meta: { silentError: true } });
  const md = operator.data?.market_data;
  const mt = operator.data?.maintenance;
  const jf = operator.data?.journal_finalizations;
  return (
    <>
      <div className="lm-lights">
        {lights.map((l) => (
          <div key={l.key} className={l.led === "ok" ? "" : "bad"}>
            <b>{titleCase(l.key)}</b>
            <span>{l.pending ? "Reading…" : l.led === "ok" ? "OK" : l.led === "fault" ? "Fault" : "Needs A Look"}</span>
            <p>{l.detail.join(" ")}</p>
          </div>
        ))}
      </div>
      <h3>Needs Attention</h3>
      {oblQ.isLoading ? (
        <p className="lm-empty">Reading…</p>
      ) : oblQ.isError && !oblQ.data ? (
        <p className="lm-empty">Attention list unavailable.</p>
      ) : obligations.length ? (
        obligations.map((o) => (
          <p key={`${o.kind}:${o.portfolio_id}`} className="lm-warn">
            <b>{o.name}: {titleCase(o.headline.split(" · ")[0].replace(/^⚠\s*/, ""))}</b> {o.detail}
          </p>
        ))
      ) : (
        <p className="lm-empty">Nothing needs attention.</p>
      )}
      <div className="lm-two">
        <div>
          <h3>Market Data</h3>
          {md ? (
            <>
              <div className="lm-stats">
                <div><b>{titleCase(md.status)}</b><span>Status</span></div>
                <div><b>{md.coverage_pct != null ? (md.coverage_pct * 100).toFixed(1) + "%" : "Unavailable"}</b><span>Coverage</span></div>
                <div><b>{md.quarantined.toLocaleString("en-US")}</b><span>Quarantined</span></div>
              </div>
              <p className="lm-lead">{md.reason}</p>
            </>
          ) : (
            <p className="lm-empty">{operator.isError ? "Operator health unavailable." : "Reading…"}</p>
          )}
        </div>
        <div>
          <h3>Working Memory</h3>
          {jf ? (
            <div className="lm-stats">
              <div><b>{jf.pending}</b><span>Write-Ups Owed</span></div>
              <div><b>{jf.degraded}</b><span>Degraded</span></div>
            </div>
          ) : (
            <p className="lm-empty">{operator.isLoading ? "Reading…" : "Journal health source missing."}</p>
          )}
        </div>
      </div>
      <h3>Market View</h3>
      {market.data ? (
        <table className="lm-tb">
          <thead>
            <tr><th>Benchmark</th><th>Desks</th><th>Trend</th><th>Risk Weather</th><th>Status</th><th>Input</th></tr>
          </thead>
          <tbody>
            {scopedMarketViews(market.data, null).map((v) => (
              <tr key={v.symbol}>
                <td>{v.symbol}</td>
                <td>{v.desks.map((id) => desks.find((d) => d.id === id)?.name ?? id).join(", ")}</td>
                <td>{v.status === "OK" && v.trend ? titleCase(v.trend) : ""}</td>
                <td>{v.status === "OK" && v.weather ? titleCase(v.weather) : ""}</td>
                <td className={v.status === "OK" ? "" : "amb"}>{v.status === "OK" ? "Known" : "Unknown"}</td>
                <td>{marketViewHealth(v)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="lm-empty">{market.isError ? "Market view unavailable." : "Reading…"}</p>
      )}
      <h3>Scan Provenance</h3>
      <table className="lm-tb">
        <thead>
          <tr><th>Desk</th><th>Status</th><th className="r">Universe</th><th className="r">Board</th><th className="r">Real-Bar Coverage</th><th className="r">Last Completed</th></tr>
        </thead>
        <tbody>
          {desks.map((d) => {
            const h = fleet.data?.desks.find((q) => q.portfolio_id === d.id);
            return (
              <tr key={d.id}>
                <td style={{ color: d.text }}>{d.name}</td>
                <td className={h?.degraded ? "amb" : ""}>{h ? (h.degraded ? "Degraded" : "Healthy") : fleet.isLoading ? "Reading…" : fleet.isError ? "Unavailable" : ""}</td>
                <td className="r">{h?.universe?.toLocaleString("en-US") ?? ""}</td>
                <td className="r">{h?.board?.toLocaleString("en-US") ?? ""}</td>
                <td className="r">{h?.coverage_pct != null ? `${Math.round(h.coverage_pct <= 1.5 ? h.coverage_pct * 100 : h.coverage_pct)}%` : ""}</td>
                <td className="r">{h?.finished_at ? `${shortD(h.finished_at)}, ${clock(h.finished_at)}` : ""}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <h3>Maintenance</h3>
      <div className="lm-ro"><span>Last Run</span><b>{mt?.finished_at ? `${shortD(mt.finished_at)}, ${clock(mt.finished_at)}, ${titleCase(mt.status)}` : operator.isLoading ? "Reading…" : "Not Recorded"}</b></div>
      {(mt?.tasks ?? []).map((t) => (
        <div key={t.name} className="lm-ro"><span>{titleCase(t.name)}</span><b style={{ fontWeight: 450 }}>{t.reason}</b></div>
      ))}
      <h3>{logs.data ? `Pipeline, Last ${logs.data.days.length} Days` : "Pipeline"}</h3>
      {logs.isLoading ? <p className="lm-empty">Reading…</p> : null}
      {logs.isError && !logs.data ? <p className="lm-empty">Pipeline log unavailable.</p> : null}
      <table className="lm-tb">
        <thead><tr><th>Date</th><th>Scan</th><th>Execute</th><th>Midday Update</th><th>Close Update</th></tr></thead>
        <tbody>
          {(logs.data?.days ?? []).slice(0, 7).map((q) => (
            <tr key={q.date}>
              <td>{shortD(q.date)}</td>
              <td title={q.pipeline.scan?.reason}>{jobLabel(q.pipeline.scan)}</td>
              <td title={q.pipeline.execute?.reason}>{jobLabel(q.pipeline.execute)}</td>
              <td title={q.pipeline.update_midday?.reason}>{jobLabel(q.pipeline.update_midday)}</td>
              <td title={q.pipeline.update_close?.reason}>{jobLabel(q.pipeline.update_close)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <h3>Operational Briefing</h3>
      <p className="lm-lead">Generated on demand, never by opening this page.</p>
      <button type="button" className="lm-btn" disabled={narrative.isFetching} onClick={() => narrative.refetch()}>
        {narrative.isFetching ? "Generating…" : "Generate Briefing"}
      </button>
      {narrative.isError ? <p className="lm-warn"><b>Briefing Unavailable</b> The underlying ledgers remain live.</p> : null}
      {narrative.data?.narrative ? <p className="lm-lead" style={{ whiteSpace: "pre-wrap" }}>{narrative.data.narrative}</p> : null}
      <div className="lm-classic">
        <h3>This View</h3>
        <p className="lm-lead">The old dashboard is still here, with everything in it.</p>
        <button
          type="button"
          className="lm-btn"
          onClick={() => {
            setWorldOn(false);
            location.reload();
          }}
        >
          Open Classic View
        </button>
      </div>
    </>
  );
}

function RecordTab({ desks }: { desks: SceneDesk[] }) {
  const events = useSystemEvents();
  const logs = useSystemLogs();
  const [stream, setStream] = useState<OperationsStream>("ALL");
  // Trades live in each desk's ledger, so that stream reads them from there.
  const trades = useFleetTradeRows(useMemo(() => desks.map((d) => d.id), [desks]), stream === "TRADES");
  const rows = useMemo(
    () => filterOperations([...eventRows(events.data ?? []), ...pipelineRows(logs.data?.days ?? []), ...trades.rows], stream, null),
    [events.data, logs.data?.days, trades.rows, stream],
  );
  // Rows come from several sources; "no records" is only true once all of them have answered.
  const loading = events.isLoading || logs.isLoading || trades.loading;
  return (
    <>
      <div className="lm-fline">
        <div className="lm-seg">
          {STREAMS.map(([k, l]) => (
            <button key={k} type="button" aria-current={stream === k} onClick={() => setStream(k)}>{l}</button>
          ))}
        </div>
      </div>
      {events.isError ? <p className="lm-warn"><b>Event Ledger Unavailable</b> Try again in a moment.</p> : null}
      {trades.failed ? <p className="lm-warn"><b>Some Ledgers Unavailable</b> Those desks’ trades are missing from this list.</p> : null}
      {rows.length ? (
        rows.slice(0, 200).map((r) => {
          const d = desks.find((q) => q.id === r.portfolioId);
          return (
            <div key={r.id} className={`lm-rec ${r.level === "ok" ? "" : "w"}`}>
              <span className="rt">{shortD(r.ts)}, {clock(r.ts)}</span>
              <span className="rd" style={{ color: d?.text ?? "var(--ink3)" }}>{d?.name ?? "Fleet"}</span>
              <span className="rk">{titleCase(r.stream)}</span>
              <span className="rx">{r.headline}{r.detail ? `, ${r.detail}` : ""}</span>
            </div>
          );
        })
      ) : loading ? (
        <p className="lm-empty">Reading the records…</p>
      ) : (
        <p className="lm-empty">No records match this view.</p>
      )}
    </>
  );
}

function RaceTab({ desks }: { desks: SceneDesk[] }) {
  const [range, setRange] = useState<"1M" | "3M" | "6M" | "All">("3M");
  const curves = useQueries({ queries: desks.map((d) => ({ queryKey: ["cr", "equity-curve", d.id], queryFn: () => crApi.equityCurve(d.id), staleTime: 300_000 })) });
  // Ranges count calendar time back from the latest session of any desk. Counting rows let a desk that
  // stopped snapshotting in August pull a 1M axis back to Aug 31.
  const latest = curves.reduce((a, c) => (c.data?.points ?? []).reduce((b, p) => (p.date > b ? p.date : b), a), "");
  const lines = desks
    .map((d, i) => {
      const pts = sliceByRange(curves[i]?.data?.points ?? [], range === "All" ? "ALL" : range, latest || undefined);
      const s0 = pts[0]?.total_equity ?? 1;
      return { d, pts: pts.map((p) => [p.date, (p.total_equity / s0 - 1) * 100] as const) };
    })
    .filter((l) => l.pts.length > 1);
  const dates = [...new Set(lines.flatMap((l) => l.pts.map((q) => q[0])))].sort();
  const box = useRef<HTMLDivElement>(null);
  const [hov, setHov] = useState<number | null>(null);
  if (!dates.length) return <p className="lm-empty">{curves.some((c) => c.isLoading) ? "Reading…" : "No history yet."}</p>;
  const ix = new Map(dates.map((t, i) => [t, i]));
  const vals = lines.flatMap((l) => l.pts.map((q) => q[1]));
  const lo = Math.min(...vals, 0);
  const hi = Math.max(...vals, 0);
  const rg = hi - lo || 1;
  const W = 1000;
  const H = 300;
  const X = (i: number) => (i / Math.max(dates.length - 1, 1)) * W;
  const Y = (v: number) => H - 8 - ((v - lo) / rg) * (H - 16);
  const hd = hov != null ? dates[hov] : null;
  return (
    <>
      <div className="lm-fline">
        <div className="lm-seg">
          {(["1M", "3M", "6M", "All"] as const).map((r) => (
            <button key={r} type="button" aria-current={range === r} onClick={() => setRange(r)}>{r}</button>
          ))}
        </div>
      </div>
      <div
        ref={box}
        className="lm-rc"
        onPointerMove={(e) => {
          const r = box.current?.getBoundingClientRect();
          if (r) setHov(Math.round(Math.min(Math.max((e.clientX - r.left) / r.width, 0), 1) * (dates.length - 1)));
        }}
        onPointerLeave={() => setHov(null)}
      >
        <svg style={{ height: 300 }} viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label="Return since start for each desk">
          <line x1="0" x2={W} y1={Y(0)} y2={Y(0)} stroke="rgba(255,255,255,.2)" vectorEffect="non-scaling-stroke" />
          {lines.map((l) => (
            <polyline key={l.d.id} points={l.pts.map((q) => `${X(ix.get(q[0]) ?? 0).toFixed(1)},${Y(q[1]).toFixed(1)}`).join(" ")} fill="none" stroke={l.d.hue} strokeWidth="1.9" vectorEffect="non-scaling-stroke" />
          ))}
        </svg>
        {hov != null ? <i className="lm-rcx" style={{ left: `${(hov / Math.max(dates.length - 1, 1)) * 100}%`, opacity: 1 }} /> : null}
        {hd ? (
          <div className="lm-rct" style={{ left: `${Math.min(Math.max(((hov ?? 0) / Math.max(dates.length - 1, 1)) * 100, 14), 86)}%`, opacity: 1 }}>
            <b>{shortD(hd)}</b>
            {lines
              .map((l) => ({ l, v: l.pts.find((q) => q[0] === hd)?.[1] }))
              .filter((q) => q.v != null)
              .sort((a, b) => (b.v ?? 0) - (a.v ?? 0))
              .map((q) => (
                <div key={q.l.d.id}><span style={{ color: q.l.d.text }}>{q.l.d.name}</span> {pct(q.v ?? 0, { dp: 1 })}</div>
              ))}
          </div>
        ) : null}
        <div className="lm-cvl"><span>{shortD(dates[0])}</span><span>Return Over This Range Of History</span><span>{shortD(dates[dates.length - 1])}</span></div>
      </div>
      <div className="lm-stats" style={{ marginTop: 14 }}>
        {desks.map((d) => (
          <div key={d.id}><b style={{ color: d.text, fontSize: 16 }}>{d.name}</b><span>{usd(d.equity)}</span></div>
        ))}
      </div>
    </>
  );
}

function CallsTab({ desks }: { desks: SceneDesk[] }) {
  const calls = useQueries({ queries: desks.map((d) => ({ queryKey: ["cr", "latest-call", d.id], queryFn: () => crApi.latestCall(d.id), staleTime: 60000, meta: { silentError: true } })) });
  const rows = desks
    .map((d, i) => ({ d, c: calls[i]?.data }))
    .sort((a, b) => String(b.c?.timestamp ?? "").localeCompare(String(a.c?.timestamp ?? "")));
  return (
    <>
      {rows.map(({ d, c }) => (
        <div key={d.id} className="lm-call">
          <div style={{ display: "flex", justifyContent: "space-between", gap: 12 }}>
            <b style={{ color: d.text, fontSize: 16, fontWeight: 600 }}>{d.name}</b>
            <a href={to.desk(d.id)} style={{ color: "var(--ink)", fontSize: 14.5 }}>Open Desk</a>
          </div>
          <div style={{ fontSize: 14, color: "var(--ink2)" }}>{c?.timestamp ? `${shortD(c.timestamp)}, ${clock(c.timestamp)}` : "No Run Yet"}</div>
          {c?.thesis ? <p>{c.thesis}</p> : null}
        </div>
      ))}
    </>
  );
}

export default function OperationsWindow({ desks, obligations, onClose }: { desks: SceneDesk[]; obligations: Obligation[]; onClose(): void }) {
  const [tab, setTab] = useState<Tab>("system");
  return (
    <div className="lm-win" role="dialog" aria-label="Operations">
      <header>
        <h2>Operations</h2>
        <button type="button" className="lm-btn sm" onClick={onClose}>Close</button>
      </header>
      <div className="psub">
        <div className="lm-seg">
          {(
            [
              ["system", "System"],
              ["record", "Record"],
              ["race", "Desk Performance"],
              ["calls", "Latest PM Calls"],
            ] as [Tab, string][]
          ).map(([k, l]) => (
            <button key={k} type="button" aria-current={tab === k} onClick={() => setTab(k)}>{l}</button>
          ))}
        </div>
      </div>
      <div className="pscroll">
        {tab === "system" ? <SystemTab obligations={obligations} desks={desks} /> : null}
        {tab === "record" ? <RecordTab desks={desks} /> : null}
        {tab === "race" ? <RaceTab desks={desks} /> : null}
        {tab === "calls" ? <CallsTab desks={desks} /> : null}
      </div>
    </div>
  );
}
