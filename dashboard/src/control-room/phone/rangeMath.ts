/** Shared stop-to-target scale for the phone: −15% to +30% of the current
 *  price, so every holding and proposal bar lines up. */

export const LO = -15;
export const HI = 30;
export const NEAR_STOP_PCT = 3;

export const at = (pct: number) => (Math.max(LO, Math.min(HI, pct)) - LO) / (HI - LO);

export function rangeGeometry(stopPct: number, targetPct: number, entryPct: number | null) {
  return { stopX: at(stopPct), nowX: at(0), targetX: at(targetPct), entryX: entryPct === null ? null : at(entryPct) };
}

/** True when the stop is closer than 3% below the price. */
export function isNear(stopPct: number): boolean {
  return -stopPct < NEAR_STOP_PCT;
}

/** Stop, target and entry as % from the current price; the stop is the
 *  operative one when the risk layer has computed it. */
export function holdingRange(p: {
  current_price: number;
  stop_loss: number;
  take_profit: number;
  avg_cost_basis: number;
  stop_distance_pct?: number | null;
}) {
  const stopPct = p.stop_distance_pct != null ? -p.stop_distance_pct : (p.stop_loss / p.current_price - 1) * 100;
  return {
    stopPct,
    targetPct: (p.take_profit / p.current_price - 1) * 100,
    entryPct: (p.avg_cost_basis / p.current_price - 1) * 100,
  };
}

