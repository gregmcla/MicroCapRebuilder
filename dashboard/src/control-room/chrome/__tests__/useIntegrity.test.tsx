import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import StatusButton from "../StatusButton";
import { useIntegrity } from "../useIntegrity";

type Q = { data?: unknown; isLoading: boolean; isError: boolean };
let vector: Q;
let obligations: Q;

vi.mock("../../lib/hooks", () => ({ useStatusVector: () => vector, useObligations: () => obligations }));

function Probe() {
  return <pre>{JSON.stringify(useIntegrity())}</pre>;
}
const lights = () => JSON.parse(renderToStaticMarkup(<Probe />).replace(/<[^>]+>/g, "").replace(/&quot;/g, '"')) as ReturnType<typeof useIntegrity>;

const degradedDesk = { name: "Max", status: "active", led: "warn", exceptions: [{ code: "SCAN_DEGRADED", text: "scan degraded" }] };

describe("integrity lights", () => {
  beforeEach(() => {
    vector = { isLoading: true, isError: false };
    obligations = { isLoading: true, isError: false };
  });

  it("is never an all-clear while the sources are loading", () => {
    const l = lights();
    expect(l.every((x) => x.pending && x.led === "off")).toBe(true);
    expect(JSON.stringify(l)).not.toMatch(/scanned clean|pricing live|No desk reports|No divergence|✓/);
    const button = renderToStaticMarkup(<StatusButton />);
    expect(button).not.toContain("Status ✓");
    expect(button).toContain("Status …");
  });

  it("flags a source that failed instead of reading it as clean", () => {
    vector = { isLoading: false, isError: true };
    obligations = { isLoading: false, isError: true };
    const l = lights();
    expect(l.every((x) => x.led === "warn" && !x.pending)).toBe(true);
  });

  it("reports the real result once the sources have answered", () => {
    vector = { isLoading: false, isError: false, data: { desks: [degradedDesk, { name: "Two", status: "active", led: "ok", exceptions: [] }] } };
    obligations = { isLoading: false, isError: false, data: { items: [] } };
    const l = lights();
    expect(l.find((x) => x.key === "scan")).toMatchObject({ led: "warn", label: "SCAN 1✓ 1⚠" });
    expect(l.find((x) => x.key === "quotes")).toMatchObject({ led: "ok" });
    expect(l.some((x) => x.pending)).toBe(false);
  });
});
