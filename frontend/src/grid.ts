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

/**
 * Place one item, push anything it now overlaps out of its way along `push`, then let
 * every tile fall upward into free space. A horizontal move shoves the tiles it meets
 * further along its own direction (and down at the canvas edge); a vertical move pushes
 * down, as the mockup's `settle()` does. `cols` bounds a sideways push.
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
        if (x + other.w <= cols) { other.x = x; continue; }
      } else if (push === "left") {
        const x = Math.min(...hit.map((p) => p.x - other.w));
        if (x >= 0) { other.x = x; continue; }
      }
      other.y = Math.max(...hit.map((p) => p.y + p.h));
    }
    placed.push(other);
  }
  const byId = new Map(compact(placed, id).map((p) => [p.id, p]));
  return items.map((i) => byId.get(i.id) ?? i);
}

/** Gravity: every tile rises until it meets the top edge or another tile. */
export function compact(items: Item[], anchorId?: string): Item[] {
  const done: Item[] = [];
  const order = [...items].sort((a, b) => a.y - b.y || (a.id === anchorId ? -1 : b.id === anchorId ? 1 : 0));
  for (const tile of order) {
    const moved = { ...tile };
    while (moved.y > 0 && !done.some((p) => overlaps(p, { ...moved, y: moved.y - 1 }))) moved.y--;
    done.push(moved);
  }
  return done;
}

export type Band = { compact: boolean; standard: boolean; wide: boolean; tall: boolean; full: boolean };
/** Bands compose: a 24×5 tile is wide + tall + full. Widths are dots (two per old column). */
export const bandsFor = (w: number, h: number): Band => ({
  compact: w <= 6,
  standard: w >= 7 && w <= 15,
  wide: w >= 16,
  tall: h >= 4,
  full: w >= 24,
});

/** Rows of a tile body that fit, given the tile height in cells and a row pitch in px. */
export const rowsThatFit = (h: number, pitch: number, headerPx: number, extraPx = 0) =>
  Math.max(1, Math.floor((hPx(h) - 32 - headerPx - extraPx) / pitch));

export const canvasHeight = (items: Rect[]) =>
  yPx(items.reduce((m, i) => Math.max(m, i.y + i.h), 0)) + HEADROOM;
