import { describe, expect, it } from "vitest";
import { EM, MINUS, money, matchIndexes, pct } from "./format";

describe("money", () => {
  it("prints an em dash for absence, never $0.00", () => {
    expect(money(null)).toBe(EM);
    expect(money(undefined)).toBe(EM);
  });
  it("uses the real minus sign, and a plus when asked", () => {
    expect(money(-42)).toBe(`${MINUS}$42.00`);
    expect(money(42, { sign: true })).toBe("+$42.00");
  });
  it("prints a true zero as a figure", () => {
    expect(money(0)).toBe("$0.00");
  });
  it("compacts thousands", () => {
    expect(money(6800, { compact: true })).toBe("$6.8k");
  });
  it("compacts millions, billions and trillions", () => {
    expect(money(1234567, { compact: true })).toBe("$1.2M");
    expect(money(-1482625919, { compact: true })).toBe(`${MINUS}$1.5B`);
    expect(money(123456789012, { compact: true })).toBe("$123B");
    expect(money(5e12, { compact: true })).toBe("$5T");
  });
});

describe("matchIndexes", () => {
  it("finds substrings and subsequences", () => {
    expect(matchIndexes("Open assistant", "ass")).toEqual([5, 6, 7]);
    expect(matchIndexes("Add widget", "awg")).not.toBeNull();
    expect(matchIndexes("Add widget", "zzz")).toBeNull();
  });
});

describe("count", () => {
  it("prints a plain number, never money", async () => {
    const { count } = await import("./format");
    expect(count(3)).toBe("3");
    expect(count(0)).toBe("0");
    expect(count(null)).toBe("0");
    expect(count(3)).not.toContain("$");
  });
});

describe("pct", () => {
  it("prints an em dash for NaN", () => {
    expect(pct(Number.NaN)).toBe(EM);
    expect(pct(0.5)).toBe("50%");
  });
});
