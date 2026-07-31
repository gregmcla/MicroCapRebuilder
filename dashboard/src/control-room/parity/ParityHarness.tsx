import {
  CONTROL_ROOM_CAPABILITIES,
  capabilityCounts,
  type CapabilityArea,
  type CapabilityStatus,
} from "./capabilities";
import { to } from "../router";

const AREA_ORDER: CapabilityArea[] = [
  "Fleet",
  "Portfolio",
  "Intelligence",
  "Operations",
  "Analyze",
  "Trade Review",
  "Management",
];

const STATUS_LABEL: Record<CapabilityStatus, string> = {
  live: "LIVE",
  shell: "SHELL",
  planned: "PLANNED",
  excluded: "EXCLUDED",
};

export default function ParityHarness() {
  const counts = capabilityCounts(CONTROL_ROOM_CAPABILITIES);

  return (
    <main className="parity-harness" aria-label="Phase 4 capability parity harness">
      <header className="parity-head">
        <div>
          <span className="microlabel">Development only · Phase 4 control</span>
          <h1>Capability Parity Ledger</h1>
          <p>
            Every approved classic capability has one destination. The conversational
            audit surface is the sole functional exclusion.
          </p>
        </div>
        <a href={to.fleet}>Return to Fleet</a>
      </header>
      <div className="parity-counts" aria-label="Capability totals">
        {(Object.keys(counts) as CapabilityStatus[]).map((status) => (
          <div key={status}>
            <span>{STATUS_LABEL[status]}</span>
            <b className="mono">{counts[status]}</b>
          </div>
        ))}
      </div>
      <div className="parity-groups">
        {AREA_ORDER.map((area) => {
          const rows = CONTROL_ROOM_CAPABILITIES.filter((item) => item.area === area);
          if (!rows.length) return null;
          return (
            <section key={area}>
              <h2>{area}</h2>
              <div className="parity-table" role="table" aria-label={`${area} capabilities`}>
                {rows.map((item) => (
                  <div className="parity-row" role="row" key={item.id}>
                    <span className={`parity-state ${item.status}`} role="cell">
                      {STATUS_LABEL[item.status]}
                    </span>
                    <b role="cell">{item.label}</b>
                    <span role="cell">{item.destination ?? "Intentionally absent"}</span>
                    <span className="mono" role="cell">
                      {item.stage ? `STAGE ${item.stage}` : "—"}
                    </span>
                    <span className="mono" role="cell">
                      {item.mutation ? "MUTATION" : "READ"}
                    </span>
                  </div>
                ))}
              </div>
            </section>
          );
        })}
      </div>
    </main>
  );
}
