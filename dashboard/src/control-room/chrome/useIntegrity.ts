/** The fleet's integrity lights (quotes, scan, portfolios, ledgers), derived
 *  from the status vector and obligations. The phone top bar shows the
 *  warnings; on desktop they live behind the Status button in the bottom strip. */
import { useObligations, useStatusVector } from "../lib/hooks";
import type { Led } from "../lib/types";

export interface IntegrityLight {
  key: "quotes" | "scan" | "portfolios" | "ledgers";
  led: Led;
  /** The compact readout, e.g. "SCAN 4✓ 1⚠". */
  label: string;
  /** One line per desk that is not clean, or a single all-clear line. */
  detail: string[];
}

export function useIntegrity(): IntegrityLight[] {
  const { data: vector } = useStatusVector();
  const { data: obligations } = useObligations();
  const desks = vector?.desks ?? [];
  const frozen = (obligations?.items ?? []).filter((o) => o.kind === "frozen_quotes");
  const diverged = (obligations?.items ?? []).filter((o) => o.kind === "ledger_divergence");
  const degraded = desks.filter((d) => d.exceptions.some((e) => e.code === "SCAN_DEGRADED"));
  const scanOk = Math.max(0, desks.filter((d) => d.status === "active").length - degraded.length);
  const faulted = desks.filter((d) => d.led === "fault");

  return [
    {
      key: "quotes",
      led: frozen.length ? "warn" : "ok",
      label: frozen.length ? "QUOTES ⚠" : "QUOTES ✓",
      detail: frozen.length ? frozen.map((o) => `${o.name}: ${o.headline}`) : ["Every desk is pricing live."],
    },
    {
      key: "scan",
      led: degraded.length ? "warn" : "ok",
      label: degraded.length ? `SCAN ${scanOk}✓ ${degraded.length}⚠` : "SCAN ✓",
      detail: degraded.length
        ? degraded.map((d) => `${d.name}: ${d.exceptions.find((e) => e.code === "SCAN_DEGRADED")?.text ?? "scan degraded"}`)
        : [`All ${scanOk} active desks scanned clean.`],
    },
    {
      key: "portfolios",
      led: faulted.length ? "fault" : "ok",
      label: faulted.length ? "PORTFOLIOS ⚠" : "PORTFOLIOS ✓",
      detail: faulted.length
        ? faulted.map((d) => `${d.name}: ${d.exceptions.filter((e) => !e.info).map((e) => e.text).join("; ") || "fault"}`)
        : ["No desk reports a fault."],
    },
    {
      key: "ledgers",
      led: diverged.length ? "fault" : "ok",
      label: diverged.length ? "LEDGERS ⚠" : "LEDGERS ✓",
      detail: diverged.length
        ? diverged.map((o) => `${o.name}: ${o.headline} — ${o.detail}`)
        : ["No divergence found after the last fill; mcr verify reconciles the books on demand."],
    },
  ];
}
