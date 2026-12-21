import { useMemo, useState } from "react";
import { useDeskState, useScanStatus, useWatchlist } from "../../lib/hooks";
import { to } from "../../router";
import MandatePanel from "./MandatePanel";
import {
  displayScore,
  freshnessAge,
  sortWatchlist,
  unmatchedSearchNames,
  watchlistFreshness,
} from "./derive";

type WatchlistSort = "rank" | "delta" | "ticker";

function fmtDate(value: string | null | undefined): string {
  if (!value) return "Unavailable";
  const date = new Date(value);
  return Number.isFinite(date.getTime())
    ? date.toLocaleString(undefined, {
        month: "short",
        day: "numeric",
        hour: "numeric",
        minute: "2-digit",
      })
    : "Invalid timestamp";
}

export default function WatchlistView({ pid }: { pid: string }) {
  const watchlist = useWatchlist(pid);
  const scan = useScanStatus(pid);
  const { data: state } = useDeskState(pid);
  const [sort, setSort] = useState<WatchlistSort>("rank");
  const held = useMemo(
    () => new Set((state?.positions ?? []).map((position) => position.ticker.toUpperCase())),
    [state?.positions],
  );
  const candidates = useMemo(
    () => sortWatchlist(watchlist.data?.candidates ?? [], sort),
    [sort, watchlist.data?.candidates],
  );
  const freshness = watchlistFreshness(scan.data?.last_scanned);
  // No scan status yet is not "no scan recorded"; that verdict waits for the answer.
  const status = scan.isLoading
    ? "loading"
    : scan.data?.status === "running"
      ? "running"
      : scan.data?.status === "error"
        ? "failed"
        : freshness.state;
  const result = scan.data?.result;
  const unmatched = unmatchedSearchNames(scan.data?.screener_names);

  return (
    <main className="watchlist-surface" aria-label="Portfolio watchlist">
      <header className="watchlist-head">
        <div>
          <span className="microlabel">PM opportunity set</span>
          <h1>Watchlist</h1>
          <p>
            Ranked candidates from the last completed discovery record. Quotes are fetched only
            when a candidate is inspected.
          </p>
        </div>
        <div className={`watchlist-status ${status}`}>
          <span className={`led ${status === "current" ? "ok" : status === "loading" ? "off" : "warn"}`} aria-hidden="true" />
          <div>
            <b>
              {status === "loading"
                ? "Reading the scan record…"
                : status === "running"
                ? "Scan running"
                : status === "failed"
                  ? "Scan failed"
                  : status === "never"
                    ? "No scan recorded"
                    : status === "stale"
                      ? "Watchlist stale"
                      : status === "invalid"
                        ? "Freshness unknown"
                        : "Watchlist current"}
            </b>
            <span>
              {scan.data?.last_scanned
                ? `${fmtDate(scan.data.last_scanned)} · ${freshnessAge(freshness.ageMs)}`
                : status === "loading"
                  ? ""
                  : "Last-completed time unavailable"}
            </span>
          </div>
        </div>
      </header>

      {scan.isError ? (
        <div className="watchlist-source-error">
          <b>Scan status unavailable</b>
          <span>{scan.error instanceof Error ? scan.error.message : "Unknown source error"}</span>
          <button type="button" onClick={() => scan.refetch()}>Retry</button>
        </div>
      ) : null}
      {scan.data?.status === "error" ? (
        <div className="watchlist-source-error">
          <b>Last scan failed</b>
          <span>{scan.data.error || scan.data.message || "No failure detail was returned."}</span>
        </div>
      ) : null}
      {unmatched ? <p className="watchlist-names-note">{unmatched}</p> : null}

      <div className="watchlist-facts">
        <div><span>Board</span><b>{watchlist.data?.total ?? "—"}</b></div>
        <div><span>Held on board</span><b>{watchlist.data ? candidates.filter((row) => held.has(row.ticker.toUpperCase())).length : "—"}</b></div>
        <div><span>Evaluated</span><b>{result?.evaluated ?? (scan.isLoading ? "—" : "Not in last status")}</b></div>
        <div><span>Discovered</span><b>{result?.discovered ?? (scan.isLoading ? "—" : "Not in last status")}</b></div>
        <div><span>Active after scan</span><b>{result?.total_active ?? watchlist.data?.total ?? "—"}</b></div>
      </div>

      <MandatePanel pid={pid} />

      <div className="watchlist-controls">
        <span>{watchlist.data ? `${candidates.length} verified rows` : "Reading rows…"}</span>
        <div aria-label="Sort watchlist">
          {(["rank", "delta", "ticker"] as WatchlistSort[]).map((value) => (
            <button
              key={value}
              type="button"
              className={sort === value ? "on" : ""}
              aria-pressed={sort === value}
              onClick={() => setSort(value)}
            >
              {value}
            </button>
          ))}
        </div>
      </div>

      {watchlist.isError ? (
        <div className="watchlist-empty failure">
          <b>Watchlist source unavailable</b>
          <p>{watchlist.error instanceof Error ? watchlist.error.message : "Unknown source error"}</p>
          <button type="button" onClick={() => watchlist.refetch()}>Retry watchlist</button>
        </div>
      ) : watchlist.isLoading ? (
        <div className="watchlist-empty">Reading scored candidates…</div>
      ) : candidates.length ? (
        <div className="watchlist-table-wrap">
          <table className="watchlist-table">
            <thead>
              <tr>
                <th>Rank</th>
                <th>Ticker</th>
                <th title="Raw factor score plus 0.3 of its change since the last scan. The board is ranked by it.">Blended score</th>
                <th>Δ score</th>
                <th>Sector</th>
                <th>Discovery source</th>
                <th>Added</th>
                <th>Heat</th>
                <th>Evidence</th>
              </tr>
            </thead>
            <tbody>
              {candidates.map((candidate, index) => {
                const isHeld = held.has(candidate.ticker.toUpperCase());
                return (
                  <tr key={candidate.ticker}>
                    <td>{String(index + 1).padStart(3, "0")}</td>
                    <td>
                      <a href={to.position(pid, candidate.ticker, "watchlist")}>
                        {candidate.ticker}
                      </a>
                      {isHeld ? <span className="held-mark">HELD</span> : null}
                    </td>
                    <td className={candidate.score >= 70 ? "pos" : ""}>
                      {displayScore(candidate).value.toFixed(1)}
                    </td>
                    <td className={candidate.score_delta == null ? "" : candidate.score_delta >= 0 ? "pos" : "neg"}>
                      {candidate.score_delta == null
                        ? "Unavailable"
                        : `${candidate.score_delta > 0 ? "+" : ""}${candidate.score_delta.toFixed(1)} pts`}
                    </td>
                    <td>{candidate.sector || "Unavailable"}</td>
                    <td>{candidate.source || "Unavailable"}</td>
                    <td>{candidate.added_date || "Unavailable"}</td>
                    <td>{candidate.social_heat || "Not supplied"}</td>
                    <td title={candidate.notes || "No notes supplied"}>
                      {candidate.notes || "Open to fetch quote + issuer evidence"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="watchlist-empty">
          <b>
            {scan.data?.status === "running"
              ? "Scan is running; no current candidates are loaded."
              : scan.data?.last_scanned
                ? "The completed scan returned no current candidates."
                : "No scan has populated this watchlist."}
          </b>
          <p>This state is preserved as returned; no candidates are synthesized.</p>
        </div>
      )}
    </main>
  );
}
