import { useState } from "preact/hooks";
import type { JSX } from "preact";
import type { Placed, TileResult } from "../api";
import { Icon, IconButton, Menu, type MenuItem } from "../components/ui";
import type { TileDef } from "../catalogue";
import { hPx, wPx } from "../grid";
import { boot, openPop, setTileConfig } from "../state";
import { ACCOUNT_SCOPED_FALLBACK } from "./scope";
import { TileBody } from "./bodies";

const PERIODS: { id: string; label: string; lens: "month" | "quarter" | "year"; back: number }[] = [
  { id: "month0", label: "This month", lens: "month", back: 0 },
  { id: "month1", label: "Last month", lens: "month", back: 1 },
  { id: "quarter0", label: "This quarter", lens: "quarter", back: 0 },
  { id: "quarter1", label: "Last quarter", lens: "quarter", back: 1 },
  { id: "year0", label: "This year", lens: "year", back: 0 },
  { id: "year1", label: "Last year", lens: "year", back: 1 },
];

function anchorFor(p: (typeof PERIODS)[number], today: string): string {
  const [y, m] = today.split("-").map(Number);
  const d = new Date(y, m - 1, 15);
  if (p.lens === "month") d.setMonth(d.getMonth() - p.back);
  if (p.lens === "quarter") d.setMonth(d.getMonth() - 3 * p.back);
  if (p.lens === "year") d.setFullYear(d.getFullYear() - p.back);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

const currentPeriod = (config: Record<string, any>, today: string) => {
  if (config.start && config.end) return "custom";
  if (!config.period) return "";
  const hit = PERIODS.find((p) => p.lens === config.period && String(config.anchor ?? "").slice(0, 7) === anchorFor(p, today).slice(0, 7))
    ?? PERIODS.find((p) => p.lens === config.period && !config.anchor && p.back === 0);
  return hit?.id ?? "";
};

/** A header choice. It is a select when the header has room, else a group in one options menu. */
interface Control {
  id: "account" | "period" | "view";
  value: string;
  options: [string, string][];
  set: (v: string) => void;
  width: number; // the room its select needs, px
}

/** The body's size in px, from the grid rect: border 1 + padding 16 each side, 28px header. */
export const boxFor = (w: number, h: number) => ({ w: wPx(w) - 34, h: hPx(h) - 62 });

export interface TileCardProps {
  placed: Placed;
  def: TileDef;
  result: TileResult | undefined;
  editing: boolean;
  dragging?: boolean;
  resizing?: boolean;
  style: JSX.CSSProperties;
  onGripDown?: (e: PointerEvent) => void;
  onKeyDown?: (e: KeyboardEvent) => void;
  onRemove?: () => void;
  handles?: JSX.Element | null;
  nofly?: boolean;
}

/** What the resize badge says once a tile reaches a limit. */
function limitNote(def: TileDef, w: number, h: number): string {
  if (w <= def.min[0] && h <= def.min[1]) return "smallest";
  if (w >= def.max[0] && h >= def.max[1]) return "largest";
  const edge = (v: number, lo: number, hi: number, axis: string) => (v <= lo ? `min ${axis}` : v >= hi ? `max ${axis}` : "");
  return [edge(w, def.min[0], def.max[0], "width"), edge(h, def.min[1], def.max[1], "height")].filter(Boolean).join(", ");
}

export function TileCard({ placed, def, result, editing, dragging, resizing, style, onGripDown, onKeyDown, onRemove, handles, nofly }: TileCardProps) {
  const b = boot.value!;
  const w = placed.w, h = placed.h;
  const hook = placed.widget;
  const box = boxFor(w, h);
  const [menu, setMenu] = useState<{ x: number; y: number } | null>(null);
  const scoped = (b.account_scoped?.length ? b.account_scoped : ACCOUNT_SCOPED_FALLBACK).includes(hook) && b.accounts.length > 0;
  const views = b.views[hook];

  const controls: Control[] = [];
  if (scoped) controls.push({
    id: "account", width: 64, value: placed.config.account || "total",
    options: [["total", "Total"], ...b.accounts.map((a) => [a.id, `${a.name}${a.masked ? ` ${a.masked}` : ""}`] as [string, string])],
    set: (v) => setTileConfig(hook, { account: v === "total" ? "" : v }),
  });
  if (def.period) controls.push({
    id: "period", width: 100, value: currentPeriod(placed.config, b.today),
    options: [["", "Canvas period"], ...PERIODS.map((p) => [p.id, p.label] as [string, string]), ["custom", "Custom…"]],
    set: (v) => {
      if (v === "custom") return openPop("range", { hook, config: placed.config });
      if (v === "") return void setTileConfig(hook, { period: null, anchor: null, start: null, end: null });
      const p = PERIODS.find((x) => x.id === v)!;
      setTileConfig(hook, { period: p.lens, anchor: anchorFor(p, b.today), start: null, end: null });
    },
  });
  if (views) controls.push({
    id: "view", width: 76, value: placed.config.view ?? views[0].id,
    options: views.map((v) => [v.id, v.label] as [string, string]),
    set: (v) => setTileConfig(hook, { view: v }),
  });
  // Name, grip and (in edit mode) the remove button come first; selects take what is left.
  const taken = def.name.length * 8.4 + 30 + (editing ? 29 : 0);
  const inline = taken + controls.reduce((s, c) => s + c.width + 7, 0) <= box.w;
  const menuItems: MenuItem[] = controls.flatMap((c, i) => [
    ...(i ? [{ label: "", divider: true }] : []),
    ...c.options.map(([id, label]) => ({ label: `${label}${c.value === id ? "  ✓" : ""}`, onClick: () => c.set(id) })),
  ]);

  const note = resizing ? limitNote(def, w, h) : "";
  const cls = `tile ${editing ? "editing" : ""} ${dragging ? "dragging" : ""} ${resizing ? "resizing" : ""} ${nofly ? "nofly" : ""}`;
  return (
    <div class={cls} style={style} tabIndex={0} data-tile={hook} role="group" aria-label={def.name} onKeyDown={onKeyDown}>
      <div class="tile-head" data-nodrag="0">
        <span class="name" title={def.name}>{def.name}</span>
        {inline ? controls.map((c) => (
          <select key={c.id} class={c.id} aria-label={`${def.name}: ${c.id}`} data-nodrag="1" value={c.value} onChange={(e) => c.set((e.target as HTMLSelectElement).value)}>
            {c.options.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
        )) : controls.length > 0 && (
          <IconButton icon="more" label={`${def.name}: options`} menuTrigger onClick={(e) => {
            const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
            setMenu(menu ? null : { x: r.right - 200, y: r.bottom + 4 });
          }} />
        )}
        <span class="grip" title="Drag to move" onPointerDown={onGripDown}><Icon name="draggable" size={16} /></span>
        {editing && <IconButton icon="close" label={`Remove ${def.name}`} onClick={onRemove} />}
      </div>
      {menu && <Menu at={menu} onClose={() => setMenu(null)} items={menuItems} />}
      <div class="tile-body">
        {result?.error ? <div class="tile-err" role="alert">{result.error}</div>
          : !result ? <div class="tile-nodata"><span class="spin" /></div>
          : <TileBody data={result.data ?? null} hook={hook} box={box} config={placed.config} />}
      </div>
      {resizing && <div class="tile-size" role="status">{w} × {h}{note ? ` · ${note}` : ""}</div>}
      {handles}
    </div>
  );
}
