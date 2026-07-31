import type { ChartData, Position } from "../../../lib/types";
import { usd } from "../../lib/format";
import { marketTimeMilliseconds, operativeStop } from "./derive";

const WIDTH = 480;
const HEIGHT = 236;
const PAD = { top: 18, right: 50, bottom: 24, left: 8 };

function finitePositive(value: number | null | undefined): value is number {
  return typeof value === "number" && Number.isFinite(value) && value > 0;
}

function chartDate(value: number): Date {
  return new Date(marketTimeMilliseconds(value) ?? 0);
}

function linePath(
  values: Array<number | null>,
  x: (index: number) => number,
  y: (value: number) => number,
): string {
  let active = false;
  return values
    .map((value, index) => {
      if (value == null || !Number.isFinite(value)) {
        active = false;
        return "";
      }
      const command = active ? "L" : "M";
      active = true;
      return `${command}${x(index).toFixed(1)} ${y(value).toFixed(1)}`;
    })
    .filter(Boolean)
    .join(" ");
}

function Overlay({
  label,
  value,
  y,
  className,
}: {
  label: string;
  value: number;
  y: (value: number) => number;
  className: string;
}) {
  const yPos = y(value);
  return (
    <g className={`position-chart-overlay ${className}`}>
      <line x1={PAD.left} x2={WIDTH - PAD.right} y1={yPos} y2={yPos} />
      <text x={WIDTH - PAD.right + 4} y={yPos + 3}>
        {label}
      </text>
    </g>
  );
}

export default function PositionPriceChart({
  chart,
  position,
}: {
  chart: ChartData;
  position: Position | null;
}) {
  const points = chart.data.filter(
    (point) =>
      finitePositive(point.open) &&
      finitePositive(point.high) &&
      finitePositive(point.low) &&
      finitePositive(point.close),
  );
  if (points.length < 2) return null;

  const stop = position ? operativeStop(position).price : null;
  const overlays = position
    ? [position.avg_cost_basis, position.take_profit, stop].filter(finitePositive)
    : [];
  const lows = points.map((point) => point.low);
  const highs = points.map((point) => point.high);
  const rawMin = Math.min(...lows, ...overlays);
  const rawMax = Math.max(...highs, ...overlays);
  const rawSpan = rawMax - rawMin || rawMax * 0.05 || 1;
  const min = rawMin - rawSpan * 0.06;
  const max = rawMax + rawSpan * 0.06;
  const span = max - min;
  const plotWidth = WIDTH - PAD.left - PAD.right;
  const plotHeight = HEIGHT - PAD.top - PAD.bottom;
  const x = (index: number) =>
    PAD.left + (index / Math.max(1, points.length - 1)) * plotWidth;
  const y = (value: number) => PAD.top + ((max - value) / span) * plotHeight;
  const candleWidth = Math.max(0.8, Math.min(4.5, (plotWidth / points.length) * 0.58));
  const showCandles = points.length <= 140;
  const closePath = linePath(
    points.map((point) => point.close),
    x,
    y,
  );
  const sma20 = linePath(chart.indicators.sma_20.slice(-points.length), x, y);
  const sma50 = linePath(chart.indicators.sma_50.slice(-points.length), x, y);

  return (
    <figure className="position-chart">
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={`${chart.ticker} price chart`}>
        {[0, 1, 2, 3, 4].map((index) => {
          const value = max - (span * index) / 4;
          const yPos = y(value);
          return (
            <g className="position-chart-grid" key={index}>
              <line x1={PAD.left} x2={WIDTH - PAD.right} y1={yPos} y2={yPos} />
              <text x={WIDTH - PAD.right + 4} y={yPos + 3}>
                {usd(value, { cents: value < 100 })}
              </text>
            </g>
          );
        })}
        {showCandles
          ? points.map((point, index) => {
              const rising = point.close >= point.open;
              const bodyTop = y(Math.max(point.open, point.close));
              const bodyBottom = y(Math.min(point.open, point.close));
              return (
                <g
                  key={`${point.time}-${index}`}
                  className={`position-candle ${rising ? "up" : "down"}`}
                >
                  <line x1={x(index)} x2={x(index)} y1={y(point.high)} y2={y(point.low)} />
                  <rect
                    x={x(index) - candleWidth / 2}
                    y={bodyTop}
                    width={candleWidth}
                    height={Math.max(1, bodyBottom - bodyTop)}
                  />
                </g>
              );
            })
          : null}
        <path className="position-close-line" d={closePath} />
        {sma20 ? <path className="position-sma sma20" d={sma20} /> : null}
        {sma50 ? <path className="position-sma sma50" d={sma50} /> : null}
        {position && finitePositive(position.avg_cost_basis) ? (
          <Overlay label="ENTRY" value={position.avg_cost_basis} y={y} className="entry" />
        ) : null}
        {position && finitePositive(position.take_profit) ? (
          <Overlay label="TARGET" value={position.take_profit} y={y} className="target" />
        ) : null}
        {finitePositive(stop) ? <Overlay label="STOP" value={stop} y={y} className="stop" /> : null}
        <text className="position-chart-date" x={PAD.left} y={HEIGHT - 5}>
          {chartDate(points[0].time).toLocaleDateString(undefined, {
            month: "short",
            day: "numeric",
          })}
        </text>
        <text className="position-chart-date end" x={WIDTH - PAD.right} y={HEIGHT - 5}>
          {chartDate(points[points.length - 1].time).toLocaleDateString(undefined, {
            month: "short",
            day: "numeric",
          })}
        </text>
      </svg>
      <figcaption>
        <span><i className="close" />Close</span>
        <span><i className="sma20" />SMA 20</span>
        <span><i className="sma50" />SMA 50</span>
        <span>{points.length} priced intervals</span>
      </figcaption>
    </figure>
  );
}
