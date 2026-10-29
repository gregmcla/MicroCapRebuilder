import { describe, expect, it, vi } from "vitest";
import { PHONE_QUERY, phoneSnapshot, subscribePhone } from "../useIsPhone";

function fakeMatchMedia(initial: boolean) {
  let matches = initial;
  const listeners = new Set<() => void>();
  const mql = {
    get matches() {
      return matches;
    },
    addEventListener: vi.fn((_: string, cb: () => void) => listeners.add(cb)),
    removeEventListener: vi.fn((_: string, cb: () => void) => listeners.delete(cb)),
  };
  const matchMedia = vi.fn(() => mql as unknown as MediaQueryList);
  const flip = (next: boolean) => {
    matches = next;
    listeners.forEach((cb) => cb());
  };
  return { matchMedia, mql, flip, listeners };
}

describe("useIsPhone", () => {
  it("reads the phone breakpoint", () => {
    expect(PHONE_QUERY).toBe("(max-width: 760px)");
  });

  it("follows matchMedia changes and removes its listener", () => {
    const fake = fakeMatchMedia(false);
    expect(phoneSnapshot(fake.matchMedia)).toBe(false);
    const onChange = vi.fn();
    const unsubscribe = subscribePhone(fake.matchMedia, onChange);
    fake.flip(true);
    expect(onChange).toHaveBeenCalledTimes(1);
    expect(phoneSnapshot(fake.matchMedia)).toBe(true);
    unsubscribe();
    expect(fake.listeners.size).toBe(0);
  });

  it("is false where matchMedia does not exist", () => {
    expect(phoneSnapshot(undefined)).toBe(false);
  });
});
