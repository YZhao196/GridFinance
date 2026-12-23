// Grid geometry and layout rules (FRONTEND.md §3). Pure: no DOM, so it is unit-tested.
//
// The canvas is a square dot grid: one cell is one dot, and a cell's content width equals
// its row height (24px) with a 16px gap, so the pitch along both axes is 40px. A tile step
// is therefore exactly one dot in every direction, and the column count follows the window
// rather than the window stretching a fixed twelve.
export const ROW = 24;
export const GAP = 16;
export const PITCH = ROW + GAP;
export const MARGIN_X = 32;
export const MARGIN_Y = 24;
export const HEADROOM = 480;

export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}
export interface Item extends Rect {
  id: string;
  /** Narrowest the tile may be trimmed to by a neighbour. */
  minW?: number;
}
export interface Limits {
  min: [number, number];
  max: [number, number];
}

/** How many whole dots fit across the usable width. */
export const colsFor = (usable: number) => Math.max(1, Math.floor((usable + GAP) / PITCH));
export const xPx = (col: number) => MARGIN_X + col * PITCH;
export const wPx = (w: number) => w * PITCH - GAP;
export const yPx = (row: number) => MARGIN_Y + row * PITCH;
export const hPx = (h: number) => h * PITCH - GAP;

export const overlaps = (a: Rect, b: Rect) =>
  a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

/** The side the mover arrives from, which decides where the tiles it meets are pushed. */
export type Push = "left" | "right" | "down";

/** Trim a tile from the side the incoming tile is entering. False when it is at its narrowest. */
function shrinkFrom(other: Item, edge: number, side: "left" | "right"): boolean {
  if (side === "right") {
    const right = other.x + other.w;
    const x = Math.max(other.x, edge);
    if (x === other.x || right - x < (other.minW ?? 1)) return false;
    other.x = x;
    other.w = right - x;
    return true;
  }
  const w = Math.min(other.w, edge - other.x);
  if (w === other.w || w < (other.minW ?? 1)) return false;
  other.w = w;
  return true;
}

/**
 * Place one item, make room for anything it now overlaps along `push`, then let the other
 * tiles settle upward. The moved tile keeps the row it was dropped on, so it can be left
 * lower than the tiles around it. A horizontal move trims the tiles it meets from the side
 * it enters (falling back to a shove when they are already one dot wide); a vertical move
 * pushes down. `cols` bounds a sideways shove.
 */
export function place(items: Item[], id: string, rect: Rect, push: Push = "down", cols = Infinity): Item[] {
  const mover: Item = { ...items.find((i) => i.id === id)!, ...rect };
  const rest = items.filter((i) => i.id !== id).map((i) => ({ ...i })).sort((a, b) => a.y - b.y || a.x - b.x);
  const placed: Item[] = [mover];
  for (const other of rest) {
    let guard = 0;
    let hit: Item[];
    while ((hit = placed.filter((p) => overlaps(p, other))).length && guard++ < 200) {
      if (push === "right") {
        const x = Math.max(...hit.map((p) => p.x + p.w));
        if (shrinkFrom(other, x, "right")) continue;
        if (x + other.w <= cols) { other.x = x; continue; }
      } else if (push === "left") {
        const edge = Math.min(...hit.map((p) => p.x));
        if (shrinkFrom(other, edge, "left")) continue;
        if (edge - other.w >= 0) { other.x = edge - other.w; continue; }
      }
      other.y = Math.max(...hit.map((p) => p.y + p.h));
    }
    placed.push(other);
  }
  const byId = new Map(compact(placed, id, id).map((p) => [p.id, p]));
  return items.map((i) => byId.get(i.id) ?? i);
}

export const clamp2 = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));

/**
 * Bring a saved layout inside each tile's size limits. Whatever a resized tile then covers
 * moves down; a layout already inside its limits comes back unchanged.
 */
export function fit(items: Item[], limits: (id: string) => Limits): Item[] {
  const done: Item[] = [];
  for (const item of [...items].sort((a, b) => a.y - b.y || a.x - b.x)) {
    const { min, max } = limits(item.id);
    const next = { ...item, w: clamp2(item.w, min[0], max[0]), h: clamp2(item.h, min[1], max[1]), minW: min[0] };
    let hit: Item[];
    while ((hit = done.filter((p) => overlaps(p, next))).length) next.y = Math.max(...hit.map((p) => p.y + p.h));
    done.push(next);
  }
  const byId = new Map(done.map((i) => [i.id, i]));
  return items.map((i) => byId.get(i.id)!);
}

/** Gravity: every tile but `fixedId` rises until it meets the top edge or another tile. */
export function compact(items: Item[], anchorId?: string, fixedId?: string): Item[] {
  const done: Item[] = [];
  const order = [...items].sort((a, b) => a.y - b.y || (a.id === anchorId ? -1 : b.id === anchorId ? 1 : 0));
  for (const tile of order) {
    const moved = { ...tile };
    if (moved.id !== fixedId) {
      while (moved.y > 0 && !done.some((p) => overlaps(p, { ...moved, y: moved.y - 1 }))) moved.y--;
    }
    done.push(moved);
  }
  return done;
}

export const canvasHeight = (items: Rect[]) =>
  yPx(items.reduce((m, i) => Math.max(m, i.y + i.h), 0)) + HEADROOM;
