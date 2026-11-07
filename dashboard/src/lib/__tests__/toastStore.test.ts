import { describe, expect, it } from "vitest";
import { isFailedAction, toastsToShow, type Toast, type ToastKind } from "../toastStore";

const make = (id: number, kind: ToastKind): Toast => ({ id, kind, title: `t${id}`, duration: 0, createdAt: 0 });

describe("toastsToShow", () => {
  const all = [make(1, "success"), make(2, "error"), make(3, "info"), make(4, "warning"), make(5, "error"), make(6, "error")];

  it("shows the newest three of any kind when none are named", () => {
    expect(toastsToShow(all).map((t) => t.id)).toEqual([4, 5, 6]);
  });

  it("gives Classic failed actions and warnings, not successes or a failing poll", () => {
    const list = [make(1, "success"), make(2, "error"), make(3, "info"), make(4, "warning"), { ...make(5, "error"), dedupeKey: "query:[\"cr\",\"state\"]" }];
    expect(toastsToShow(list, isFailedAction).map((t) => t.id)).toEqual([2, 4]);
  });
});
