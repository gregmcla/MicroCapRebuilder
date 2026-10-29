import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { PortfolioMeta } from "../../../lib/types";
import { BulkOperationsContext, type BulkOperationsValue } from "../../fleet/management/bulk-context";
import { createBulkJob, patchBulkResult } from "../../fleet/management/state";
import UpdateAllButton from "../UpdateAllButton";
import { requestUpdateAll, updateAllState } from "../updateAll";

const portfolios = [
  { id: "max", name: "MAX" },
  { id: "max2", name: "MAX2" },
] as PortfolioMeta[];

function bulk(overrides: Partial<BulkOperationsValue> = {}): BulkOperationsValue {
  return {
    job: null,
    confirmation: null,
    portfolios,
    request: vi.fn(),
    cancelConfirmation: vi.fn(),
    confirm: vi.fn(),
    clearCompleted: vi.fn(),
    ...overrides,
  };
}

function render(value: BulkOperationsValue) {
  return renderToStaticMarkup(
    <BulkOperationsContext.Provider value={value}>
      <UpdateAllButton className="topupdate" />
    </BulkOperationsContext.Provider>,
  );
}

describe("top bar Update all", () => {
  // The button reads the route; the node test environment has no window.
  beforeEach(() => vi.stubGlobal("window", { location: { hash: "#/fleet" } }));
  afterEach(() => vi.unstubAllGlobals());

  it("asks Manage's bulk provider for the update and opens fleet Manage to confirm", () => {
    const request = vi.fn();
    const go = vi.fn();
    requestUpdateAll(request, go);
    expect(request).toHaveBeenCalledWith("update");
    expect(go).toHaveBeenCalledWith("#/fleet/manage");
  });

  it("is enabled when idle with desks in rotation", () => {
    const html = render(bulk());
    expect(html).toContain("Update all</button>");
    expect(html).not.toContain("disabled");
  });

  it("shows a busy, disabled state while the update runs", () => {
    let job = createBulkJob("update", portfolios);
    job = patchBulkResult(job, "max", { status: "succeeded" });
    const html = render(bulk({ job }));
    expect(html).toContain('Updating<span class="count">1/2</span>');
    expect(html).toContain("disabled");
    expect(html).toContain('aria-busy="true"');
    expect(updateAllState({ job, portfolios }).title).toBe("Updating every desk: 1/2");
  });

  it("stays disabled while another bulk job runs, and with no desks", () => {
    const scan = createBulkJob("scan", portfolios);
    expect(updateAllState({ job: scan, portfolios })).toMatchObject({
      busy: false,
      disabled: true,
      label: "Update all",
      title: "Wait for Scan All to finish",
    });
    expect(updateAllState({ job: null, portfolios: [] }).disabled).toBe(true);
  });

  it("is enabled again once the job completes", () => {
    const done = { ...createBulkJob("update", portfolios), status: "complete" as const };
    expect(updateAllState({ job: done, portfolios })).toMatchObject({ busy: false, disabled: false });
  });
});
