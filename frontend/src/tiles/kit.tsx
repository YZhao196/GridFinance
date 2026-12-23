// The one visual system every tile body is built from: headline, stats, rows, table,
// chart area, footer and empty state. A tile composes these; it never invents its own.
import type { ComponentChildren } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { dataSig, useReveal, useSize } from "../components/charts";
import { DataGrid, type Col } from "../components/ui";
import type { WidgetData } from "../api";
import { money, monthLabel, signClass } from "../format";
import { countTo } from "../motion";
import { boot } from "../state";

/** The tile body's measured size in px. Every layout decision is made from it. */
export interface Box { w: number; h: number }
export interface BodyProps {
  data: WidgetData;
  hook: string;
  box: Box;
  config: Record<string, any>;
}

// ---- money --------------------------------------------------------------------------

/** Full money, or the short form once it would outgrow a column. */
export const cash = (v: number | null | undefined, sign = false) =>
  money(v, { sign, compact: v != null && Math.abs(v) >= 1e5 });
/** Whole dollars, for narrow columns. */
export const whole = (v: number | null | undefined, sign = false) =>
  v != null && Math.abs(v) >= 1e5 ? money(v, { sign, compact: true }) : money(v, { sign, decimals: 0 });
/** Always short: stats and captions. */
export const short = (v: number | null | undefined, sign = false) => money(v, { sign, compact: true, decimals: 0 });

const fitted = (v: number | null, width: number, px: number, sign: boolean) => {
  const full = money(v, { sign });
  return full.length * px * 0.6 > width ? money(v, { sign, compact: true }) : full;
};

export const points = (d: WidgetData, labels?: string[]) =>
  (d.series ?? []).map((p, i) => ({ label: labels?.[i] ?? monthLabel(p[0]), value: p[1] }));
export const viewOf = (hook: string, config: Record<string, any>) => config.view ?? boot.value?.views[hook]?.[0]?.id;

// ---- headline -----------------------------------------------------------------------

/** The mockup's 700ms ease-out count-up when a figure changes. */
function useCountUp(v: number | null): number | null {
  const [shown, setShown] = useState<number | null>(v);
  const display = useRef<number | null>(v);
  useEffect(() => {
    if (v === null) { setShown(null); display.current = null; return; }
    const from = display.current;
    if (from === null || from === v) { setShown(v); display.current = v; return; }
    return countTo(from, v, (next) => { display.current = next; setShown(next); });
  }, [v]);
  return shown;
}

/**
 * A tile's one figure. Tall: label above figure above a note. Short (`compact`): figure
 * and label on one line, so the list underneath keeps its rows.
 */
export function Head({ box, label, value, sign, tone, delta, sub, compact, right, rightWidth = 0, onClick }: {
  box: Box; label: string; value: number | string | null; sign?: boolean; tone?: string;
  delta?: number | null; sub?: string; compact?: boolean; right?: ComponentChildren; rightWidth?: number; onClick?: (e: MouseEvent) => void;
}) {
  const inline = compact ?? box.h < 150;
  const num = typeof value === "number" ? value : null;
  const shown = useCountUp(num);
  // On one line the label sits beside the figure, so it claims its width first.
  const room = box.w - (right ? rightWidth + 16 : 0);
  const text = typeof value === "string" ? value : fitted(shown, inline ? Math.max(70, room - label.length * 8.4 - 8) : room, inline ? 20 : 28, !!sign);
  const fig = <span class={`tk-fig ${tone ?? signClass(num)}`} title={typeof value === "string" ? value : money(value, { sign })}>{text}</span>;
  const cap = <span class="label" title={label}>{label}</span>;
  const note = delta != null
    ? <span class="delta"><span class={signClass(delta)}>{short(delta, true)}</span> vs previous</span>
    : sub ? <span class="delta" title={sub}>{sub}</span> : null;
  const inner = inline ? <>{fig}{cap}</> : <>{cap}{fig}{note}</>;
  const head = onClick
    ? <button class={`tk-head tk-plain ${inline ? "inline" : ""}`} onClick={onClick}>{inner}</button>
    : <div class={`tk-head ${inline ? "inline" : ""}`}>{inner}</div>;
  return right ? <div class="tk-headrow">{head}<div class="tk-headside">{right}</div></div> : head;
}

export interface Stat { label: string; value: string; tone?: string; title?: string; sub?: string; extra?: ComponentChildren; onClick?: (e: MouseEvent) => void }

/** Labelled values side by side; they wrap onto more rows rather than truncate. */
export function Stats({ items, width, min = 68, big, oneRow }: { items: Stat[]; width: number; min?: number; big?: boolean; oneRow?: boolean }) {
  // A column is never narrower than its longest figure ("%" is a wide glyph).
  const need = Math.max(min, ...items.map((s) => s.value.length * (big ? 12 : 8) + (s.value.endsWith("%") ? 12 : 0)));
  const fit = Math.max(1, Math.min(items.length, Math.floor((width + 12) / (need + 12))));
  // Four items read as 2×2 rather than 3 + 1.
  const cols = items.length === 4 && fit === 3 ? 2 : fit;
  return (
    <div class={`tk-stats ${big ? "big" : ""}`} style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}>
      {(oneRow ? items.slice(0, cols) : items).map((s) => { // oneRow drops the last, least important ones
        const inner = <>
          <span class="label" title={s.label}>{s.label}</span>
          <span class={`tk-v ${s.tone ?? ""}`} title={s.title ?? s.value}>{s.value}</span>
          {s.sub && <span class="delta" title={s.sub}>{s.sub}</span>}
          {s.extra}
        </>;
        return s.onClick
          ? <button class="tk-stat tk-plain" key={s.label} onClick={s.onClick}>{inner}</button>
          : <div class="tk-stat" key={s.label}>{inner}</div>;
      })}
    </div>
  );
}

// ---- rows and tables ----------------------------------------------------------------

export interface RowItem {
  key: string | number;
  lead?: ComponentChildren;
  leadTone?: string;
  title: string;
  sub?: string;
  value?: string;
  /** A short quiet count in front of the value, such as "3×". */
  pre?: string;
  tone?: string;
  right?: ComponentChildren;
  mid?: ComponentChildren;
  bar?: number;
  barTone?: string;
  onClick?: (e: MouseEvent) => void;
}

/** The one list row. `two` shows the second line; `dense` is for the smallest tiles. */
export function Rows({ items, two, dense }: { items: RowItem[]; two?: boolean; dense?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  useReveal(ref, dataSig(items.map((r) => [r.title, r.value])), items.length > 0);
  return (
    <div ref={ref} class="tk-scroll">
      {items.map((r) => (
        <div class={`tk-row ${r.onClick ? "click" : ""} ${dense ? "dense" : ""}`} key={r.key}
          role={r.onClick ? "button" : undefined} tabIndex={r.onClick ? 0 : undefined} onClick={r.onClick}
          onKeyDown={(e) => { if (r.onClick && (e.key === "Enter" || e.key === " ") && e.target === e.currentTarget) { e.preventDefault(); r.onClick(e as any); } }}>
          {r.lead != null && <span class={`tk-lead ${r.leadTone ?? ""}`}>{r.lead}</span>}
          <span class="tk-text">
            <span class="tk-title" title={r.sub ? `${r.title} · ${r.sub}` : r.title}>{r.title}</span>
            {two && r.sub ? <span class="tk-sub" title={r.sub}>{r.sub}</span> : null}
          </span>
          {r.mid != null && <span class="tk-mid">{r.mid}</span>}
          {r.value != null && <span class={`tk-val ${r.tone ?? ""}`}>{r.pre && <span class="label">{r.pre} </span>}{r.value}</span>}
          {r.right}
          {r.bar != null && <span class="tk-rowbar"><i class={r.barTone ?? ""} style={{ width: `${Math.max(0, Math.min(1, r.bar)) * 100}%` }} /></span>}
        </div>
      ))}
    </div>
  );
}

export type TCol<T> = Col<T> & { from?: number };

/** The one table. A column with `from` appears once the tile is that wide. */
export function Table<T>({ width, cols, rows, empty, ...rest }: {
  width: number; cols: TCol<T>[]; rows: T[]; empty?: string; onRow?: (r: T) => void;
  sort?: { key: string; dir: "asc" | "desc" } | null; onSort?: (key: string) => void;
}) {
  if (!rows.length) return <Blank text={empty ?? "Nothing in this period."} />;
  return <div class="tk-scroll"><DataGrid tight cols={cols.filter((c) => width >= (c.from ?? 0))} rows={rows} {...rest} /></div>;
}

// ---- chart area, footer, empty ------------------------------------------------------

/** Takes whatever room is left and tells the chart how big that is. */
export function Fill({ min = 36, children }: { min?: number; children: (w: number, h: number) => ComponentChildren }) {
  const [ref, w, h] = useSize<HTMLDivElement>();
  return <div ref={ref} class="tk-fill">{w > 0 && h >= min ? <div>{children(w, h)}</div> : null}</div>;
}

/** Context on the left, at most one action on the right. */
export function Foot({ note, tone, action, onAction }: { note?: string | null; tone?: string; action?: string; onAction?: (e: MouseEvent) => void }) {
  return (
    <div class="tk-foot">
      <span class={`ell ${tone ?? ""}`} title={note ?? ""}>{note}</span>
      {action && <button class="link-btn" onClick={onAction}>{action}</button>}
    </div>
  );
}

export function Blank({ text, action, onAction }: { text: string; action?: string; onAction?: (e: MouseEvent) => void }) {
  return (
    <div class="tk-blank">
      <span>{text}</span>
      {action && <button class="link-btn" onClick={onAction}>{action}</button>}
    </div>
  );
}
