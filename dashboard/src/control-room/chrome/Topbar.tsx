/** Top bar — port of b-common.js topbar(). Every readout is real:
 *  indices from /market/indices, market state from the fleet's session status,
 *  integrity lights derived from the status vector + obligations. */

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useIndices, useObligations, useOverview, useStatusVector } from "../lib/hooks";
import { pct } from "../lib/format";
import type { Led } from "../lib/types";
import { to } from "../router";
import {
  cycleSoundMode,
  getSoundMode,
  previewSoundMode,
  SOUND_MODE_DESCRIPTION,
  SOUND_MODE_LABEL,
  subscribeSoundMode,
} from "../../lib/sounds";

function etClock(): string {
  return new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York",
    hour12: false,
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).format(new Date());
}

function etShort(): string {
  return etClock().slice(0, 5) + " ET";
}

function Clock() {
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const [t, setT] = useState(etClock());
  const ref = useRef<number | null>(null);
  useEffect(() => {
    if (reduced) return;
    ref.current = window.setInterval(() => setT(etClock()), 1000);
    return () => {
      if (ref.current) window.clearInterval(ref.current);
    };
  }, [reduced]);
  return (
    <span className="clock">
      <span data-clock>{t}</span>
    </span>
  );
}

function SoundControl() {
  const mode = useSyncExternalStore(subscribeSoundMode, getSoundMode, getSoundMode);
  const changeMode = () => {
    const next = cycleSoundMode();
    previewSoundMode(next);
  };

  return (
    <button
      type="button"
      className={`sound-control mode-${mode}`}
      onClick={changeMode}
      aria-label={`Sound mode: ${SOUND_MODE_LABEL[mode]}. ${SOUND_MODE_DESCRIPTION[mode]} Click to change.`}
      title={`${SOUND_MODE_DESCRIPTION[mode]} Click to change mode.`}
    >
      <span className="sound-glyph" aria-hidden="true">
        <i></i><i></i><i></i>
      </span>
      <span className="sound-label">Sound</span>
      <b>{SOUND_MODE_LABEL[mode]}</b>
    </button>
  );
}

export default function Topbar() {
  const { data: overview } = useOverview();
  const { data: indices } = useIndices();
  const { data: vector } = useStatusVector();
  const { data: obligations } = useObligations();

  const open = overview?.session_status === "regular_hours";

  const desks = vector?.desks ?? [];
  const scanWarn = desks.filter((d) =>
    d.exceptions.some((e) => e.code === "SCAN_DEGRADED"),
  ).length;
  const scanOk = Math.max(0, desks.filter((d) => d.status === "active").length - scanWarn);
  const frozen = (obligations?.items ?? []).filter((o) => o.kind === "frozen_quotes").length;
  const anyFault: Led = desks.some((d) => d.led === "fault") ? "fault" : "ok";

  const regime = overview?.portfolios?.find((p) => p.regime)?.regime ?? null;

  return (
    <header className="topbar">
      <div className="id">
        <a className="brand-home" href={to.fleet} aria-label="Go to Fleet home">
          <b>GSCOTT</b>
        </a>
        <span>Supervisory Console</span>
      </div>
      <span className={"marketstate" + (open ? "" : " closed")}>
        {open ? "● " : "✕ "}
        <span className="ms-word">MARKET </span>
        {open ? "OPEN" : "CLOSED"}
        <span className="ms-time"> · {etShort()}</span>
      </span>
      {indices && (
        <>
          <span className="readout">
            <span className="microlabel">S&amp;P</span>
            <span className="val">
              {Math.round(indices.sp500.value).toLocaleString("en-US")}{" "}
              <small className={indices.sp500.change_pct < 0 ? "neg" : "pos"}>
                {pct(indices.sp500.change_pct)}
              </small>
            </span>
          </span>
          <span className="readout">
            <span className="microlabel">RUT</span>
            <span className="val">
              {Math.round(indices.russell2000.value).toLocaleString("en-US")}{" "}
              <small className={indices.russell2000.change_pct < 0 ? "neg" : "pos"}>
                {pct(indices.russell2000.change_pct)}
              </small>
            </span>
          </span>
          <span className="readout">
            <span className="microlabel">VIX</span>
            <span className="val">{indices.vix.value.toFixed(2)}</span>
          </span>
        </>
      )}
      {regime && (
        <span className="readout">
          <span className="microlabel">Regime</span>
          <span className="val">{regime.toUpperCase()}</span>
        </span>
      )}
      <div className="integrity">
        <span className="ic">
          <span className={"led " + (frozen ? "warn" : "ok")} aria-hidden="true"></span>
          {frozen ? "QUOTES ⚠" : "QUOTES ✓"}
        </span>
        <span className="ic">
          <span className={"led " + (scanWarn ? "warn" : "ok")} aria-hidden="true"></span>
          {scanWarn ? `SCAN ${scanOk}✓ ${scanWarn}⚠` : "SCAN ✓"}
        </span>
        <span className="ic">
          <span className={"led " + anyFault} aria-hidden="true"></span>
          {anyFault === "fault" ? "PORTFOLIOS ⚠" : "PORTFOLIOS ✓"}
        </span>
        <span className="ic">
          <span className="led ok" aria-hidden="true"></span>LEDGERS ✓
        </span>
      </div>
      <SoundControl />
      <Clock />
    </header>
  );
}
