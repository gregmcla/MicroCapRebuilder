/** Top bar: the MCR mark (Home) and the desk in focus on the left; the four
 *  places, Update all, sound and the clock on the right. Market state, benchmarks and the integrity lights live
 *  in the bottom strip; on a phone the top bar keeps the market state and any
 *  integrity warnings, and the places move to the tab bar. */

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useOverview } from "../lib/hooks";
import { to } from "../router";
import {
  cycleSoundMode,
  getSoundMode,
  previewSoundMode,
  SOUND_MODE_DESCRIPTION,
  SOUND_MODE_LABEL,
  subscribeSoundMode,
} from "../../lib/sounds";
import MainNav from "./MainNav";
import UpdateAllButton from "./UpdateAllButton";
import { useFocusPid } from "./useFocusPid";
import MarketState from "./MarketState";
import McrMark from "./McrMark";
import { useIntegrity } from "./useIntegrity";
import { setWorldOn, useWorldFits } from "../world/worldSwitch";

function etClock(): string {
  return new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York",
    hour12: false,
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).format(new Date());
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
  // Analyze keeps this bar on a phone, where the new view does not open.
  const worldFits = useWorldFits();
  const { data: overview } = useOverview();
  const integrity = useIntegrity();
  const focusPid = useFocusPid();
  const focusName = focusPid ? overview?.portfolios?.find((p) => p.id === focusPid)?.name : undefined;

  return (
    <header className="topbar">
      <div className="id">
        <a className="brand-home" href={to.fleet} aria-label="MCR: go to Fleet home">
          <McrMark />
        </a>
        {focusName && focusPid ? (
          <a className="crumb" href={to.desk(focusPid)} title={`Open ${focusName}`}>
            {focusName}
          </a>
        ) : null}
      </div>
      <MainNav className="topnav" />
      <UpdateAllButton className="topupdate" />
      {/* Phone only: market state and the warnings among the integrity lights. */}
      <MarketState className="phone-only" />
      <div className="integrity">
        {integrity.map((light) => (
          <span key={light.key} className="ic">
            <span className={"led " + light.led} aria-hidden="true"></span>
            {light.label}
          </span>
        ))}
      </div>
      {!worldFits ? null : (
        <button
          type="button"
          className="sound-control"
          title="Open the new Liquid Metal view. You can come back from its Operations window."
          onClick={() => {
            setWorldOn(true);
            window.location.reload();
          }}
        >
          <b>New View</b>
        </button>
      )}
      <SoundControl />
      <Clock />
    </header>
  );
}
