/** System heartbeat ribbon — port of b-common.js ribbon(), fed by
 *  GET /api/system/events (every analyze, execute, scan and book-write). */

import { useSystemEvents } from "../lib/hooks";
import type { SystemEvent } from "../lib/types";

function hhmm(ts: string): string {
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts.slice(11, 16) || "—";
  return new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York",
    hour12: false,
    hour: "2-digit",
    minute: "2-digit",
  }).format(d);
}

function EventLine({ ev }: { ev: SystemEvent }) {
  const text = ev.text.replace(new RegExp(`^${ev.kind}\\s+`, "i"), "");
  return (
    <div className="ev">
      <span className="tm">{hhmm(ev.ts)}</span>
      <span
        className={"led " + (ev.level === "fault" ? "fault" : ev.level)}
        style={{ width: 5, height: 5 }}
        aria-hidden="true"
      ></span>
      <span className="what">
        <b>{ev.kind}</b> {text}
      </span>
    </div>
  );
}

export default function Ribbon() {
  const { data: events } = useSystemEvents();
  const list = events ?? [];
  return (
    <section className="ribbon" aria-label="System heartbeat">
      <div className="microlabel">
        System heartbeat — today
        <span className="legend">every analyze, execute, scan, ingest and book-write, newest first</span>
      </div>
      <div className="evgrid">
        {list.length === 0 ? (
          <div className="ev">
            <span className="tm">—</span>
            <span className="led off" style={{ width: 5, height: 5 }} aria-hidden="true"></span>
            <span className="what">no recorded events yet today</span>
          </div>
        ) : (
          list.slice(0, 12).map((ev, i) => <EventLine key={ev.ts + ev.kind + i} ev={ev} />)
        )}
      </div>
    </section>
  );
}
