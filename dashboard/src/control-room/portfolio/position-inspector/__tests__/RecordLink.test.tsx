import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { RecordSection } from "../PositionInspector";

const q = (data: unknown) => ({ data, isLoading: false, isError: false, error: null, refetch: () => {} }) as never;

describe("Open full lineage", () => {
  it("opens the lineage of the ticker being viewed, not the desk's first holding", () => {
    const markup = renderToStaticMarkup(
      <RecordSection transactions={[]} decisionsQuery={q({ traces: [] })} lineageQuery={q(undefined)} pid="asymmetric" ticker="LIN" />,
    );
    const href = markup.match(/<a href="([^"]*)">Open full lineage/)?.[1] ?? "";
    expect(href).toContain("/intelligence/learning");
    expect(href).toContain("ticker=LIN");
    expect(href).not.toContain("ABBV");
  });
});
