/** What needs attention, at the top of Operations: every obligation the Decision Dock
 *  used to show, and the status lights' detail that used to sit in a popover. */

import { useIntegrity, type IntegrityLight } from "../chrome/useIntegrity";
import { useObligations } from "../lib/hooks";
import type { Obligation } from "../lib/types";
import { to } from "../router";

function hrefOf(o: Obligation): string {
  if (o.kind === "pending_batch") {
    const mode = o.batch?.mode;
    return to.review(o.portfolio_id, undefined, mode === "buys_only" || mode === "sells_only" ? mode : "full");
  }
  if (o.kind === "analysis_running") return to.observatory(o.portfolio_id, "running");
  return to.desk(o.portfolio_id);
}

export function OperationsAlertsView({ items, lights, pid }: { items: Obligation[]; lights: IntegrityLight[]; pid: string | null }) {
  const shown = pid ? items.filter((o) => o.portfolio_id === pid) : items;
  const notes = lights.filter((l) => l.led !== "ok");
  if (!shown.length && !notes.length) return null;
  return (
    <section className="ops-alerts" aria-label="Needs attention">
      <h3>Needs Attention</h3>
      {shown.map((o) => (
        <a key={`${o.kind}:${o.portfolio_id}:${o.headline}`} className="ops-alert" href={hrefOf(o)}>
          <b>{o.name}</b>
          <span>{o.headline}</span>
          {o.detail ? <small>{o.detail}</small> : null}
        </a>
      ))}
      {notes.flatMap((l) =>
        l.detail.map((line) => (
          <p key={`${l.key}:${line}`} className="ops-alert-note">
            {line}
          </p>
        )),
      )}
    </section>
  );
}

export default function OperationsAlerts({ pid }: { pid: string | null }) {
  const { data } = useObligations();
  const lights = useIntegrity();
  return <OperationsAlertsView items={data?.items ?? []} lights={lights} pid={pid} />;
}
