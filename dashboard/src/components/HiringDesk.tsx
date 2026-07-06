/**
 * HiringDesk — portfolio creation as hiring a PM, not filling out a form.
 *
 * HIRE: mandate (the DNA — the product) → the desk interviews it (one Opus
 * call, every derived param shown WITH its reasoning, all editable) → atomic
 * birth; day-zero (first scan + first read) runs server-side in background.
 *
 * MANAGE: lifecycle verbs for every desk — promote incubating desks to live,
 * pause/resume, retire, and deposit/withdraw capital as ledger events.
 *
 * Replaces the 692-line preset wizard (2026-07-06 redesign).
 */
import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../lib/api";
import type { MandateInterview, BirthResult } from "../lib/types";
import { usePortfolios } from "../hooks/usePortfolios";
import { usePortfolioStore } from "../lib/store";
import { toast } from "../lib/toast";

const mono: React.CSSProperties = { fontFamily: "var(--font-mono)" };

const inputStyle: React.CSSProperties = {
  ...mono,
  fontSize: 12,
  background: "var(--surface-1)",
  border: "1px solid var(--border-1)",
  borderRadius: 4,
  color: "var(--text-3)",
  padding: "6px 8px",
  width: "100%",
};

function kebab(s: string): string {
  return s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40);
}

const PARAM_LABELS: Record<string, string> = {
  stop_loss_pct: "Stop loss %",
  risk_per_trade_pct: "Risk per trade %",
  max_position_pct: "Max position %",
  max_positions: "Max positions",
};

const MANDATE_SPARKS = [
  "Hunt asymmetric catalysts in unloved microcaps. Two-week horizons. Cut losers fast, let winners breathe.",
  "Buy boring cash-flow machines nobody tweets about. Hold for quarters, not days. Sell only broken theses.",
  "Momentum with a value spine: names in the 85-95 momentum band that still trade under 12x earnings.",
];

export default function HiringDesk({ onClose }: { onClose: () => void }) {
  const [tab, setTab] = useState<"hire" | "manage">("hire");
  const queryClient = useQueryClient();

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center"
      style={{ background: "rgba(7,7,12,0.82)", backdropFilter: "blur(6px)" }}
      onClick={onClose}
    >
      <div
        className="flex flex-col"
        onClick={(e) => e.stopPropagation()}
        style={{
          width: "min(720px, calc(100vw - 32px))",
          maxHeight: "88vh",
          background: "var(--surface-0, #0d0d12)",
          border: "1px solid var(--border-1)",
          borderRadius: 10,
          boxShadow: "0 0 90px rgba(124,92,252,0.14)",
          overflow: "hidden",
        }}
      >
        {/* header */}
        <div className="flex items-center justify-between px-5 py-3" style={{ borderBottom: "1px solid var(--border-1)" }}>
          <div className="flex items-center gap-4">
            {(["hire", "manage"] as const).map((t) => (
              <button
                key={t}
                onClick={() => setTab(t)}
                style={{
                  ...mono,
                  fontSize: 11,
                  letterSpacing: "0.16em",
                  color: tab === t ? "var(--color-accent, #7c5cfc)" : "var(--text-1)",
                  borderBottom: tab === t ? "1px solid var(--color-accent, #7c5cfc)" : "1px solid transparent",
                  paddingBottom: 2,
                }}
              >
                {t === "hire" ? "HIRE A PM" : "MANAGE DESKS"}
              </button>
            ))}
          </div>
          <button onClick={onClose} style={{ ...mono, fontSize: 12, color: "var(--text-1)" }}>✕</button>
        </div>

        <div className="overflow-y-auto" style={{ minHeight: 0 }}>
          {tab === "hire"
            ? <HireFlow onClose={onClose} onCreated={() => queryClient.invalidateQueries()} />
            : <ManageDesks onChanged={() => queryClient.invalidateQueries()} />}
        </div>
      </div>
    </div>
  );
}

// ── HIRE ──────────────────────────────────────────────────────────────────────

function HireFlow({ onClose, onCreated }: { onClose: () => void; onCreated: () => void }) {
  const setPortfolio = usePortfolioStore((s) => s.setPortfolio);
  const { data: portfolios } = usePortfolios();

  const [mandate, setMandate] = useState("");
  const [capital, setCapital] = useState("50000");
  const [incubate, setIncubate] = useState(true);
  const [forkFrom, setForkFrom] = useState("");
  const [phase, setPhase] = useState<"mandate" | "interviewing" | "review" | "birthing" | "born">("mandate");
  const [interview, setInterview] = useState<MandateInterview | null>(null);
  const [pid, setPid] = useState("");
  const [born, setBorn] = useState<BirthResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const capitalNum = useMemo(() => Number(capital.replace(/[^0-9.]/g, "")) || 0, [capital]);
  const parent = portfolios?.portfolios.find((p) => p.id === forkFrom);

  const runInterview = async () => {
    setError(null);
    if (forkFrom) {
      // Forks inherit the parent's rails verbatim — no interview; the tweak
      // (mandate box) becomes the amendment.
      setPhase("birthing");
      try {
        const result = await api.forkPortfolio(forkFrom, {
          new_id: pid || kebab(`${forkFrom}-fork`),
          starting_capital: capitalNum,
          mandate_tweak: mandate,
          incubate,
        });
        setBorn(result);
        setPhase("born");
        onCreated();
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e));
        setPhase("mandate");
      }
      return;
    }
    if (!mandate.trim()) { setError("The mandate is the product — write one."); return; }
    if (capitalNum <= 0) { setError("Starting capital must be positive."); return; }
    setPhase("interviewing");
    try {
      const iv = await api.interviewMandate(mandate, capitalNum);
      setInterview(iv);
      if (!pid) setPid(iv.id_suggestion ? kebab(iv.id_suggestion) : kebab(iv.name));
      setPhase("review");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setPhase("mandate");
    }
  };

  const birth = async () => {
    if (!interview) return;
    setError(null);
    setPhase("birthing");
    try {
      const result = await api.birthPortfolio({
        id: pid,
        starting_capital: capitalNum,
        mandate,
        interview,
        name: interview.name,
        incubate,
      });
      setBorn(result);
      setPhase("born");
      onCreated();
      toast.success("Desk opened", `${result.name} — day zero underway`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setPhase("review");
    }
  };

  const setParam = (key: string, value: number) => {
    if (!interview) return;
    setInterview({
      ...interview,
      params: { ...interview.params, [key]: { ...(interview.params[key] ?? {}), value } },
    });
  };

  // ── phases ──
  if (phase === "born" && born) {
    return (
      <div className="px-6 py-6">
        <div style={{ ...mono, fontSize: 10, letterSpacing: "0.2em", color: "var(--text-1)" }}>DESK OPENED</div>
        <div style={{ ...mono, fontSize: 20, color: "var(--color-profit, #3ddc97)", margin: "6px 0 10px" }}>
          {born.name} · {born.status.toUpperCase()}
        </div>
        <div style={{ fontSize: 12.5, lineHeight: 1.7, color: "var(--text-3)" }}>
          Day zero is underway on the server: first discovery scan, then the PM's first read of its
          empty book — journal entry #1 and decision trace #1 will exist before a dollar moves.
          {born.status === "incubating" && (
            <> This desk is <b>incubating</b>: it analyzes and journals daily but nothing reaches
            execution until you promote it (Manage tab).</>
          )}
        </div>
        <div className="flex justify-end gap-3 mt-5">
          <button onClick={onClose} style={{ ...mono, fontSize: 10, letterSpacing: "0.1em", color: "var(--text-1)", padding: "6px 10px" }}>CLOSE</button>
          <button
            onClick={() => { setPortfolio(born.id); onClose(); }}
            style={{ ...mono, fontSize: 11, letterSpacing: "0.1em", color: "var(--color-bg, #0a0a0b)", background: "var(--color-accent, #7c5cfc)", borderRadius: 4, padding: "7px 16px" }}
          >
            GO TO THE DESK →
          </button>
        </div>
      </div>
    );
  }

  if (phase === "interviewing" || phase === "birthing") {
    return (
      <div className="px-6 py-12 flex flex-col items-center gap-3">
        <span className="inline-block rounded-full" style={{ width: 10, height: 10, background: "var(--color-accent, #7c5cfc)", animation: "pulse-slow 1.4s infinite" }} />
        <div style={{ ...mono, fontSize: 11, letterSpacing: "0.14em", color: "var(--text-2)" }}>
          {phase === "interviewing" ? "THE DESK IS READING YOUR MANDATE…" : "OPENING THE DESK…"}
        </div>
        {phase === "interviewing" && (
          <div style={{ fontSize: 11, color: "var(--text-1)" }}>one Opus call — deriving every parameter with its reasoning</div>
        )}
      </div>
    );
  }

  if (phase === "review" && interview) {
    return (
      <div className="px-6 py-4">
        <div style={{ ...mono, fontSize: 10, letterSpacing: "0.18em", color: "var(--text-1)", marginBottom: 6 }}>
          THE INTERVIEW — every parameter derived from your mandate, with its reason. Edit anything.
        </div>

        <label style={{ ...mono, fontSize: 9, letterSpacing: "0.12em", color: "var(--text-1)" }}>REFINED DNA (handed to the PM before every decision)</label>
        <textarea
          value={interview.refined_dna}
          onChange={(e) => setInterview({ ...interview, refined_dna: e.target.value })}
          rows={3}
          style={{ ...inputStyle, fontSize: 12.5, lineHeight: 1.55, marginBottom: 12 }}
        />

        <div className="grid grid-cols-2 gap-x-5 gap-y-3">
          <div>
            <label style={{ ...mono, fontSize: 9, letterSpacing: "0.12em", color: "var(--text-1)" }}>NAME</label>
            <input value={interview.name} onChange={(e) => setInterview({ ...interview, name: e.target.value })} style={inputStyle} />
          </div>
          <div>
            <label style={{ ...mono, fontSize: 9, letterSpacing: "0.12em", color: "var(--text-1)" }}>ID</label>
            <input value={pid} onChange={(e) => setPid(kebab(e.target.value))} style={inputStyle} />
          </div>
          <div>
            <label style={{ ...mono, fontSize: 9, letterSpacing: "0.12em", color: "var(--text-1)" }}>UNIVERSE</label>
            <select
              value={interview.universe}
              onChange={(e) => setInterview({ ...interview, universe: e.target.value })}
              style={inputStyle}
            >
              {["microcap", "smallcap", "midcap", "largecap", "allcap"].map((u) => <option key={u} value={u}>{u}</option>)}
            </select>
            {interview.universe_why && <div style={{ fontSize: 10.5, color: "var(--text-1)", marginTop: 3 }}>{interview.universe_why}</div>}
          </div>
          <div>
            <label style={{ ...mono, fontSize: 9, letterSpacing: "0.12em", color: "var(--text-1)" }}>CAPITAL</label>
            <input value={capital} onChange={(e) => setCapital(e.target.value)} style={inputStyle} />
          </div>
          {Object.entries(interview.params).map(([key, p]) => (
            <div key={key}>
              <label style={{ ...mono, fontSize: 9, letterSpacing: "0.12em", color: "var(--text-1)" }}>{(PARAM_LABELS[key] ?? key).toUpperCase()}</label>
              <input
                type="number"
                value={p.value}
                onChange={(e) => setParam(key, Number(e.target.value))}
                style={inputStyle}
              />
              {p.why && <div style={{ fontSize: 10.5, lineHeight: 1.45, color: "var(--text-1)", marginTop: 3 }}>{p.why}</div>}
            </div>
          ))}
        </div>

        {(interview.curated_tickers?.length ?? 0) > 0 && (
          <div className="mt-3">
            <label style={{ ...mono, fontSize: 9, letterSpacing: "0.12em", color: "var(--text-1)" }}>DAY-ZERO SEED TICKERS</label>
            <div className="flex flex-wrap gap-1.5 mt-1">
              {interview.curated_tickers!.map((c) => (
                <span key={c.ticker} title={c.rationale} style={{ ...mono, fontSize: 10, padding: "2px 7px", borderRadius: 3, border: "1px solid var(--border-1)", color: "var(--text-2)" }}>
                  {c.ticker}
                </span>
              ))}
            </div>
          </div>
        )}

        <label className="flex items-center gap-2 mt-4" style={{ fontSize: 12, color: "var(--text-3)" }}>
          <input type="checkbox" checked={incubate} onChange={(e) => setIncubate(e.target.checked)} />
          Incubate — analyze-only shadow mode until promoted (recommended)
        </label>

        {error && <div style={{ ...mono, fontSize: 11, color: "var(--color-loss, #ff5c5c)", marginTop: 8 }}>✗ {error}</div>}

        <div className="flex justify-between mt-5 mb-2">
          <button onClick={() => setPhase("mandate")} style={{ ...mono, fontSize: 10, letterSpacing: "0.1em", color: "var(--text-1)", padding: "6px 10px" }}>← BACK TO MANDATE</button>
          <button
            onClick={birth}
            disabled={!pid}
            style={{ ...mono, fontSize: 11, letterSpacing: "0.1em", color: "var(--color-bg, #0a0a0b)", background: "var(--color-accent, #7c5cfc)", borderRadius: 4, padding: "7px 16px", opacity: pid ? 1 : 0.5 }}
          >
            OPEN THE DESK →
          </button>
        </div>
      </div>
    );
  }

  // phase === "mandate"
  return (
    <div className="px-6 py-4">
      <div style={{ ...mono, fontSize: 10, letterSpacing: "0.18em", color: "var(--text-1)", marginBottom: 6 }}>
        {forkFrom ? `FORKING ${forkFrom.toUpperCase()} — write the amendment (rails inherit verbatim)` : "THE MANDATE — brief your PM the way you'd brief a human. Vague is allowed; it's often the alpha."}
      </div>
      <textarea
        value={mandate}
        onChange={(e) => setMandate(e.target.value)}
        rows={6}
        autoFocus
        placeholder={forkFrom
          ? `e.g. "same strategy but midcaps, and never more than 10% in one name"`
          : MANDATE_SPARKS[0]}
        style={{ ...inputStyle, fontSize: 13, lineHeight: 1.6 }}
      />
      {!forkFrom && (
        <div className="flex flex-wrap gap-2 mt-2">
          {MANDATE_SPARKS.map((s, i) => (
            <button key={i} onClick={() => setMandate(s)} title={s}
              style={{ ...mono, fontSize: 9.5, color: "var(--text-1)", border: "1px solid var(--border-1)", borderRadius: 3, padding: "2px 8px" }}>
              spark {i + 1}
            </button>
          ))}
        </div>
      )}

      <div className="grid grid-cols-2 gap-x-5 gap-y-3 mt-4">
        <div>
          <label style={{ ...mono, fontSize: 9, letterSpacing: "0.12em", color: "var(--text-1)" }}>STARTING CAPITAL ($)</label>
          <input value={capital} onChange={(e) => setCapital(e.target.value)} style={inputStyle} />
        </div>
        <div>
          <label style={{ ...mono, fontSize: 9, letterSpacing: "0.12em", color: "var(--text-1)" }}>FORK FROM (optional)</label>
          <select value={forkFrom} onChange={(e) => setForkFrom(e.target.value)} style={inputStyle}>
            <option value="">— fresh desk —</option>
            {portfolios?.portfolios.map((p) => (
              <option key={p.id} value={p.id}>{p.name} ({p.id})</option>
            ))}
          </select>
          {parent && <div style={{ fontSize: 10.5, color: "var(--text-1)", marginTop: 3 }}>inherits {parent.name}'s learned weights + journal wisdom</div>}
        </div>
        {forkFrom && (
          <div>
            <label style={{ ...mono, fontSize: 9, letterSpacing: "0.12em", color: "var(--text-1)" }}>NEW ID</label>
            <input value={pid} onChange={(e) => setPid(kebab(e.target.value))} placeholder={kebab(`${forkFrom}-fork`)} style={inputStyle} />
          </div>
        )}
      </div>

      <label className="flex items-center gap-2 mt-4" style={{ fontSize: 12, color: "var(--text-3)" }}>
        <input type="checkbox" checked={incubate} onChange={(e) => setIncubate(e.target.checked)} />
        Incubate — analyze-only shadow mode until promoted (recommended)
      </label>

      {error && <div style={{ ...mono, fontSize: 11, color: "var(--color-loss, #ff5c5c)", marginTop: 8 }}>✗ {error}</div>}

      <div className="flex justify-end mt-5 mb-2">
        <button
          onClick={runInterview}
          style={{ ...mono, fontSize: 11, letterSpacing: "0.1em", color: "var(--color-bg, #0a0a0b)", background: "var(--color-accent, #7c5cfc)", borderRadius: 4, padding: "7px 16px" }}
        >
          {forkFrom ? "FORK THE DESK →" : "INTERVIEW THE MANDATE →"}
        </button>
      </div>
    </div>
  );
}

// ── MANAGE ────────────────────────────────────────────────────────────────────

const STATUS_COLOR: Record<string, string> = {
  active: "var(--color-profit, #3ddc97)",
  incubating: "var(--color-accent, #7c5cfc)",
  paused: "#d9a04c",
  retired: "var(--text-1)",
};

function ManageDesks({ onChanged }: { onChanged: () => void }) {
  // all=true: paused/retired desks must stay visible or they're unmanageable.
  const { data, refetch } = useQuery({
    queryKey: ["portfolios-all"],
    queryFn: api.getAllPortfolios,
  });
  const [busy, setBusy] = useState<string | null>(null);
  const [capitalFor, setCapitalFor] = useState<string | null>(null);
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");

  const act = async (pid: string, action: "promote" | "pause" | "resume" | "retire") => {
    if (action === "retire" && !window.confirm(`Retire '${pid}'? The books freeze for the record; this desk leaves the rotation.`)) return;
    setBusy(pid);
    try {
      const r = await api.lifecycle(pid, action);
      toast.success(`${pid}: ${r.previous} → ${r.status}`);
      await refetch();
      onChanged();
    } catch (e) {
      toast.error("Lifecycle failed", e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const recap = async (pid: string, sign: 1 | -1) => {
    const amt = Number(amount.replace(/[^0-9.]/g, "")) || 0;
    if (amt <= 0) { toast.error("Enter an amount"); return; }
    setBusy(pid);
    try {
      const r = await api.recapitalize(pid, sign * amt, note);
      toast.success(`${r.action} $${r.amount.toLocaleString()}`, `cash now $${r.cash.toLocaleString()}`);
      setCapitalFor(null); setAmount(""); setNote("");
      onChanged();
    } catch (e) {
      toast.error("Capital event failed", e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const btn: React.CSSProperties = { ...mono, fontSize: 9.5, letterSpacing: "0.08em", border: "1px solid var(--border-1)", borderRadius: 3, padding: "3px 8px", color: "var(--text-2)" };

  return (
    <div className="px-5 py-3">
      {(data?.portfolios ?? []).map((p) => {
        const status = p.status ?? (p.active ? "active" : "retired");
        return (
          <div key={p.id} className="py-2.5" style={{ borderBottom: "1px solid var(--border-1)" }}>
            <div className="flex items-center justify-between gap-3">
              <div className="flex items-center gap-2.5 min-w-0">
                <span style={{ ...mono, fontSize: 12, color: "var(--text-3)" }}>{p.name}</span>
                <span style={{ ...mono, fontSize: 9, letterSpacing: "0.1em", color: STATUS_COLOR[status] ?? "var(--text-1)" }}>
                  {status.toUpperCase()}
                </span>
              </div>
              <div className="flex items-center gap-1.5" style={{ opacity: busy === p.id ? 0.4 : 1 }}>
                {status === "incubating" && <button style={{ ...btn, color: STATUS_COLOR.active, borderColor: STATUS_COLOR.active }} onClick={() => act(p.id, "promote")}>PROMOTE</button>}
                {status === "active" && <button style={btn} onClick={() => act(p.id, "pause")}>PAUSE</button>}
                {status === "paused" && <button style={btn} onClick={() => act(p.id, "resume")}>RESUME</button>}
                {status !== "retired" && (
                  <>
                    <button style={btn} onClick={() => setCapitalFor(capitalFor === p.id ? null : p.id)}>CAPITAL</button>
                    <button style={{ ...btn, color: "var(--color-loss, #ff5c5c)" }} onClick={() => act(p.id, "retire")}>RETIRE</button>
                  </>
                )}
              </div>
            </div>
            {capitalFor === p.id && (
              <div className="flex items-center gap-2 mt-2">
                <input placeholder="amount $" value={amount} onChange={(e) => setAmount(e.target.value)} style={{ ...inputStyle, width: 110 }} />
                <input placeholder="note (optional)" value={note} onChange={(e) => setNote(e.target.value)} style={{ ...inputStyle, width: 200 }} />
                <button style={{ ...btn, color: STATUS_COLOR.active }} onClick={() => recap(p.id, 1)}>DEPOSIT</button>
                <button style={{ ...btn, color: "var(--color-loss, #ff5c5c)" }} onClick={() => recap(p.id, -1)}>WITHDRAW</button>
              </div>
            )}
          </div>
        );
      })}
      <div style={{ fontSize: 10.5, color: "var(--text-1)", padding: "10px 0 6px" }}>
        Capital events are ledger transactions — cash and return math stay true. Retired books stay on the record.
      </div>
    </div>
  );
}
