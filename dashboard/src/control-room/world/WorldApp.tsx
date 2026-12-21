// The Liquid Metal shell: the WebGL world plus the React around it. Reads the same hooks and calls
// the same actions as Classic; only the presentation is new.
import { useQueries, useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import "./world.css";
import type { PortfolioState } from "../../lib/types";
import { usePortfolioCommandActions, watchAnalysis } from "../commands/usePortfolioCommandActions";
import { useFleetHeadline } from "../fleet/useFleetHeadline";
import { bulkCounts, bulkLabel, bulkUpdateNote } from "../fleet/management/state";
import { useBulkOperations } from "../fleet/management/useBulkOperations";
import { crApi } from "../lib/api";
import { cycleSoundMode, getSoundMode, play, previewSoundMode, SOUND_MODE_DESCRIPTION, SOUND_MODE_LABEL, subscribeSoundMode } from "../../lib/sounds";
import { pct, usd } from "../lib/format";
import { deskNotice } from "../lib/deskAvailability";
import { useAllPortfolios, useDigest, useIndices, useObligations, useOverview, useStatusVector, useWatchlist } from "../lib/hooks";
import { to, type AnalysisMode, type CrRoute } from "../router";
import { createWorldScene, sectorCss, type QuickJob, type SceneLens, type SceneTab, type SceneView, type WorldScene } from "./engine/scene";
import { buildSceneDesks, nextMove, sessionLabel } from "./model";
import AnalyzeWorld from "./AnalyzeWorld";
import OperationsWindow from "./OperationsWindow";
import PositionView from "./PositionView";
import ReviewWorld, { type ReviewCallbacks } from "./ReviewWorld";
import { setWorldOn } from "./worldSwitch";
import Toasts from "../chrome/Toasts";
import BookTab from "./sections/BookTab";
import { MissionLine } from "./sections/MissionPanel";
import PlanLineWorld from "./PlanLineWorld";
import HealthTab from "./sections/HealthTab";
import JournalTab from "./sections/JournalTab";
import PmTab from "./sections/PmTab";
import RecordTab from "./sections/RecordTab";
import WatchlistTab from "./sections/WatchlistTab";
import ControlsWindow from "./windows/ControlsWindow";
import TalkWindow from "./windows/TalkWindow";
import FleetWindow, { type FleetTab } from "./windows/FleetWindow";
import LifecyclePanel from "./windows/LifecyclePanel";
import EmergencyWindow from "./windows/EmergencyWindow";
import ManualTradeWindow from "./windows/ManualTradeWindow";

const LENSES: [SceneLens, string][] = [
  ["size", "Size"],
  ["sector", "Sector"],
  ["gain", "Gain Or Loss"],
  ["stop", "Stop"],
];
const LENS_NOTE: Record<SceneLens, string> = {
  size: "",
  sector: "",
  gain: "Gains Above, Losses Below. Farther From The PM Means A Bigger Move.",
  stop: "Closer To The PM Means Closer To Its Stop.",
};
type DeskTab = "list" | "record" | "health" | "pm" | "journal";
const go = (hash: string) => {
  location.hash = hash;
};
function waitingLabel(headline: string | undefined): string {
  const m = (headline ?? "").match(/(\d+) (?:proposed )?trades?/i);
  if (!m) return "Review Waiting Trades";
  return m[1] === "1" ? "Review 1 Waiting Trade" : `Review ${m[1]} Waiting Trades`;
}
function deepTab(r: Extract<CrRoute, { view: "desk" }>): { tab?: SceneTab; deskTab?: DeskTab } | null {
  if (r.panel === "journal") return { deskTab: "journal" };
  if (r.panel === "intelligence") return { deskTab: r.intelligenceSection === "snapshot" ? "health" : r.intelligenceSection === "learning" ? "pm" : "record" };
  // Watchlist is the world itself, so it opens at the top with the candidates around the PM.
  if (r.workspace === "watchlist") return { tab: "watch" };
  if (r.workspace === "history" && !r.position) return { deskTab: "record" };
  return null;
}

function Logo() {
  return (
    <a className="lm-logo" href={to.fleet} aria-label="MCR, go to Home">
      <svg viewBox="0 0 60 20" role="img" aria-hidden="true">
        <defs>
          <linearGradient id="lm-mcr-m" x1="0" y1="1" x2="1" y2="0">
            <stop offset="0" stopColor="#6F5FD0" />
            <stop offset=".55" stopColor="#A896FF" />
            <stop offset="1" stopColor="#E6E0FF" />
          </linearGradient>
          <radialGradient id="lm-mcr-d" cx=".36" cy=".3" r=".8">
            <stop offset="0" stopColor="#FFFFFF" />
            <stop offset=".32" stopColor="#C1B6FF" />
            <stop offset=".78" stopColor="#5D4FB8" />
            <stop offset="1" stopColor="#2A2358" />
          </radialGradient>
        </defs>
        <path className="m" d="M2 18 V4 L9.5 13 L17 4 V18" stroke="url(#lm-mcr-m)" />
        <path className="cr" d="M34 6.2 A7.3 7.3 0 1 0 34 15.8" />
        <path className="cr" d="M40.5 18 V4 H46.5 A4.4 4.4 0 0 1 46.5 12.8 H40.5 M45.8 12.8 L51.5 18" />
        <circle className="tick" cx="56.5" cy="4" r="2.5" fill="url(#lm-mcr-d)" />
      </svg>
    </a>
  );
}

function SoundButton() {
  const mode = useSyncExternalStore(subscribeSoundMode, getSoundMode, getSoundMode);
  const label = SOUND_MODE_LABEL[mode].toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase());
  return (
    <button type="button" className="lm-btn sm lm-snd" title={SOUND_MODE_DESCRIPTION[mode]} aria-label={`Sound: ${label}. ${SOUND_MODE_DESCRIPTION[mode]} Click to change.`} onClick={() => previewSoundMode(cycleSoundMode())}>
      Sound {label}
    </button>
  );
}

function Spark({ values }: { values: number[] }) {
  if (values.length < 2) return <div className="lm-note">No points for this range.</div>;
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  const rg = hi - lo || 1;
  const pts = values.map((y, i) => `${((i / (values.length - 1)) * 300).toFixed(1)},${(40 - ((y - lo) / rg) * 36).toFixed(1)}`).join(" ");
  return (
    <svg style={{ display: "block", width: "100%", height: 46, marginTop: 6 }} viewBox="0 0 300 44" preserveAspectRatio="none" aria-hidden="true">
      <polyline points={pts} fill="none" stroke="rgba(255,255,255,.62)" strokeWidth="1.4" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

type ChartRange = "1D" | "1W" | "1M" | "All";
function DeskChart({ pid }: { pid: string }) {
  const [range, setRange] = useState<ChartRange>("1M");
  const curve = useQuery({ queryKey: ["cr", "equity-curve", pid], queryFn: () => crApi.equityCurve(pid), staleTime: 300_000, refetchInterval: 300_000 });
  const intra = useQuery({ queryKey: ["cr", "equity-intraday", pid], queryFn: () => crApi.equityIntraday(pid), enabled: range === "1D", staleTime: 300_000, refetchInterval: range === "1D" ? 300_000 : false, meta: { silentError: true } });
  const all = (curve.data?.points ?? []).map((p) => p.total_equity);
  const values = range === "1D" ? (intra.data?.points ?? []).map((p) => p.equity) : range === "1W" ? all.slice(-6) : range === "1M" ? all.slice(-22) : all;
  const change = values.length > 1 ? (values[values.length - 1] / values[0] - 1) * 100 : null;
  return (
    <>
      <div className="lm-seg" style={{ background: "none", padding: 0, marginTop: 12, display: "flex" }}>
        {(["1D", "1W", "1M", "All"] as ChartRange[]).map((r) => (
          <button key={r} type="button" style={{ fontSize: 13.5, padding: "3px 8px" }} aria-current={range === r} onClick={() => setRange(r)}>
            {r}
          </button>
        ))}
        {change != null ? (
          <span className={change >= 0 ? "pos" : "neg"} style={{ marginLeft: "auto", fontSize: 13.5, padding: "3px 0" }}>
            {pct(change)}
          </span>
        ) : null}
      </div>
      <Spark values={values} />
    </>
  );
}

function DeskActionsRow({ pid, name, onJob }: { pid: string; name: string; onJob(k: QuickJob): void }) {
  const a = usePortfolioCommandActions(pid, name);
  const [modes, setModes] = useState(false);
  const scanBusy = a.scanning || a.scanMutation.isPending;
  const updateBusy = a.updateMutation.isPending;
  return (
    <>
      <div className="lm-acts">
        <button type="button" className="lm-btn pri" onClick={() => (a.analyzing ? watchAnalysis(pid) : a.launchAnalysis("full"))}>
          {a.analyzing ? "Watch" : "Analyze"}
        </button>
        <button type="button" className="lm-btn" onClick={() => go(to.talk(pid))}>
          Talk First
        </button>
        <button type="button" className="lm-btn" aria-expanded={modes} onClick={() => setModes(!modes)}>
          Mode
        </button>
        <button
          type="button"
          className="lm-btn"
          disabled={scanBusy}
          onClick={() => {
            play("scan");
            onJob("scan");
            a.scanMutation.mutate();
          }}
        >
          {scanBusy ? "Scanning…" : "Scan"}
        </button>
        <button
          type="button"
          className="lm-btn"
          disabled={updateBusy}
          onClick={() => {
            play("update");
            onJob("update");
            a.updateMutation.mutate();
          }}
        >
          {updateBusy ? "Updating…" : "Update"}
        </button>
      </div>
      {a.scanMutation.isError ? <div className="lm-note neg">The scan did not start: {(a.scanMutation.error as Error).message}</div> : null}
      {a.updateMutation.isError ? <div className="lm-note neg">The update failed: {(a.updateMutation.error as Error).message}</div> : null}
      {a.scan.data?.status === "error" ? <div className="lm-note neg">Last scan failed: {a.scan.data.error || a.scan.data.message || "no detail came back."}</div> : null}
      {modes ? (
        <div className="lm-acts a2">
          <button type="button" className="lm-btn" onClick={() => a.launchAnalysis("full")}>Full</button>
          <button type="button" className="lm-btn" onClick={() => a.launchAnalysis("buys_only")}>Buys Only</button>
          <button type="button" className="lm-btn" onClick={() => a.launchAnalysis("sells_only")}>Sells Only</button>
        </div>
      ) : null}
      <PlanLineWorld pid={pid} />
    </>
  );
}

export default function WorldApp({ route }: { route: CrRoute }) {
  const glRef = useRef<HTMLCanvasElement>(null);
  const ovRef = useRef<HTMLCanvasElement>(null);
  const hitsRef = useRef<HTMLDivElement>(null);
  const depthRef = useRef<HTMLDivElement>(null);
  const hudRef = useRef<HTMLDivElement>(null);
  const topRef = useRef<HTMLElement>(null);
  const hintRef = useRef<HTMLDivElement>(null);
  const nextRef = useRef<HTMLDivElement>(null);
  const sceneRef = useRef<WorldScene | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [settled, setSettled] = useState<{ view: SceneView; deskId: string | null }>({ view: "fleet", deskId: null });
  const [win, setWin] = useState<"ops" | null>(null);
  const [tab, setTab] = useState<SceneTab>("book");
  const [lens, setLensState] = useState<SceneLens>("size");
  const [deskTab, setDeskTab] = useState<DeskTab>("list");
  const routeDeskRoute = route.view === "desk" ? route : null;
  const fleetWin = route.view === "fleet" && route.panel === "manage";
  const [fleetTab, setFleetTab] = useState<FleetTab>("run");
  const [forkParent, setForkParent] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const panel = routeDeskRoute?.panel ?? null;
  const routeWin = panel === "commands" || panel === "settings" || panel === "manual" || panel === "emergency" || panel === "talk" ? panel : null;
  const winRef = useRef<string | null>(win);
  winRef.current = win ?? routeWin ?? (fleetWin ? "fleet" : null);
  // Links into a tab (Watchlist, Record, Journal and so on) open that tab below the world.
  const deepKey = routeDeskRoute ? `${routeDeskRoute.deskId}|${routeDeskRoute.workspace}|${panel}|${routeDeskRoute.intelligenceSection}|${routeDeskRoute.intelligenceTrace}` : "";
  const [seenDeep, setSeenDeep] = useState("");
  const pendingDeep = useRef(false);
  if (deepKey !== seenDeep) {
    setSeenDeep(deepKey);
    const t = routeDeskRoute ? deepTab(routeDeskRoute) : null;
    if (t) {
      if (t.tab) setTab(t.tab);
      if (t.deskTab) {
        setDeskTab(t.deskTab);
        pendingDeep.current = true;
      }
    }
  }
  const settledRef = useRef(settled);
  settledRef.current = settled;
  const routeRef = useRef(route);
  routeRef.current = route;

  const routeReview = route.view === "review" ? route : null;
  const routeRun = route.view === "observatory" ? route : null;
  const routeDesk = route.view === "desk" ? route.deskId : routeReview ? routeReview.pid : routeRun ? routeRun.pid : null;
  const reviewCb = useRef<ReviewCallbacks | null>(null);

  // ---------- Data, the same hooks Classic reads
  const { data: overview } = useOverview();
  const { data: vector } = useStatusVector();
  const { data: oblDoc } = useObligations();
  const { data: indices } = useIndices();
  const { data: digest } = useDigest("3M");
  const obligations = useMemo(() => oblDoc?.items ?? [], [oblDoc]);
  const desks = useMemo(() => (overview?.portfolios ?? []).filter((p) => p.status !== "retired"), [overview]);
  const liveDesks = useMemo(() => desks.filter((d) => d.status !== "paused"), [desks]);
  const statusById = useMemo(() => new Map((vector?.desks ?? []).map((d) => [d.portfolio_id, d])), [vector]);
  const stateResults = useQueries({
    queries: desks.map((d) => ({ queryKey: ["cr", "state", d.id], queryFn: () => crApi.state(d.id), refetchInterval: 30000, staleTime: 15000 })),
  });
  const stateStamp = stateResults.map((r) => r.dataUpdatedAt).join("|");
  const stateById = useMemo(() => {
    const m = new Map<string, PortfolioState>();
    desks.forEach((d, i) => {
      const st = stateResults[i]?.data;
      if (st) m.set(d.id, st);
    });
    return m;
    // eslint-disable-next-line react-hooks/exhaustive-deps -- stateResults is a new array each render; the stamp tracks its data
  }, [desks, stateStamp]);
  const marketOpen = overview?.execution_window?.market_status === "OPEN";
  const headline = useFleetHeadline(overview, liveDesks, stateById, marketOpen);
  const watch = useWatchlist(settled.view === "desk" ? settled.deskId : routeDesk);
  const bulk = useBulkOperations();
  const allPortfolios = useAllPortfolios();
  // A paused desk is not in the overview, so name it from the whole registry before falling back to its id.
  const routeDeskName = routeDesk
    ? desks.find((d) => d.id === routeDesk)?.name ?? allPortfolios.data?.portfolios.find((p) => p.id === routeDesk)?.name ?? routeDesk
    : "";
  const openFleet = useCallback((t: FleetTab, parent: string | null = null) => {
    setFleetTab(t);
    setForkParent(parent);
    go(to.fleetManage);
  }, []);

  // ---------- Scene
  useEffect(() => {
    if (!glRef.current || !ovRef.current || !hitsRef.current) return;
    let scene: WorldScene;
    try {
      scene = createWorldScene(glRef.current, ovRef.current, hitsRef.current, {
        onDesk: (id) => go(to.desk(id)),
        onPickHover: (t) => reviewCb.current?.onHover(t),
        onHolding: (ticker, kind) => {
          if (kind === "review") {
            reviewCb.current?.onPick(ticker);
            return;
          }
          const id = settledRef.current.deskId;
          if (id) go(kind === "watch" ? to.position(id, ticker, "watchlist") : to.position(id, ticker));
        },
        onEmpty: () => {
          if (winRef.current) return;
          const rr = routeRef.current;
          if (rr.view === "review" || rr.view === "observatory") {
            go(to.desk(rr.pid));
            return;
          }
          if (rr.view === "desk" && rr.position) {
            go(to.workspace(rr.deskId, rr.workspace));
            return;
          }
          const el = depthRef.current;
          if (el && el.scrollTop > 40) {
            el.scrollTo({ top: 0, behavior: "smooth" });
            return;
          }
          if (settledRef.current.view === "desk") go(to.fleet);
        },
        onSettled: (view, deskId) => {
          setSettled({ view, deskId });
          if (view === "fleet") {
            setDeskTab("list");
            setTab("book");
            setLensState("size");
          }
        },
        onLost: (reason) => setFailed(reason),
      });
    } catch (err) {
      console.error("[world] could not start the scene", err);
      queueMicrotask(() => setFailed(err instanceof Error ? err.message : String(err)));
      return;
    }
    sceneRef.current = scene;
    return () => {
      scene.destroy();
      sceneRef.current = null;
    };
  }, []);

  const sceneDesks = useMemo(() => {
    const cand = new Map<string, { ticker: string; score: number; sector: string; held: boolean }[]>();
    const id = settled.deskId ?? routeDesk;
    if (id && watch.data) {
      const held = new Set((stateById.get(id)?.positions ?? []).map((p) => p.ticker));
      cand.set(
        id,
        (watch.data.candidates ?? []).slice(0, 24).map((c) => ({ ticker: c.ticker, score: c.score ?? 0, sector: c.sector ?? "", held: held.has(c.ticker) })),
      );
    }
    return buildSceneDesks(desks, stateById, statusById, obligations, cand);
  }, [desks, stateById, statusById, obligations, watch.data, settled.deskId, routeDesk]);

  useEffect(() => {
    sceneRef.current?.setDesks(sceneDesks);
  }, [sceneDesks]);

  // The route drives the world, so links, Back and reloads all work.
  const haveDesks = sceneDesks.length > 0;
  useEffect(() => {
    const s = sceneRef.current;
    if (!s || !haveDesks) return;
    if (routeDesk) s.goDesk(routeDesk);
    else s.goFleet();
  }, [routeDesk, haveDesks, settled]);
  useEffect(() => {
    sceneRef.current?.setTab(tab);
  }, [tab]);
  const routePos = routeDeskRoute?.position?.toUpperCase() ?? null;
  useEffect(() => {
    sceneRef.current?.setHero(routePos);
    if (routePos) depthRef.current?.scrollTo({ top: 0 });
  }, [routePos, settled.view]);
  useEffect(() => {
    sceneRef.current?.setDimmed(!!win || !!routeWin || fleetWin);
  }, [win, routeWin, fleetWin]);

  // ---------- Scroll
  const onScroll = useCallback(() => {
    const el = depthRef.current;
    if (!el) return;
    const sc = el.scrollTop;
    const anchor = el.querySelector(".lm-strip") ?? el.querySelector(".lm-sec");
    let dx = 60;
    let dy = 100;
    if (anchor) {
      const r = anchor.getBoundingClientRect();
      dx = Math.max(r.left - 40, 30);
      dy = Math.min(Math.max(r.top + 17, 96), innerHeight - 60);
    }
    sceneRef.current?.setScroll(sc, dx, dy);
    if (hudRef.current) hudRef.current.style.transform = sc ? `translateY(${-sc}px)` : "";
    topRef.current?.classList.toggle("deep", sc > 16);
    if (hintRef.current) hintRef.current.style.opacity = sc < 30 ? "1" : "0";
    if (nextRef.current) nextRef.current.style.opacity = sc < 30 ? "1" : "0";
    const wrap = el.querySelector(".lm-stripw");
    const sp = el.querySelector<HTMLElement>(".lm-spacer");
    if (wrap && sp) wrap.classList.toggle("stuck", sc >= sp.offsetHeight - 2);
  }, []);
  useEffect(() => {
    const el = depthRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      if (winRef.current) return;
      if (e.target instanceof Node && el.contains(e.target)) return;
      el.scrollTop += e.deltaY;
    };
    addEventListener("wheel", onWheel, { passive: true });
    return () => removeEventListener("wheel", onWheel);
  }, []);
  useEffect(() => {
    depthRef.current?.scrollTo({ top: 0 });
    onScroll();
  }, [settled.view, settled.deskId, onScroll]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const r = routeRef.current;
      const target = e.target as HTMLElement | null;
      const typing = !!target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.tagName === "SELECT" || target.isContentEditable);
      if (e.key !== "Escape" && !typing && !e.metaKey && !e.ctrlKey && !e.altKey && !winRef.current && r.view === "desk") {
        const k = e.key.toLowerCase();
        const toTab = (t: DeskTab) => {
          setDeskTab(t);
          const el = depthRef.current;
          const sp = el?.querySelector<HTMLElement>(".lm-spacer");
          if (el && sp) el.scrollTo({ top: sp.offsetHeight, behavior: "smooth" });
        };
        if (k === "j") toTab("journal");
        else if (k === "i") toTab("health");
        else if (k === "o") setWin("ops");
        else if (e.key === "/") {
          e.preventDefault();
          go(to.commands(r.deskId));
        }
        return;
      }
      if (e.key !== "Escape") return;
      if (winRef.current === "ops") setWin(null);
      else if (r.view === "review" || r.view === "observatory") go(to.desk(r.pid));
      else if (winRef.current === "fleet") go(to.fleet);
      else if (winRef.current && r.view === "desk") go(to.desk(r.deskId));
      else if (r.view === "desk" && r.position) go(to.workspace(r.deskId, r.workspace));
      else if (settledRef.current.view === "desk") go(to.fleet);
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    if (!pendingDeep.current || settled.view !== "desk" || settled.deskId !== routeDesk) return;
    pendingDeep.current = false;
    const el = depthRef.current;
    const sp = el?.querySelector<HTMLElement>(".lm-spacer");
    if (el && sp) el.scrollTo({ top: sp.offsetHeight });
  }, [settled, routeDesk, deskTab]);

  const opsRoute = route.view === "operations" ? route : null;
  useEffect(() => {
    if (!opsRoute) return;
    queueMicrotask(() => setWin("ops"));
    go(opsRoute.pid ? to.desk(opsRoute.pid) : to.fleet);
  }, [opsRoute]);

  const quick = useCallback((k: QuickJob) => sceneRef.current?.quick(k), []);

  if (failed)
    return (
      <div className="lm" style={{ display: "grid", placeItems: "center" }}>
        <div style={{ maxWidth: 480, textAlign: "center" }}>
          <p style={{ fontSize: 17 }}>The new view couldn’t start: {failed}</p>
          <button
            type="button"
            className="lm-btn pri"
            onClick={() => {
              setWorldOn(false);
              location.reload();
            }}
          >
            Open Classic View
          </button>
        </div>
      </div>
    );

  const view = settled.view;
  const desk = settled.deskId ? desks.find((d) => d.id === settled.deskId) : null;
  const deskState = desk ? stateById.get(desk.id) : undefined;
  const session = sessionLabel(overview?.execution_window?.market_status);
  const regime = desks.find((d) => d.regime)?.regime;
  const nm = nextMove(liveDesks, stateById, obligations, {
    review: (id, mode) => to.review(id, undefined, mode === "buys_only" || mode === "sells_only" ? mode : "full"),
    analyze: (id) => to.observatory(id, "running"),
    desk: (id) => to.desk(id),
  });
  const alerts = obligations.length;
  const at = overview?.total_all_time_pnl ?? 0;
  const dayP = headline.session?.pnl ?? overview?.total_day_pnl ?? 0;
  const updating = bulk.job?.status === "running" && bulk.job.kind === "update";
  const showFleet = view === "fleet" && !routeDesk;
  const showDesk = view === "desk" && !!desk && routeDesk === desk.id && !routePos && !routeReview && !routeRun;
  const showRun = view === "desk" && !!desk && routeDesk === desk.id && !!routeRun;
  const showReview = view === "desk" && !!desk && routeDesk === desk.id && !!routeReview;
  const waiting = desk ? obligations.find((o) => o.kind === "pending_batch" && o.portfolio_id === desk.id) : undefined;
  const showPos = view === "desk" && !!desk && routeDesk === desk.id && !!routePos;
  const posHeld = !!deskState?.positions.some((p) => p.ticker.toUpperCase() === routePos);
  const posCandidate = !posHeld && routeDeskRoute?.workspace === "watchlist";

  const secs = new Map<string, number>();
  (deskState?.positions ?? []).forEach((p) => {
    const k = (p as { sector?: string | null }).sector || "Other";
    secs.set(k, (secs.get(k) ?? 0) + p.market_value);
  });
  const secTot = [...secs.values()].reduce((a, b) => a + b, 0) || 1;
  const deskFacts: ReactNode = desk ? (
    <>
      <dl className="lm-dl">
        <dt>All-Time</dt>
        <dd className={(desk.all_time_pnl ?? 0) >= 0 ? "pos" : "neg"}>{usd(desk.all_time_pnl ?? 0, { sign: true })}</dd>
        <dt>Cash</dt>
        <dd>{usd(desk.cash)}</dd>
        <dt>Holdings</dt>
        <dd>{desk.num_positions}</dd>
        <dt>Regular Session</dt>
        <dd className={(desk.regular_session_pnl ?? 0) >= 0 ? "pos" : "neg"}>{usd(desk.regular_session_pnl ?? 0, { sign: true })}</dd>
        <dt>After Hours</dt>
        <dd className={(desk.extended_hours_pnl ?? 0) >= 0 ? "pos" : "neg"}>{usd(desk.extended_hours_pnl ?? 0, { sign: true })}</dd>
      </dl>
      <div className="lm-secs">
        {[...secs.entries()]
          .sort((a, b) => b[1] - a[1])
          .map(([k, v]) => (
            <span key={k} style={{ color: sectorCss(k) }}>
              {k.replace("Consumer ", "").replace("Communication Services", "Communication").replace("Financial Services", "Financials").replace("Basic Materials", "Materials")} {Math.round((v / secTot) * 100)}%
            </span>
          ))}
      </div>
    </>
  ) : null;
  const status = desk ? statusById.get(desk.id) : undefined;
  const routeMeta = routeDesk ? desks.find((d) => d.id === routeDesk) : undefined;
  const routeName = routeMeta?.name ?? routeDesk ?? "";
  const problem = status?.exceptions?.find((e) => !e.info);

  return (
    <div className="lm">
      <canvas ref={glRef} className="gl" />
      <canvas ref={ovRef} className="ov" />
      <div ref={hitsRef} className="hits" />

      <header ref={topRef} className={`lm-top ${routeDesk ? "dk" : ""}`}>
        <Logo />
        {routeDesk ? (
          <nav className="lm-crumbs" aria-label="Where you are">
            <a href={to.fleet}>Fleet</a>
            <span style={{ opacity: 0.5 }}>/</span>
            {routePos ? (
              <>
                <a href={to.workspace(routeDesk, routeDeskRoute?.workspace ?? "positions")}>{routeDeskName}</a>
                <span style={{ opacity: 0.5 }}>/</span>
                <b>{routePos}</b>
              </>
            ) : routeReview || routeRun ? (
              <>
                <a href={to.desk(routeDesk)}>{routeDeskName}</a>
                <span style={{ opacity: 0.5 }}>/</span>
                <b>{routeRun ? "Analyze" : "Trade Review"}</b>
              </>
            ) : (
              <b>{routeDeskName}</b>
            )}
          </nav>
        ) : null}
        <nav className="lm-nav" aria-label="Sections">
          {showDesk ? (
            <>
              <button type="button" aria-current={tab === "book"} onClick={() => setTab("book")}>Book</button>
              <button type="button" aria-current={tab === "watch"} onClick={() => setTab("watch")}>Watchlist</button>
              <button type="button" aria-current={routeWin === "commands" || routeWin === "settings"} onClick={() => desk && go(to.commands(desk.id))}>Controls</button>
            </>
          ) : routeDesk ? null : (
            <button
              type="button"
              onClick={() => {
                const el = depthRef.current;
                const t = el?.querySelector<HTMLElement>(".lm-sec");
                if (el && t) el.scrollTo({ top: t.offsetTop - 84, behavior: "smooth" });
              }}
            >
              Fleet
            </button>
          )}
          <button type="button" aria-current={win === "ops"} onClick={() => setWin("ops")}>Operations</button>
        </nav>
        <span className="lm-sp" />
        {showPos && desk && routePos ? (
          <div className="lm-ctl">
            <a className="lm-btn sm" href={to.manualTrade(desk.id, "buy", routePos)}>Manual Buy</a>
            {posHeld ? <a className="lm-btn sm" href={to.manualTrade(desk.id, "sell", routePos)}>Manual Sell</a> : null}
            <a className="lm-btn sm" href={to.workspace(desk.id, routeDeskRoute?.workspace ?? "positions")}>Close</a>
          </div>
        ) : null}
        <div className="lm-mkt">
          {session ? <span>{session}</span> : null}
          {regime ? (
            <span>
              <i>Regime</i> {regime.charAt(0) + regime.slice(1).toLowerCase()}
            </span>
          ) : null}
          {indices?.sp500 ? (
            <span>
              <i>S&amp;P 500</i> {Math.round(indices.sp500.value).toLocaleString("en-US")} <em className={indices.sp500.change_pct >= 0 ? "pos" : "neg"}>{pct(indices.sp500.change_pct, { dp: 1 })}</em>
            </span>
          ) : null}
          {indices?.russell2000 ? (
            <span>
              <i>Russell</i> {Math.round(indices.russell2000.value).toLocaleString("en-US")} <em className={indices.russell2000.change_pct >= 0 ? "pos" : "neg"}>{pct(indices.russell2000.change_pct, { dp: 1 })}</em>
            </span>
          ) : null}
          {indices?.vix ? (
            <span>
              <i>VIX</i> {indices.vix.value.toFixed(1)} <em>{pct(indices.vix.change_pct, { dp: 1 })}</em>
            </span>
          ) : null}
        </div>
        <SoundButton />
        <button type="button" className="lm-btn sm" onClick={() => setWin("ops")}>
          {alerts ? (
            <>
              <i className="lm-adot" />
              {alerts} Alert{alerts === 1 ? "" : "s"}
            </>
          ) : (
            "Status OK"
          )}
        </button>
      </header>

      {routeDesk && overview && !desks.some((d) => d.id === routeDesk) && !allPortfolios.isLoading ? (
        <div className="lm-gone" role="status">
          <h2>{deskNotice(routeDesk, allPortfolios.data?.portfolios).title}</h2>
          <p className="lm-lead">{deskNotice(routeDesk, allPortfolios.data?.portfolios).lead}</p>
          <a className="lm-btn" href={to.fleet} style={{ textDecoration: "none" }}>Back to home</a>
        </div>
      ) : null}
      {showFleet && overview ? (
        <>
          <div ref={hudRef} className={`lm-corner ${bulk.job?.status === "running" ? "open" : ""}`}>
            <div className="hq" tabIndex={0} aria-label="Fleet numbers">
              <h1 className={at >= 0 ? "pos" : "neg"}>{usd(at, { sign: true })}</h1>
              <div className={`day ${dayP >= 0 ? "pos" : "neg"}`}>
                {usd(dayP, { sign: true })}
                <span>{(headline.session?.label ?? "Today").replace(/\b\w/g, (c) => c.toUpperCase())}</span>
              </div>
            </div>
            <div className="hx">
              {headline.ytd != null ? (
                <div className="ytd">
                  <span>Year To Date</span> <b>{pct(headline.ytd, { dp: 1 })}</b>
                </div>
              ) : null}
              <div className="lm-acts">
                <button
                  type="button"
                  className="lm-btn"
                  disabled={bulk.job?.status === "running" || !bulk.portfolios.length}
                  onClick={() => {
                    quick("updateall");
                    bulk.start("update");
                  }}
                >
                  {updating ? "Updating…" : "Update All"}
                </button>
                <button
                  type="button"
                  className="lm-btn"
                  disabled={bulk.job?.status === "running" || !bulk.portfolios.length}
                  onClick={() => {
                    bulk.request("scan");
                    openFleet("run");
                  }}
                >
                  Scan All
                </button>
                <button
                  type="button"
                  className="lm-btn"
                  disabled={bulk.job?.status === "running" || !bulk.portfolios.length}
                  onClick={() => {
                    bulk.request("analyze");
                    openFleet("run");
                  }}
                >
                  Analyze All
                </button>
              </div>
              <div className="lm-acts a2">
                <button type="button" className="lm-btn" onClick={() => openFleet("new")}>New Desk</button>
              </div>
              {bulk.job ? (
                <button type="button" className="lm-lnk lm-beacon" onClick={() => openFleet("run")}>
                  {bulkLabel(bulk.job.kind)}, {bulk.job.status === "running" ? `${bulkCounts(bulk.job).done} Of ${bulkCounts(bulk.job).total}` : `Finished, ${bulkCounts(bulk.job).failed} Failed`}
                </button>
              ) : null}
              {bulkUpdateNote(bulk.job) ? <p className="lm-beacon-note">{bulkUpdateNote(bulk.job)}</p> : null}
            </div>
          </div>
          <div ref={nextRef} className={`lm-next ${nm.action ? "" : "quiet"}`}>
            <span>{nm.text}</span>
            {nm.action && nm.href ? <a href={nm.href}>{nm.action}</a> : null}
          </div>
          <div ref={hintRef} className="lm-hint">Scroll For Fleet</div>
        </>
      ) : null}

      {showDesk && desk ? (
        <>
          <div ref={hudRef} className="lm-hud">
            <div className="ey" style={{ color: sceneDesks.find((d) => d.id === desk.id)?.text }}>
              {desk.name}
              {desk.status === "incubating" ? ", Incubating" : desk.status === "paused" ? ", Paused" : ""}
            </div>
            <div className="lm-hnum" tabIndex={0}>
              <h1>{usd(desk.equity)}</h1>
              <div className={`day ${desk.day_pnl >= 0 ? "pos" : "neg"}`}>
                {usd(desk.day_pnl, { sign: true })}
                <span>Today</span>
              </div>
              <div className="lm-hmore">{deskFacts}</div>
            </div>
            <DeskChart pid={desk.id} />
            <MissionLine pid={desk.id} config={deskState?.config as Record<string, unknown> | undefined} />
            {problem ? <div className="stl">{problem.text.replace(/^⚠\s*/, "")}</div> : null}
            {waiting ? <a className="lm-btn pri lm-wait" href={to.review(desk.id, undefined, (waiting.batch?.mode as AnalysisMode | undefined) ?? "full")}>{waitingLabel(waiting.headline)}</a> : null}
            {tab === "book" && desk.num_positions > 1 ? (
              <>
                <div className="lm-seg lensg">
                  {LENSES.map(([k, l]) => (
                    <button
                      key={k}
                      type="button"
                      aria-current={lens === k}
                      onClick={() => {
                        setLensState(k);
                        sceneRef.current?.setLens(k);
                      }}
                    >
                      {l}
                    </button>
                  ))}
                </div>
                {LENS_NOTE[lens] ? <div className="lm-note" style={{ marginTop: 7 }}>{LENS_NOTE[lens]}</div> : null}
              </>
            ) : null}
            <DeskActionsRow pid={desk.id} name={desk.name} onJob={quick} />
          </div>
          <div ref={hintRef} className="lm-hint l">Scroll For Book, Record, Health, The PM And Journal</div>
        </>
      ) : null}

      <div ref={depthRef} className="lm-depth" onScroll={onScroll}>
        <div className="lm-spacer" />
        {showFleet && overview ? (
          <section className="lm-sec">
            <h2>Fleet</h2>
            <div className="lm-stats">
              <div><b>{usd(overview.total_equity)}</b><span>Fleet Equity</span></div>
              <div><b>{usd(overview.total_cash)}, {overview.total_equity ? ((overview.total_cash / overview.total_equity) * 100).toFixed(0) : 0}%</b><span>Cash</span></div>
              {overview.total_regular_session_pnl != null ? (
                <div><b className={overview.total_regular_session_pnl >= 0 ? "pos" : "neg"}>{usd(overview.total_regular_session_pnl, { sign: true })}</b><span>Regular Session</span></div>
              ) : null}
              {overview.total_extended_hours_pnl != null ? (
                <div><b className={overview.total_extended_hours_pnl >= 0 ? "pos" : "neg"}>{usd(overview.total_extended_hours_pnl, { sign: true })}</b><span>After Hours</span></div>
              ) : null}
            </div>
            <table className="lm-tb">
              <thead>
                <tr>
                  <th>Desk</th>
                  <th>Status</th>
                  <th className="r">Equity</th>
                  <th className="r">Today</th>
                  <th className="r">All-Time</th>
                  <th className="r">Vs Benchmark</th>
                </tr>
              </thead>
              <tbody>
                {sceneDesks.map((s) => {
                  const d = desks.find((x) => x.id === s.id);
                  if (!d) return null;
                  const f = digest?.portfolios?.find((p) => p.id === d.id);
                  return (
                    <tr key={d.id} tabIndex={0} aria-selected={selected === d.id} className={selected === d.id ? "on" : undefined} onClick={() => setSelected(selected === d.id ? null : d.id)} onKeyDown={(e) => e.key === "Enter" && setSelected(selected === d.id ? null : d.id)}>
                      <td style={{ color: s.text, fontWeight: 600 }}>{d.name}</td>
                      <td>{d.status ? d.status.charAt(0).toUpperCase() + d.status.slice(1) : ""}</td>
                      <td className="r">{usd(d.equity)}</td>
                      <td className={`r ${d.day_pnl >= 0 ? "pos" : "neg"}`}>{usd(d.day_pnl, { sign: true })}</td>
                      <td className={`r ${(d.all_time_pnl ?? 0) >= 0 ? "pos" : "neg"}`}>{usd(d.all_time_pnl ?? 0, { sign: true })}</td>
                      <td className="r">{f?.vs_bench_pct != null ? pct(f.vs_bench_pct, { dp: 1 }) : ""}</td>
                    </tr>
                  );
                })}
                {(allPortfolios.data?.portfolios ?? [])
                  .filter((m) => m.status !== "retired" && !sceneDesks.some((s) => s.id === m.id))
                  .map((m) => (
                    <tr key={m.id} tabIndex={0} className={selected === m.id ? "on" : undefined} onClick={() => setSelected(selected === m.id ? null : m.id)} onKeyDown={(e) => e.key === "Enter" && setSelected(selected === m.id ? null : m.id)}>
                      <td style={{ fontWeight: 600, color: "var(--ink2)" }}>{m.name}</td>
                      <td>{m.status.charAt(0).toUpperCase() + m.status.slice(1)}</td>
                      <td className="r" />
                      <td className="r" />
                      <td className="r" />
                      <td className="r" />
                    </tr>
                  ))}
              </tbody>
            </table>
            {selected && allPortfolios.data?.portfolios.find((m) => m.id === selected) ? (
              <LifecyclePanel key={selected} meta={allPortfolios.data.portfolios.find((m) => m.id === selected)!} onFork={(id) => openFleet("new", id)} onDeleted={() => setSelected(null)} />
            ) : (
              <p className="lm-lead" style={{ marginTop: 12 }}>Pick A Desk To Pause, Fork, Rename, Deposit Or Open It.</p>
            )}
          </section>
        ) : null}
        {showDesk && desk ? (
          <>
            <div className="lm-stripw">
              <nav className="lm-seg lm-strip" aria-label="Desk sections">
                {(
                  [
                    ["list", tab === "watch" ? "Watchlist" : "Book"],
                    ["record", "Record"],
                    ["health", "Health"],
                    ["pm", "The PM"],
                    ["journal", "Journal"],
                  ] as [DeskTab, string][]
                ).map(([k, l]) => (
                  <button
                    key={k}
                    type="button"
                    aria-current={deskTab === k}
                    onClick={() => {
                      setDeskTab(k);
                      const el = depthRef.current;
                      const sp = el?.querySelector<HTMLElement>(".lm-spacer");
                      if (el && sp) el.scrollTo({ top: sp.offsetHeight, behavior: "smooth" });
                    }}
                  >
                    {l}
                  </button>
                ))}
              </nav>
            </div>
            <div className="lm-body">
              {deskTab === "list" && tab === "book" ? <BookTab pid={desk.id} name={desk.name} state={deskState} /> : null}
              {deskTab === "list" && tab === "watch" ? <WatchlistTab pid={desk.id} name={desk.name} /> : null}
              {deskTab === "record" ? <RecordTab key={routeDeskRoute?.intelligenceTrace ?? ""} pid={desk.id} hue={sceneDesks.find((d) => d.id === desk.id)?.text ?? "#e8ebf0"} initialTrace={routeDeskRoute?.intelligenceTrace ?? null} initialTicker={routeDeskRoute?.intelligenceTicker ?? null} /> : null}
              {deskTab === "health" ? <HealthTab pid={desk.id} /> : null}
              {deskTab === "pm" ? <PmTab pid={desk.id} onSettings={() => go(to.settings(desk.id))} /> : null}
              {deskTab === "journal" ? <JournalTab pid={desk.id} name={desk.name} /> : null}
            </div>
          </>
        ) : null}
        <div className="lm-tail" />
      </div>

      {showRun && desk && routeRun ? (
        <AnalyzeWorld key={`${desk.id}:${routeRun.mode}:${routeRun.launchMs ?? "recorded"}`} pid={desk.id} name={desk.name} phase={routeRun.phase} mode={routeRun.mode} launchMs={routeRun.launchMs} sceneRef={sceneRef} callbacksRef={reviewCb} onClose={() => go(to.desk(desk.id))} />
      ) : null}
      {showReview && desk && routeReview ? (
        <ReviewWorld key={`${desk.id}:${routeReview.mode}`} pid={desk.id} name={desk.name} mode={routeReview.mode} urlState={routeReview.state} equity={desk.equity} sceneRef={sceneRef} callbacksRef={reviewCb} onClose={() => go(to.desk(desk.id))} />
      ) : null}
      {showPos && desk && routePos ? <PositionView pid={desk.id} ticker={routePos} candidate={posCandidate} /> : null}

      {win === "ops" ? (
        <>
          <div className="lm-scrim" onClick={() => setWin(null)} />
          <OperationsWindow desks={sceneDesks} obligations={obligations} onClose={() => setWin(null)} />
        </>
      ) : null}
      {fleetWin ? (
        <>
          <div className="lm-scrim" onClick={() => go(to.fleet)} />
          <FleetWindow tab={fleetTab} forkParent={forkParent} onTab={(t) => { setFleetTab(t); if (t === "run") setForkParent(null); }} onClose={() => { bulk.cancelConfirmation(); go(to.fleet); }} />
        </>
      ) : null}
      {routeDeskRoute && routeWin ? (
        <>
          <div className="lm-scrim" onClick={() => go(to.desk(routeDeskRoute.deskId))} />
          {routeWin === "talk" ? (
            <TalkWindow key={routeDeskRoute.deskId} pid={routeDeskRoute.deskId} name={routeName} onClose={() => go(to.desk(routeDeskRoute.deskId))} />
          ) : routeWin === "commands" || routeWin === "settings" ? (
            <ControlsWindow pid={routeDeskRoute.deskId} name={routeName} universe={routeMeta?.universe} tab={routeWin} onClose={() => go(to.desk(routeDeskRoute.deskId))} />
          ) : routeWin === "manual" ? (
            <ManualTradeWindow
              key={`${routeDeskRoute.deskId}:${routeDeskRoute.manualSide ?? "buy"}:${routeDeskRoute.manualTicker ?? ""}`}
              pid={routeDeskRoute.deskId}
              name={routeName}
              initialSide={routeDeskRoute.manualSide ?? "buy"}
              initialTicker={routeDeskRoute.manualTicker}
              onBack={() => go(to.commands(routeDeskRoute.deskId))}
            />
          ) : (
            <EmergencyWindow pid={routeDeskRoute.deskId} name={routeName} onBack={() => go(to.commands(routeDeskRoute.deskId))} onRecord={() => { go(to.desk(routeDeskRoute.deskId)); setWin("ops"); }} />
          )}
        </>
      ) : null}
      <Toasts look="lm" />
    </div>
  );
}
