// Watchlist tab: the whole board, sortable, with how fresh it is.
import { useMemo, useState } from "react";
import { useDeskState, useScanStatus, useWatchlist } from "../../lib/hooks";
import { to } from "../../router";
import { displayScore, freshnessAge, unmatchedSearchNames, watchlistFreshness } from "../../portfolio/watchlist/derive";
import { SortHead, Stat, SourceError, type SortDir } from "./common";
import MandateSection from "./MandateSection";
import { dateTime, shortDate, titleWords } from "./text";

type Key = "rank" | "ticker" | "score" | "delta" | "sector" | "source" | "added";
const TEXT_KEYS: Key[] = ["rank", "ticker", "sector", "source"];

export default function WatchlistTab({ pid, name }: { pid: string; name: string }) {
  const watchlist = useWatchlist(pid);
  const scan = useScanStatus(pid);
  const { data: state } = useDeskState(pid);
  const [sort, setSort] = useState<Key>("score");
  const [dir, setDir] = useState<SortDir>(-1);
  const held = useMemo(() => new Set((state?.positions ?? []).map((p) => p.ticker.toUpperCase())), [state?.positions]);
  const rows = useMemo(() => {
    const out = (watchlist.data?.candidates ?? []).map((c, i) => ({
      c,
      rank: i + 1,
      ticker: c.ticker,
      score: displayScore(c).value,
      delta: c.score_delta ?? -Infinity,
      sector: c.sector ?? "",
      source: c.source ?? "",
      added: c.added_date ?? "",
    }));
    return out.sort((a, b) => {
      const A = a[sort];
      const B = b[sort];
      return (A < B ? -1 : A > B ? 1 : 0) * dir;
    });
  }, [watchlist.data?.candidates, sort, dir]);
  const onSort = (k: Key) => {
    if (k === sort) setDir((d) => (d > 0 ? -1 : 1));
    else {
      setSort(k);
      setDir(TEXT_KEYS.includes(k) ? 1 : -1);
    }
  };
  const fresh = watchlistFreshness(scan.data?.last_scanned);
  // No scan status yet is not "no scan recorded"; that verdict waits for the answer.
  const status = scan.isLoading
    ? "Reading The Scan Record"
    : scan.data?.status === "running"
      ? "Scan Running"
      : scan.data?.status === "error"
        ? "Scan Failed"
        : fresh.state === "never"
          ? "No Scan Recorded"
          : fresh.state === "stale"
            ? "Watchlist Stale"
            : fresh.state === "invalid"
              ? "Freshness Unknown"
              : "Watchlist Current";
  const bad = status !== "Watchlist Current" && status !== "Scan Running" && !scan.isLoading;
  const result = scan.data?.result;
  const unmatched = unmatchedSearchNames(scan.data?.screener_names);
  const head = { sort, dir, onSort };
  return (
    <>
    <section className="lm-sec">
      <h2>Watchlist</h2>
      <p className="lm-lead">
        {name}, {watchlist.data?.total ?? "—"} on the board.{" "}
        <span className={bad ? "amb" : undefined}>{status}</span>
        {scan.data?.last_scanned ? `, ${dateTime(scan.data.last_scanned)}, ${freshnessAge(fresh.ageMs)}` : ""}.
      </p>
      {scan.isError ? <SourceError title="Scan Status Unavailable" error={scan.error} onRetry={() => scan.refetch()} /> : null}
      {scan.data?.status === "error" ? (
        <div className="lm-warn">
          <b>Last Scan Failed</b>
          {scan.data.error || scan.data.message || "No failure detail was returned."}
        </div>
      ) : null}
      {unmatched ? <p className="lm-warn" style={{ marginTop: 10 }}>{unmatched}</p> : null}
      <div className="lm-stats">
        <Stat value={result?.evaluated ?? "—"} label="Evaluated" />
        <Stat value={result?.discovered ?? "—"} label="Discovered" />
        <Stat value={result?.total_active ?? watchlist.data?.total ?? "—"} label="Active After Scan" />
        <Stat value={rows.filter((r) => held.has(r.ticker.toUpperCase())).length} label="Held On Board" />
      </div>
      {watchlist.isError ? (
        <SourceError title="Watchlist Unavailable" error={watchlist.error} onRetry={() => watchlist.refetch()} />
      ) : watchlist.isLoading ? (
        <p className="lm-empty">Reading scored candidates…</p>
      ) : rows.length ? (
        <table className="lm-tb">
          <thead>
            <tr>
              <SortHead k="rank" label="Rank" right {...head} />
              <SortHead k="ticker" label="Ticker" {...head} />
              <SortHead k="score" label="Blended score" right {...head} />
              <SortHead k="delta" label="Change" right {...head} />
              <SortHead k="sector" label="Sector" {...head} />
              <SortHead k="source" label="Source" {...head} />
              <SortHead k="added" label="Added" {...head} />
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const open = () => {
                location.hash = to.position(pid, r.ticker, "watchlist");
              };
              const d = r.c.score_delta;
              return (
                <tr key={r.ticker} tabIndex={0} title={r.c.notes || undefined} onClick={open} onKeyDown={(e) => e.key === "Enter" && open()}>
                  <td className="r">{r.rank}</td>
                  <td style={{ fontWeight: 600 }}>
                    {r.ticker}
                    {held.has(r.ticker.toUpperCase()) ? <span className="lm-held"> Held</span> : null}
                  </td>
                  <td className="r">{r.score.toFixed(1)}</td>
                  <td className={`r ${d == null ? "" : d >= 0 ? "pos" : "neg"}`}>{d == null ? "" : `${d > 0 ? "+" : d < 0 ? "−" : ""}${Math.abs(d).toFixed(1)}`}</td>
                  <td>{r.sector}</td>
                  <td>{titleWords(r.source)}</td>
                  <td>{shortDate(r.added)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : (
        <p className="lm-empty">
          {scan.data?.status === "running"
            ? "A scan is running. No candidates are loaded yet."
            : scan.data?.last_scanned
              ? "The last scan returned no candidates."
              : "No scan has filled this watchlist. Run a scan to build it."}
        </p>
      )}
    </section>
    <MandateSection pid={pid} />
    </>
  );
}
