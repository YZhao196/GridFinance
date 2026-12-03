import { describe, expect, it } from "vitest";
import { bandsFor, colsFor, compact, hPx, overlaps, place, wPx, xPx } from "./grid";

describe("geometry", () => {
  it("is a square grid: one cell is one dot in both directions", () => {
    expect(xPx(0)).toBe(32);
    expect(wPx(1)).toBe(24);
    expect(hPx(1)).toBe(24);
    expect(wPx(6) - wPx(5)).toBe(40);
    expect(hPx(6) - hPx(5)).toBe(40);
    expect(hPx(3)).toBe(3 * 24 + 2 * 16);
  });
  it("fits as many whole dots as the usable width allows", () => {
    expect(colsFor(1136)).toBe(28); // 28 * 40 - 16 = 1104
    expect(colsFor(40)).toBe(1);
    expect(colsFor(0)).toBe(1);
  });
});

describe("bands", () => {
  it("has inclusive lower edges and composes", () => {
    expect(bandsFor(6, 3).compact).toBe(true);
    expect(bandsFor(8, 3).standard).toBe(true);
    expect(bandsFor(16, 3).wide).toBe(true);
    const b = bandsFor(24, 5);
    expect([b.wide, b.tall, b.full]).toEqual([true, true, true]);
  });
});

describe("place", () => {
  it("pushes overlapped tiles down, then lets them fall into free space", () => {
    const items = [
      { id: "a", x: 0, y: 0, w: 8, h: 3 },
      { id: "b", x: 0, y: 3, w: 8, h: 3 },
    ];
    const out = place(items, "a", { x: 0, y: 2, w: 8, h: 3 });
    for (const i of out) for (const j of out) if (i.id !== j.id) expect(overlaps(i, j)).toBe(false);
    // Gravity returns both tiles to the top: a to row 0, b directly under it.
    expect(out.find((i) => i.id === "a")!.y).toBe(0);
    expect(out.find((i) => i.id === "b")!.y).toBe(3);
  });
  it("collapses a gap left by a removed tile", () => {
    const out = compact([
      { id: "a", x: 0, y: 0, w: 8, h: 3 },
      { id: "b", x: 0, y: 10, w: 8, h: 3 },
    ]);
    expect(out.find((i) => i.id === "b")!.y).toBe(3);
  });
});
