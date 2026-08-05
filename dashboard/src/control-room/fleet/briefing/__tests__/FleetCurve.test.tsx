import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { FleetCurve } from "../FleetBriefing";

describe("FleetCurve", () => {
  it("uses a normalized book path so its reveal never truncates on wide screens", () => {
    const html = renderToStaticMarkup(
      <FleetCurve
        book={[100, 104, 109, 112]}
        spy={[100, 101, 103, 105]}
        range="YTD"
      />,
    );

    expect(html).toContain('class="book" pathLength="1"');
    expect(html).toContain("ALPHA");
    expect(html).toContain("+7.00 PTS");
    expect(html).toContain('class="current"');
  });
});
