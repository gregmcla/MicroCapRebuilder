import { afterEach, describe, expect, it, vi } from "vitest";
import { api, apiGet, apiPost } from "./api";
import { crApi } from "../control-room/lib/api";

afterEach(() => vi.unstubAllGlobals());

describe("private hosted operator request marker", () => {
  it("covers reads including the paid narrative endpoint and ordinary writes", async () => {
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, _options?: RequestInit) => new Response("{}", {
      status: 200, headers: { "Content-Type": "application/json" },
    }));
    vi.stubGlobal("fetch", fetchMock);
    await api.generateNarrative("2026-10-06");
    await apiGet("/portfolios");
    await apiPost("/synthetic/analyze", {});
    await api.renamePortfolio("synthetic", "Synthetic");
    await api.deletePortfolio("synthetic");
    expect(fetchMock).toHaveBeenCalledTimes(5);
    for (const [, options] of fetchMock.mock.calls) {
      expect(new Headers((options as RequestInit)?.headers).get("X-MCR-Operator-Request")).toBe("1");
    }
  });

  it("covers Control Room execution while preserving conflict status", async () => {
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, _options?: RequestInit) => new Response('{"detail":"synthetic conflict"}', {
      status: 409, headers: { "Content-Type": "application/json" },
    }));
    vi.stubGlobal("fetch", fetchMock);
    const result = await crApi.execute("synthetic", ["proposal-1"], []);
    expect(result.status).toBe(409);
    const [, options] = fetchMock.mock.calls[0];
    expect(new Headers((options as RequestInit)?.headers).get("X-MCR-Operator-Request")).toBe("1");
    expect(JSON.parse((options as RequestInit).body as string).selected_proposal_ids).toEqual(["proposal-1"]);
  });
});
