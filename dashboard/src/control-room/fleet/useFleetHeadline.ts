/** The fleet headline Home shows: year-to-date return, and the session P&L
 *  (today while the market is open, else the last full session). Shared by
 *  desktop Home and phone Home so both print the same numbers. */

import { useQueries } from "@tanstack/react-query";
import type { OverviewData, PortfolioState, PortfolioSummary } from "../../lib/types";
import { crApi } from "../lib/api";
import { lastSession, sessionLabel, sessionMove, ytdReturn } from "./homeModel";

export function useFleetHeadline(
  overview: OverviewData | undefined,
  desks: PortfolioSummary[],
  stateById: Map<string, PortfolioState>,
  marketOpen: boolean,
) {
  const sessions = desks.map((d) => lastSession(stateById.get(d.id)?.snapshots)).filter((s): s is NonNullable<typeof s> => !!s);
  const lastDate = sessions.map((s) => s.date).sort().at(-1);
  const lastPnl = sessions.filter((s) => s.date === lastDate).reduce((sum, s) => sum + sessionMove(s).pnl, 0);
  // Today while the market is open, else the last full session; the percent
  // is against the equity the day started with.
  // Year to date: the same histories the desk cards draw (shared cache).
  const histories = useQueries({
    queries: desks.map((d) => ({
      queryKey: ["cr", "equity-curve", d.id],
      queryFn: () => crApi.equityCurve(d.id),
      staleTime: 300_000,
      refetchInterval: 300_000,
    })),
  });
  const yearET = Number(new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", year: "numeric" }).format(new Date()));
  const ytd = overview ? ytdReturn(histories.map((h) => h.data?.points), yearET, overview.total_return_pct) : null;
  const session = overview
    ? marketOpen
      ? { label: "Today", pnl: overview.total_day_pnl }
      : lastDate
        ? { label: `${sessionLabel(lastDate)} session`, pnl: lastPnl }
        : null
    : null;
  const sessionBase = overview && session ? overview.total_equity - session.pnl : 0;
  const sessionPct = sessionBase > 0 && session ? (session.pnl / sessionBase) * 100 : 0;
  return { ytd, session, sessionPct };
}
