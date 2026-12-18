import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, expect, it, vi } from "vitest";

const hook = vi.hoisted(() => ({ analyzing: false, phone: false }));

vi.mock("../../phone/useIsPhone", () => ({ useIsPhone: () => hook.phone }));

vi.mock("../../commands/usePortfolioCommandActions", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../commands/usePortfolioCommandActions")>();
  return {
    ...actual,
    usePortfolioCommandActions: () => ({
      analyzing: hook.analyzing,
      scanning: false,
      scanMutation: { isPending: false, mutate: vi.fn() },
      updateMutation: { isPending: false, mutate: vi.fn() },
      launchAnalysis: vi.fn(),
    }),
  };
});

import DeskActions from "../DeskActions";
import { watchAnalysis } from "../../commands/usePortfolioCommandActions";

beforeEach(() => {
  hook.analyzing = false;
  hook.phone = false;
});

it("puts Talk first right after Analyze, and not on a phone", () => {
  const html = renderToStaticMarkup(<DeskActions pid="max" name="MAX" />);
  expect(html).toMatch(/>Analyze<\/button><button type="button" class="talk">Talk first</);
  hook.phone = true;
  expect(renderToStaticMarkup(<DeskActions pid="max" name="MAX" />)).not.toContain("Talk first");
});

it("offers Analyze when no run is going", () => {
  const html = renderToStaticMarkup(<DeskActions pid="max" name="MAX" />);
  expect(html).toContain(">Analyze<");
  expect(html).not.toContain("Watch");
});

it("turns Analyze into an enabled Watch button while a run is going", () => {
  hook.analyzing = true;
  const html = renderToStaticMarkup(<DeskActions pid="max" name="MAX" />);
  expect(html).toContain(">Watch<");
  expect(html).not.toContain("Analyzing");
  expect(html).not.toMatch(/class="analyze"[^>]*disabled/);
});

it("watchAnalysis routes to the desk's running Analyze", () => {
  const hashes: string[] = [];
  vi.stubGlobal("window", {
    location: {
      set hash(v: string) {
        hashes.push(v);
      },
    },
  });
  watchAnalysis("max");
  vi.unstubAllGlobals();
  expect(hashes).toEqual(["/observatory/max?phase=running"]);
});
