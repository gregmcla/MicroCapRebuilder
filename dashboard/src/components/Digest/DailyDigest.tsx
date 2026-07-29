import { useState } from "react";
import type React from "react";
import "./digest.css";
import { useDigest } from "../../hooks/useDigest";
import { useOverview } from "../../hooks/usePortfolios";
import { usePortfolioStore } from "../../lib/store";
import BookHero from "./BookHero";
import BookStats from "./BookStats";
import PortfolioCompare from "./PortfolioCompare";
import SinceYesterdayStrip from "./SinceYesterdayStrip";
import OverviewPage from "../OverviewPage";
import DigestActions from "./DigestActions";

const keyAct = (fn: () => void) => (e: React.KeyboardEvent) => {
  if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fn(); }
};

export default function DailyDigest() {
  const [range, setRange] = useState("3M");
  const [gridView, setGridView] = useState(false);
  const setPortfolio = usePortfolioStore((s) => s.setPortfolio);
  const { data, isLoading } = useDigest(range);
  const { data: overview } = useOverview();

  if (gridView) {
    return (
      <div className="digest">
        <div className="reg" style={{ borderBottom: "none" }}>
          <div className="gridtoggle" onClick={() => setGridView(false)}
            role="button" tabIndex={0} onKeyDown={keyAct(() => setGridView(false))}>&#9666; Back to Digest</div>
        </div>
        <OverviewPage />
      </div>
    );
  }
  if (isLoading || !data) return <div className="digest"><div className="reg skeleton" style={{ height: 600 }} /></div>;

  return (
    <div className="digest">
      <DigestActions />
      <div className="aurora" />
      <BookHero data={data.book} range={range} onRange={setRange} />
      <BookStats ov={overview} />
      <PortfolioCompare rows={data.portfolios.filter(p => !p.error)} onGrid={() => setGridView(true)} onSelect={setPortfolio} />
      <SinceYesterdayStrip recap={data.recap} />
    </div>
  );
}
