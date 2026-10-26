import { describe, expect, it } from "vitest";
import { age, mss, num, pct, sgn, usd } from "../format";

/** Golden values matched against the prototype PROTO helpers (shared/proto.js). */
describe("usd", () => {
  it("picks the compact unit on the rounded value", () => {
    expect(usd(999825, { compact: true })).toBe("$1.00M");
    expect(usd(999499, { compact: true })).toBe("$999K");
    expect(usd(-999.6, { compact: true })).toBe("−$1.0K");
  });
  it("formats whole dollars with U+2212 minus", () => {
    expect(usd(5411241.13)).toBe("$5,411,241");
    expect(usd(-4385.39, { sign: true })).toBe("−$4,385");
    expect(usd(4385.39, { sign: true })).toBe("+$4,385");
  });
  it("compact form matches the prototype tiers", () => {
    expect(usd(5411241, { compact: true })).toBe("$5.41M");
    expect(usd(91144.98, { compact: true })).toBe("$91.1K");
    expect(usd(191144, { compact: true })).toBe("$191K");
    expect(usd(1234, { compact: true })).toBe("$1.2K");
    expect(usd(121, { compact: true })).toBe("$121");
    expect(usd(12345678, { compact: true })).toBe("$12.3M");
  });
  it("cents mode", () => {
    expect(usd(560.43, { cents: true })).toBe("$560.43");
    expect(usd(-560.43, { cents: true })).toBe("−$560.43");
  });
});

describe("pct", () => {
  it("signs by default, U+2212 for negatives", () => {
    expect(pct(1.61)).toBe("+1.61%");
    expect(pct(-1.61)).toBe("−1.61%");
    expect(pct(1.234, { dp: 1 })).toBe("+1.2%");
    expect(pct(0.5, { sign: false })).toBe("0.50%");
  });
});

describe("num / sgn", () => {
  it("thousands separators", () => {
    expect(num(12000)).toBe("12,000");
  });
  it("sign classes with the prototype epsilon", () => {
    expect(sgn(0.001)).toBe("pos");
    expect(sgn(-0.001)).toBe("neg");
    expect(sgn(0.00005)).toBe("flat");
  });
});

describe("age / mss", () => {
  it("m:ss under an hour, h m above", () => {
    expect(age(48)).toBe("0:48");
    expect(age(3 * 3600 + 12 * 60)).toBe("3h 12m");
    expect(mss(124)).toBe("2:04");
  });
});
