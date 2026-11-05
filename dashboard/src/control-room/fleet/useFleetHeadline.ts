/** The fleet headline Home shows: year-to-date return and the Today figures.
 *  Shared by desktop Home and phone Home so both print the same numbers. */

import { useQueries } from "@tanstack/react-query";
import type { OverviewData, PortfolioSummary } from "../../lib/types";
import { crApi } from "../lib/api";
import { sessionFiguresOf } from "../lib/sessionFigures";
import { ytdReturn } from "./homeModel";

export function useFleetHeadline(overview: OverviewData | undefined, desks: PortfolioSummary[]) {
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
  const figures = overview
    ? sessionFiguresOf({
        session: overview.session,
        equity: overview.total_equity,
        regular: overview.total_regular_session_pnl ?? overview.total_day_pnl,
        extended: overview.total_extended_hours_pnl ?? 0,
        status: overview.session_status,
      })
    : null;
  return { ytd, figures };
}
