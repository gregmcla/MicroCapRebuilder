/** Bottom strip: where the market stands (state, benchmarks, regime) and the
 *  Status button for the fleet's integrity lights. On a phone it is the tab
 *  bar instead, carrying the four places. */

import { useIndices, useOverview } from "../lib/hooks";
import { pct } from "../lib/format";
import MainNav from "./MainNav";
import MarketState from "./MarketState";
import StatusButton, { StatusLink } from "./StatusButton";
import { Clock, SoundControl } from "./Topbar";

function Benchmark({ label, value, change }: { label: string; value: string; change?: number }) {
  return (
    <span className="readout">
      <span className="microlabel">{label}</span>
      <span className="val">
        {value}
        {change !== undefined ? <small className={change < 0 ? "neg" : "pos"}> {pct(change)}</small> : null}
      </span>
    </span>
  );
}

export default function BottomStrip() {
  const { data: overview } = useOverview();
  const { data: indices } = useIndices();
  const regime = overview?.portfolios?.find((p) => p.regime)?.regime ?? null;
  const round = (v: number) => Math.round(v).toLocaleString("en-US");

  return (
    <footer className="bottomstrip">
      <div className="market">
        <MarketState />
        {indices && (
          <>
            <Benchmark label="S&P" value={round(indices.sp500.value)} change={indices.sp500.change_pct} />
            <Benchmark label="RUT" value={round(indices.russell2000.value)} change={indices.russell2000.change_pct} />
            <Benchmark label="VIX" value={indices.vix.value.toFixed(2)} />
          </>
        )}
        {regime && <Benchmark label="Regime" value={regime[0].toUpperCase() + regime.slice(1).toLowerCase()} />}
      </div>
      <StatusButton />
      <div className="strip-right desktop-only">
        <StatusLink />
        <SoundControl />
        <Clock />
      </div>
      <MainNav className="viewnav" />
    </footer>
  );
}
