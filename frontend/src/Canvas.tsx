import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import type { Placed, TileResult } from "./api";
import { api } from "./api";
import { CATALOGUE, CATEGORIES, defFor, type TileDef } from "./catalogue";
import { Banner, Button, Icon, IconButton, Popout, PopBody } from "./components/ui";
import { Spark, useSize } from "./components/charts";
import { money } from "./format";
import {
  GAP, MARGIN_X, MARGIN_Y, PITCH, canvasHeight, colsFor, compact, hPx, place, wPx, xPx, yPx, type Item, type Push,
} from "./grid";
import { active, anchor, boot, closePop, editing, lens, openPop, popouts, refresh, saveLayout, tileData, toast, type Pop } from "./state";
import { TileCard } from "./tiles/Tile";

type Dir = "move" | "se";
interface Drag { id: string; dir: Dir; orig: Item; now: Item }

/** The side a drag pushes from: along its dominant movement, down otherwise. */
const pushFor = (dx: number, dy: number): Push =>
  dx !== 0 && Math.abs(dx) >= Math.abs(dy) ? (dx > 0 ? "right" : "left") : "down";
const dragPush = (d: Drag): Push => {
  if (d.dir === "move") return pushFor(d.now.x - d.orig.x, d.now.y - d.orig.y);
  const dw = d.now.w - d.orig.w, dh = d.now.h - d.orig.h;
  return dw > 0 && dw >= dh ? "right" : "down";
};

const toItems = (ws: Placed[]): Item[] => ws.map((w) => ({ id: w.widget, x: w.x, y: w.y, w: w.w, h: w.h }));
const ARROWS: Record<string, [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };

export function Canvas() {
  const canvas = active.value;
  const [ref, width] = useSize<HTMLDivElement>();
  const [drag, setDrag] = useState<Drag | null>(null);
  const dragRef = useRef<Drag | null>(null);
  dragRef.current = drag;
  const [settling, setSettling] = useState(false);
  // The canvas is a square dot grid: cells are a fixed 40px, so a window resize only
  // changes how many dots are visible, never a tile's position or span.
  const canEdit = editing.value;
  const usable = Math.max(200, width - 2 * MARGIN_X);
  const custom = boot.value?.custom_tiles ?? [];

  const stored = useMemo(() => toItems(canvas?.widgets ?? []), [canvas?.widgets]);
  const shown: Item[] = stored;
  // A layout saved on a wider window can extend past this one; keep its cells addressable.
  const rightmost = shown.reduce((m, i) => Math.max(m, i.x + i.w), 0);
  const cols = Math.max(colsFor(usable), rightmost);
  // The mockup previews the settle: while a tile is dragged or resized, the tiles it will
  // displace animate to the slots they will occupy, instead of jumping on release.
  const preview = useMemo(() => (drag ? place(stored, drag.id, drag.now, dragPush(drag), cols) : null), [drag, stored, cols]);

  const commit = (items: Item[]) => {
    if (!canvas) return;
    const byId = new Map(items.map((i) => [i.id, i]));
    const widgets = canvas.widgets.map((w) => {
      const i = byId.get(w.widget);
      return i ? { ...w, x: i.x, y: i.y, w: i.w, h: i.h } : w;
    });
    saveLayout(widgets);
  };

  /**
   * A tile moves at any time and resizes from its bottom-right corner — edit mode is
   * for adding and removing, as in the mockup. A press has to travel 5px before it
   * becomes a drag, so a click still reaches the tile's own controls.
   */
  const begin = (e: PointerEvent, id: string, dir: Dir) => {
    if (e.button !== 0) return;
    const el = e.target as HTMLElement;
    if (el.closest("[data-nodrag='1'], button, select, input, textarea, a, [contenteditable='true']")) return;
    const orig = stored.find((i) => i.id === id);
    if (!orig) return;
    e.preventDefault();
    e.stopPropagation();
    const sc = document.querySelector(".canvas-scroll") as HTMLElement | null;
    const scroll0 = sc?.scrollTop ?? 0;
    const sx = e.clientX, sy = e.clientY;
    let live = dir !== "move";
    let lastX = sx, lastY = sy, raf = 0;

    const compute = (): Item => {
      const dc = Math.round((lastX - sx) / PITCH);
      const dr = Math.round((lastY - sy + ((sc?.scrollTop ?? 0) - scroll0)) / PITCH);
      if (dir === "move") {
        return { id, x: Math.max(0, Math.min(cols - orig.w, orig.x + dc)), y: Math.max(0, orig.y + dr), w: orig.w, h: orig.h };
      }
      // No per-tile thresholds: one dot is the only floor, the canvas edge the only cap.
      return {
        id, x: orig.x, y: orig.y,
        w: Math.max(1, Math.min(cols - orig.x, orig.w + dc)),
        h: Math.max(1, orig.h + dr),
      };
    };

    const push = () => setDrag({ id, dir, orig, now: compute() });

    // Auto-scroll while a tile is held near the top or bottom edge.
    const tick = () => {
      if (!live || !sc) { raf = 0; return; }
      const r = sc.getBoundingClientRect();
      let v = 0;
      if (lastY > r.bottom - 56) v = Math.min(18, (lastY - (r.bottom - 56)) / 3);
      else if (lastY < r.top + 40 && sc.scrollTop > 0) v = -Math.min(18, (r.top + 40 - lastY) / 3);
      if (v) { sc.scrollTop += v; push(); }
      raf = requestAnimationFrame(tick);
    };

    const move = (ev: PointerEvent) => {
      lastX = ev.clientX; lastY = ev.clientY;
      if (!live) {
        if (Math.abs(lastX - sx) + Math.abs(lastY - sy) < 5) return;
        live = true;
      }
      ev.preventDefault();
      push();
      if (!raf) raf = requestAnimationFrame(tick);
    };

    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("keydown", cancel, true);
      if (raf) cancelAnimationFrame(raf);
      if (!live) { setDrag(null); return; }
      // The pointerup that ends a drag must not also count as a click on the tile.
      const kill = (ev: Event) => { ev.stopPropagation(); ev.preventDefault(); };
      window.addEventListener("click", kill, true);
      setTimeout(() => window.removeEventListener("click", kill, true), 50);
      const d = dragRef.current;
      setDrag(null);
      if (!d) return;
      const final = place(toItems(active.value?.widgets ?? []), d.id, d.now, dragPush(d), cols);
      setSettling(true);
      setTimeout(() => setSettling(false), 140);
      commit(final);
    };

    const cancel = (ev: KeyboardEvent) => {
      if (ev.key !== "Escape") return;
      ev.stopPropagation();
      live = false;
      setDrag(null);
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      if (raf) cancelAnimationFrame(raf);
    };

    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("keydown", cancel, true);
    if (live) push();
  };

  const onKey = (id: string) => (e: KeyboardEvent) => {
    if (e.target !== e.currentTarget || !ARROWS[e.key]) return;
    e.preventDefault();
    const it = stored.find((i) => i.id === id)!;
    const d = ARROWS[e.key];
    if (e.shiftKey) {
      const w = Math.max(1, Math.min(cols - it.x, it.w + d[0]));
      const h = Math.max(1, it.h + d[1]);
      if (w === it.w && h === it.h) return;
      commit(place(stored, id, { x: it.x, y: it.y, w, h }, d[0] > 0 ? "right" : "down", cols));
      return;
    }
    const next = { x: Math.max(0, Math.min(cols - it.w, it.x + d[0])), y: Math.max(0, it.y + d[1]), w: it.w, h: it.h };
    commit(place(stored, id, next, pushFor(d[0], d[1]), cols));
  };

  const remove = (id: string) => {
    if (!canvas) return;
    const go = () => {
      const rest = toItems(canvas.widgets).filter((i) => i.id !== id);
      const byId = new Map(compact(rest).map((i) => [i.id, i]));
      saveLayout(canvas.widgets.filter((w) => w.widget !== id).map((w) => ({ ...w, ...byId.get(w.widget)! })));
    };
    // The mockup fades a removed tile before the layout closes the gap.
    const el = document.querySelector(`[data-tile="${id}"]`) as HTMLElement | null;
    if (el?.animate && !document.body.classList.contains("no-anim")) {
      const a = el.animate([{ opacity: 1, transform: "none" }, { opacity: 0, transform: "scale(0.96)" }], { duration: 110, easing: "cubic-bezier(0.2,0,1,0.9)", fill: "forwards" });
      a.onfinish = go;
    } else go();
  };

  if (!canvas) return null;
  const height = Math.max(canvasHeight(shown), 480);
  // One square dot per cell: the same 40px pitch both ways, so a tile step is exactly one
  // dot and every tile edge keeps the same 8px offset from the lattice. A wider window
  // adds dots rather than widening cells.
  const dotColor = canEdit || drag ? "#6f6f6f" : "#3d3d3d";
  const canvasW = Math.max(width, 2 * MARGIN_X + cols * PITCH - GAP);
  const canvasStyle = {
    width: canvasW,
    height,
    backgroundImage: `radial-gradient(circle, ${dotColor} 1px, transparent 1.4px)`,
    backgroundSize: `${PITCH}px ${PITCH}px`,
    backgroundPosition: `${MARGIN_X - 8 - PITCH / 2}px ${MARGIN_Y - 8 - PITCH / 2}px`,
    backgroundRepeat: "repeat",
    transition: "background-image 240ms",
  };

  return (
    <>
      <div class="canvas-scroll" ref={ref} data-canvas>
        <div class="canvas" style={canvasStyle} onDragOver={(e) => e.preventDefault()}>
          {width > 0 && canvas.widgets.length === 0 && (
            <div style={{ position: "absolute", inset: 0, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", textAlign: "center", padding: 24, pointerEvents: "none" }}>
              <div style={{ fontWeight: 600, marginBottom: 4 }}>This canvas has no tiles</div>
              <div class="sec" style={{ maxWidth: 420 }}>Press Ctrl+E to edit the layout, then pick tiles from the tray to place them. Drag to move, drag the bottom-right corner to resize.</div>
            </div>
          )}
          {width > 0 && canvas.widgets.map((p) => {
            const it = shown.find((i) => i.id === p.widget);
            if (!it) return null;
            const def = defFor(p.widget, custom);
            const activeDrag = drag?.id === p.widget ? drag : null;
            const moving = activeDrag?.dir === "move";
            // Both moving and resizing tiles sit on the grid while dragged, so the tile
            // never leaps across cells on release; the rest follow the settle preview.
            const pv = activeDrag ? null : preview?.find((i) => i.id === p.widget);
            const at = activeDrag ? activeDrag.now : pv ?? it;
            const pos = { left: xPx(at.x), top: yPx(at.y) };
            const w = at.w;
            const h = at.h;
            const cell = { ...p, x: at.x, y: at.y, w: at.w, h: at.h };
            const handle = (dir: Dir) => <div class={`handle ${dir}`} key={dir} onPointerDown={(e) => begin(e, p.widget, dir)} aria-hidden="true" />;
            return (
              <TileCard key={p.widget} placed={cell} def={def} result={tileData.value[p.widget]} editing={canEdit} dragging={!!moving}
                resizing={!!activeDrag && !moving} nofly={!!moving}
                style={{ ...pos, width: wPx(w), height: hPx(h) }}
                onGripDown={(e) => begin(e, p.widget, "move")} onKeyDown={onKey(p.widget)} onRemove={() => remove(p.widget)}
                handles={handle("se")} />
            );
          })}
          {drag && width > 0 && (() => {
            const land = preview?.find((i) => i.id === drag.id) ?? drag.now;
            return (
              <div class={`drop-ghost ${drag.dir === "move" ? "instant" : ""}`} style={{ left: xPx(land.x), top: yPx(land.y), width: wPx(land.w), height: hPx(land.h) }}>
                <span class="ghost-label">{land.w} × {land.h}{drag.dir === "move" ? ` · col ${land.x + 1}, row ${land.y + 1}` : ""}</span>
              </div>
            );
          })()}
        </div>
      </div>
      {canEdit && <Tray />}
    </>
  );
}

// ---- the catalogue, in the tray and the menu ----------------------------------------------------------------

function useCatalogue() {
  const placed = new Set((active.value?.widgets ?? []).map((w) => w.widget));
  const custom = boot.value?.custom_tiles ?? [];
  const all: (TileDef & { placed: boolean })[] = [
    ...CATALOGUE.map((d) => ({ ...d, placed: placed.has(d.hook) })),
    ...custom.map((c) => ({ ...defFor(`custom:${c.id}`, custom), placed: placed.has(`custom:${c.id}`) })),
  ];
  return { all, placed };
}

export function addTile(def: TileDef) {
  const c = active.value;
  if (!c) return;
  if (c.widgets.some((w) => w.widget === def.hook)) return;
  // The mockup places a new widget at the bottom of the canvas, not in the first gap.
  const y = c.widgets.reduce((m, w) => Math.max(m, w.y + w.h), 0);
  saveLayout([...c.widgets, { widget: def.hook, x: 0, y, w: def.size[0], h: def.size[1], config: {} }]);
  toast(`${def.name} added at the bottom`);
  // The new tile scales in and is brought into view, as in the mockup.
  setTimeout(() => {
    const el = document.querySelector(`[data-tile="${def.hook}"]`) as HTMLElement | null;
    if (!el) return;
    if (el.animate && !document.body.classList.contains("no-anim")) {
      el.animate([{ opacity: 0, transform: "scale(0.96)" }, { opacity: 1, transform: "none" }], { duration: 240, easing: "cubic-bezier(0,0,0.38,0.9)" });
    }
    const r = el.getBoundingClientRect();
    if (r.bottom > window.innerHeight - 8 || r.top < 70) el.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, 120);
}

function Tray() {
  const { all } = useCatalogue();
  const [collapsed, setCollapsed] = useState(false);
  return (
    <div class={`tray ${collapsed ? "collapsed" : ""}`} role="region" aria-label="Tile tray">
      <div class="tray-top">
        <b>Tiles</b>
        <span class="grow">Click a tile to place it at the bottom. Drag any tile to move it, drag its bottom-right corner to resize. Arrows move the focused tile, Shift + arrows resize it.</span>
        <IconButton icon={collapsed ? "up" : "down"} label={collapsed ? "Expand tray" : "Collapse tray"} onClick={() => setCollapsed(!collapsed)} />
      </div>
      {!collapsed && (
        <div class="tray-groups">
          {CATEGORIES.map((cat) => {
            const items = all.filter((d) => d.category === cat);
            if (!items.length) return null;
            return (
              <div class="tray-group" key={cat}>
                <span class="label">{cat}</span>
                <div class="tray-items" style={{ flexWrap: "wrap" }}>
                  {items.map((d) => <button class="tray-tile" key={d.hook} disabled={d.placed} title={d.placed ? "On this canvas" : `Add ${d.name}`} onClick={() => addTile(d)}>{d.name}</button>)}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

/** A miniature of the widget's real data: sparkline, rows or figure. */
function TilePreview({ result }: { result?: TileResult }) {
  if (!result) return <span class="addw-empty">Loading…</span>;
  if (result.error) return <span class="addw-empty">Preview unavailable</span>;
  const d = result.data;
  if (!d) return <span class="addw-empty">No data</span>;
  if (d.has_series && d.series) return <div class="addw-spark"><Spark points={d.series.map((p) => p[1])} height={44} /></div>;
  if (d.rows?.length) return (
    <div class="addw-rows">
      {d.rows.slice(0, 2).map((r, i) => (
        <div key={i}><span class="ell">{r.label}</span><span class="mono">{money(r.value)}</span></div>
      ))}
    </div>
  );
  if (d.value !== null) return <div class="addw-fig">{money(d.value, { compact: true, decimals: 0 })}</div>;
  return <span class="addw-empty">{d.note ?? "No data"}</span>;
}

/** `+ Add widget`: a modal of category tabs and tile cards with live previews. */
export function AddWidget({ pop }: { pop: Pop }) {
  const { all } = useCatalogue();
  const [q, setQ] = useState("");
  const [cat, setCat] = useState("all");
  const [previews, setPreviews] = useState<Record<string, TileResult>>({});
  const custom = boot.value?.custom_tiles ?? [];
  useEffect(() => {
    const hooks = [...CATALOGUE.map((d) => d.hook), ...custom.map((c) => `custom:${c.id}`)];
    api.post<{ tiles: Record<string, TileResult> }>("/api/tiles", {
      lens: lens.value, anchor: anchor.value,
      tiles: hooks.map((h) => ({ key: h, hook: h, config: {} })),
    }).then((r) => setPreviews(r.tiles)).catch(() => {});
  }, []);
  const ql = q.trim().toLowerCase();
  type PlacedDef = TileDef & { placed: boolean };
  const match = (d: PlacedDef) => !ql || d.name.toLowerCase().includes(ql) || d.hook.includes(ql) || d.category.toLowerCase().includes(ql);
  const pool = all.filter(match);
  const cards = pool.filter((d) => cat === "all" || d.category === cat);
  const firstFree = cards.find((d) => !d.placed);
  const add = (d: PlacedDef) => { if (d.placed) return; closePop(pop.id); addTile(d); };
  const tabs: [string, string][] = [["all", "All widgets"], ...CATEGORIES.map((c) => [c, c] as [string, string])];
  return (
    <Popout title="Add widget" id={pop.id} side="center" width={960} height={620}>
      <div class="addw">
        <nav class="addw-tabs" aria-label="Widget categories">
          {tabs.map(([id, name]) => {
            const n = pool.filter((d) => id === "all" || d.category === id).length;
            const on = cat === id;
            return (
              <button key={id} class={`addw-tab ${on ? "on" : ""}`} disabled={!n} onClick={() => setCat(id)} aria-pressed={on}>
                <span class="ell">{name}</span><span class="addw-count">{n}</span><i />
              </button>
            );
          })}
        </nav>
        <div class="addw-main">
          <div class="addw-search">
            <Icon name="search" size={16} />
            <input autoFocus placeholder="Search tiles" aria-label="Search tiles" value={q} onInput={(e) => setQ((e.target as HTMLInputElement).value)}
              onKeyDown={(e) => { if (e.key === "Enter" && firstFree) add(firstFree); }} />
          </div>
          <div class="addw-grid scroll-y" key={`${cat}:${q}`}>
            {cards.length === 0 && <div class="empty">{ql ? `No widgets match "${q}".` : "Every widget in this category is on the canvas."}</div>}
            {cards.map((d, i) => (
              <button class={`addw-card ${d.placed ? "placed" : ""}`} key={d.hook} disabled={d.placed} onClick={() => add(d)}
                style={{ animationDelay: `${Math.min(i, 12) * 18}ms` }} aria-label={`${d.name}${d.placed ? ", on canvas" : ", add"}`}>
                <div class="addw-prev"><TilePreview result={previews[d.hook]} /></div>
                <div class="addw-name"><span class="ell">{d.name}</span><span class={`addw-badge ${d.placed ? "on" : ""}`}>{d.placed ? "On canvas" : "Add"}</span></div>
                <div class="addw-sub"><span>{d.hook}</span><span>{d.size[0]}×{d.size[1]}</span></div>
              </button>
            ))}
          </div>
        </div>
      </div>
    </Popout>
  );
}
