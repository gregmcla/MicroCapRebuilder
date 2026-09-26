/** Shared coordinates keep canvas light, SVG routes and accessible labels in
 * the same frame. Density follows available space, never a clipped fixed list. */
export function fieldLayout(width: number, height: number) {
  const compact = width < 700;
  const cx = width * 0.51;
  const cy = height * 0.43;
  const radius = Math.min(width * (compact ? 0.145 : 0.125), height * 0.27);
  const top = compact ? 108 : 100;
  const bottom = height - 100;
  const rows = Math.max(1, Math.floor((bottom - top) / 46) + 1);
  return {
    compact, cx, cy, radius, top, bottom,
    marketColumns: compact ? 1 : 2,
    marketCount: Math.min(compact ? 4 : 16, rows * (compact ? 1 : 2)),
    bookCount: Math.min(compact ? 4 : 10, rows),
    marketX: (column: number) => compact ? Math.max(46, width * 0.13) : width * (column ? 0.265 : 0.115),
    bookX: compact ? width - Math.max(46, width * 0.13) : width * 0.885,
    rowY: (index: number, count: number) => count === 1 ? (top + bottom) / 2 : top + index / (count - 1) * (bottom - top),
  };
}
