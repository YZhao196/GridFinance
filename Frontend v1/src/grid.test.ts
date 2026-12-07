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
  it("keeps the dropped tile where it was released and pushes the tile it meets below it", () => {
    const items = [
      { id: "a", x: 0, y: 0, w: 8, h: 3 },
      { id: "b", x: 0, y: 3, w: 8, h: 3 },
    ];
    const out = place(items, "a", { x: 0, y: 2, w: 8, h: 3 });
    for (const i of out) for (const j of out) if (i.id !== j.id) expect(overlaps(i, j)).toBe(false);
    expect(out.find((i) => i.id === "a")!.y).toBe(2);
    expect(out.find((i) => i.id === "b")!.y).toBe(5);
  });
  it("lets a tile be dropped lower with empty space above it", () => {
    const out = place([{ id: "a", x: 0, y: 0, w: 8, h: 3 }], "a", { x: 0, y: 5, w: 8, h: 3 });
    expect(out[0].y).toBe(5);
  });
  it("collapses a gap left by a removed tile", () => {
    const out = compact([
      { id: "a", x: 0, y: 0, w: 8, h: 3 },
      { id: "b", x: 0, y: 10, w: 8, h: 3 },
    ]);
    expect(out.find((i) => i.id === "b")!.y).toBe(3);
  });
  it("trims the tile it meets from the left when the mover comes from the left", () => {
    const out = place([
      { id: "a", x: 0, y: 0, w: 4, h: 4 },
      { id: "b", x: 4, y: 0, w: 4, h: 4 },
    ], "a", { x: 1, y: 0, w: 4, h: 4 }, "right", 20);
    const b = out.find((i) => i.id === "b")!;
    expect(out.find((i) => i.id === "a")!.x).toBe(1);
    expect([b.x, b.w]).toEqual([5, 3]);
    expect(b.x + b.w).toBe(8); // its far edge stays put
  });
  it("trims the tile it meets from the right when the mover comes from the right", () => {
    const out = place([
      { id: "a", x: 2, y: 0, w: 4, h: 4 },
      { id: "b", x: 8, y: 0, w: 4, h: 4 },
    ], "b", { x: 5, y: 0, w: 4, h: 4 }, "left", 20);
    const a = out.find((i) => i.id === "a")!;
    expect(out.find((i) => i.id === "b")!.x).toBe(5);
    expect([a.x, a.w]).toEqual([2, 3]);
  });
  it("only trims the tile it meets, not the ones behind it", () => {
    const out = place([
      { id: "a", x: 0, y: 0, w: 4, h: 4 },
      { id: "b", x: 4, y: 0, w: 4, h: 4 },
      { id: "c", x: 8, y: 0, w: 4, h: 4 },
    ], "a", { x: 1, y: 0, w: 4, h: 4 }, "right", 20);
    expect(out.find((i) => i.id === "b")!.w).toBe(3);
    expect(out.find((i) => i.id === "c")!.x).toBe(8);
  });
  it("falls back to pushing down when a one-dot tile cannot be trimmed or shoved", () => {
    const out = place([
      { id: "a", x: 0, y: 0, w: 4, h: 4 },
      { id: "b", x: 7, y: 0, w: 1, h: 4 },
    ], "a", { x: 4, y: 0, w: 4, h: 4 }, "right", 8);
    expect(out.find((i) => i.id === "b")!.y).toBe(4);
  });
});
