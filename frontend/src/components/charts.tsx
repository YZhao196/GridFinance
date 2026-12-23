// Hand-painted SVG charts against the token set (Appendix B: no charting library).
import { useEffect, useRef, useState } from "preact/hooks";
import { signal } from "@preact/signals";
import { clamp, money, shortDate, parseDay } from "../format";
import { motionOff, revealIn } from "../motion";

export const SERIES = ["var(--series-1)", "var(--series-2)", "var(--series-3)", "var(--series-4)", "var(--series-5)", "var(--series-6)", "var(--series-7)", "var(--series-8)"];

const tip = signal<{ x: number; y: number; text: string } | null>(null);
// shortcut: the box is estimated from the text, not measured; it flips left/up near the window edge.
export const showTip = (e: { clientX: number; clientY: number }, text: string) => {
  const lines = text.split("\n");
  const w = Math.max(...lines.map((l) => l.length)) * 7 + 20, h = lines.length * 16 + 12;
  tip.value = { x: e.clientX + 12 + w > window.innerWidth ? Math.max(4, e.clientX - 12 - w) : e.clientX + 12, y: e.clientY + 12 + h > window.innerHeight ? Math.max(4, e.clientY - 12 - h) : e.clientY + 12, text };
};
export const hideTip = () => (tip.value = null);
export const TipHost = () => (tip.value ? <div class="chart-tip" style={{ left: tip.value.x, top: tip.value.y }}>{tip.value.text}</div> : null);

export function useSize<T extends HTMLElement>(): [{ current: T | null }, number, number] {
  const ref = useRef<T>(null);
  const [size, setSize] = useState<[number, number]>([0, 0]);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const obs = new ResizeObserver(() => setSize([el.clientWidth, el.clientHeight]));
    obs.observe(el);
    setSize([el.clientWidth, el.clientHeight]);
    return () => obs.disconnect();
  }, []);
  return [ref, size[0], size[1]];
}

const path = (pts: number[][]) => pts.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`).join(" ");

/** The mockup's reveal: a chart fades and lifts 4px when it appears or its data changes. */
export function useReveal(ref: { current: HTMLElement | null }, key: string, ready: boolean) {
  const last = useRef("");
  useEffect(() => {
    if (!ready || motionOff() || last.current === key) return;
    last.current = key;
    revealIn(ref.current);
  }, [key, ready]);
}
export const dataSig = (...parts: unknown[]) => parts.map(String).join("|");

export interface Pt { label: string; value: number }

/** A line or area over time. One point is a fact, not a trend: callers suppress below two. */
export function LineChart({ points, height = 120, area = true, color = "var(--series-1)", selected, onPoint, band, axis = true, format = (v: number) => money(v, { compact: true, decimals: 0 }), marker }: {
  points: Pt[]; height?: number; area?: boolean; color?: string; selected?: number | null;
  onPoint?: (i: number) => void; band?: { lo: number; hi: number }[]; axis?: boolean;
  format?: (v: number) => string; marker?: { index: number; label: string };
}) {
  const [ref, width] = useSize<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  useReveal(ref, dataSig(points.map((p) => p.value)), width > 0);
  const all = [...points.map((p) => p.value), ...(band ? band.flatMap((b) => [b.lo, b.hi]) : [])];
  let lo = Math.min(0, ...all), hi = Math.max(0, ...all);
  if (lo === hi) { hi = lo + 1; }
  const padL = axis ? Math.max(...[hi, (hi + lo) / 2, lo].map((t) => format(t).length)) * 6 + 10 : 4;
  const padR = axis ? 14 : 6, padT = 8, padB = axis ? 18 : 4;
  const w = Math.max(40, width), h = height;
  const sx = (i: number) => padL + (points.length === 1 ? 0 : (i / (points.length - 1)) * (w - padL - padR));
  const sy = (v: number) => padT + (1 - (v - lo) / (hi - lo)) * (h - padT - padB);
  const line = points.map((p, i) => [sx(i), sy(p.value)] as [number, number]);
  const zero = sy(0);
  const ticks = [hi, (hi + lo) / 2, lo];
  const every = Math.max(1, Math.ceil(points.length / Math.max(2, Math.floor((w - padL) / 56))));
  return (
    <div ref={ref} style={{ width: "100%" }}>
      {width > 0 && (
        <svg class="chart" width={w} height={h} role="img" aria-label="Line chart">
          {axis && ticks.map((t, i) => (
            <g key={i}><line class="gl" x1={padL} x2={w - padR} y1={sy(t)} y2={sy(t)} /><text x={padL - 6} y={sy(t) + 4} text-anchor="end">{format(t)}</text></g>
          ))}
          {lo < 0 && hi > 0 && <line x1={padL} x2={w - padR} y1={zero} y2={zero} stroke="var(--border-light)" stroke-dasharray="3 3" />}
          {band && band.length === points.length && (
            <path d={`${path(band.map((b, i) => [sx(i), sy(b.hi)]))} ${path(band.map((b, i) => [sx(i), sy(b.lo)]).reverse()).replace("M", "L")} Z`} fill="rgba(120,169,255,0.12)" />
          )}
          {area && points.length > 1 && <path d={`${path(line)} L${sx(points.length - 1)} ${zero} L${sx(0)} ${zero} Z`} fill={color} opacity="0.14" />}
          {points.length > 1 && <path d={path(line)} fill="none" stroke={color} stroke-width="1.75" stroke-linejoin="round" />}
          {axis && points.map((p, i) => i % every === 0 && <text key={i} x={sx(i)} y={h - 3} text-anchor="middle">{p.label}</text>)}
          {points.map((p, i) => (
            <g key={i}>
              {(selected === i || points.length === 1) && <circle cx={sx(i)} cy={sy(p.value)} r="5" fill="var(--bg-card)" stroke={color} stroke-width="2" />}
              {hover === i && selected !== i && <circle cx={sx(i)} cy={sy(p.value)} r="4" fill={color} style={{ transition: "r 110ms" }} />}
              <circle class="hit" cx={sx(i)} cy={sy(p.value)} r="9" fill="transparent" tabIndex={onPoint ? 0 : undefined} role={onPoint ? "button" : undefined}
                aria-label={`${p.label}: ${money(p.value)}`}
                onMouseEnter={() => setHover(i)}
                onMouseMove={(e) => showTip(e, `${p.label}\n${money(p.value)}`)} onMouseLeave={() => { setHover(null); hideTip(); }}
                onClick={() => onPoint?.(i)} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onPoint?.(i)} />
            </g>
          ))}
          {marker && points[marker.index] && (
            <g><circle cx={sx(marker.index)} cy={sy(points[marker.index].value)} r="5" fill="var(--negative)" /><text x={sx(marker.index)} y={Math.max(10, sy(points[marker.index].value) - 10)} text-anchor={sx(marker.index) > w - 45 ? "end" : sx(marker.index) < padL + 35 ? "start" : "middle"} style={{ fill: "var(--negative)" }}>{marker.label}</text></g>
          )}
        </svg>
      )}
    </div>
  );
}

/** A tiny line with no axes, for compact bands and metric strips. */
export function Spark({ points, height = 28, color = "var(--series-1)", width }: { points: number[]; height?: number; color?: string; width?: number }) {
  const [ref, measured] = useSize<HTMLDivElement>();
  const w = width ?? measured;
  useReveal(ref, dataSig(points), w > 0);
  if (points.length < 2) return <div ref={ref} style={{ height }} />;
  const lo = Math.min(...points), hi = Math.max(...points), span = hi - lo || 1;
  const pts = points.map((v, i) => [(i / (points.length - 1)) * (w - 2) + 1, height - 2 - ((v - lo) / span) * (height - 4)] as [number, number]);
  return (
    <div ref={ref} style={{ width: width ?? "100%" }}>
      {w > 0 && <svg class="sparkline" width={w} height={height} aria-hidden="true"><path d={path(pts)} fill="none" stroke={color} stroke-width="1.5" stroke-linejoin="round" /></svg>}
    </div>
  );
}

/** Vertical bars; a second value draws a pair (in / out). */
export function Bars({ items, height = 120, onBar, peak, colors = ["var(--positive)", "var(--negative)"] }: {
  items: { label: string; a: number; b?: number; tip?: string; current?: boolean }[]; height?: number; onBar?: (i: number) => void; peak?: number; colors?: string[];
}) {
  const [ref, width] = useSize<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  useReveal(ref, dataSig(items.map((i) => [i.a, i.b])), width > 0);
  const max = Math.max(1, ...items.flatMap((i) => [Math.abs(i.a), Math.abs(i.b ?? 0)]));
  const padB = 16, h = height - padB;
  const slot = width / Math.max(1, items.length);
  const paired = items.some((i) => i.b !== undefined);
  const bw = Math.max(2, Math.min(28, (slot - 6) / (paired ? 2 : 1)));
  const every = Math.max(1, Math.ceil(items.length / Math.max(1, Math.floor(width / 44))));
  return (
    <div ref={ref} style={{ width: "100%" }}>
      {width > 0 && (
        <svg class="chart" width={width} height={height} role="img" aria-label="Bar chart">
          <line class="gl" x1="0" x2={width} y1={h} y2={h} />
          {items.map((it, i) => {
            const cx = slot * i + slot / 2;
            const ha = (Math.abs(it.a) / max) * (h - 4), hb = (Math.abs(it.b ?? 0) / max) * (h - 4);
            const x0 = paired ? cx - bw - 1 : cx - bw / 2;
            return (
              <g key={i} class="hit" tabIndex={onBar ? 0 : undefined} role={onBar ? "button" : undefined} aria-label={it.tip ?? it.label}
                style={{ opacity: hover === null || hover === i ? 1 : 0.45, transition: "opacity 110ms" }}
                onMouseEnter={() => setHover(i)} onMouseMove={(e) => showTip(e, it.tip ?? `${it.label}\n${money(it.a)}`)} onMouseLeave={() => { setHover(null); hideTip(); }}
                onClick={() => onBar?.(i)} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onBar?.(i)}>
                <rect x={slot * i} y="0" width={slot} height={height} fill="transparent" />
                <rect x={x0} y={h - ha} width={bw} height={ha} rx="1" fill={peak !== undefined && Math.abs(it.a) === peak ? "var(--warning)" : colors[0]}
                  style={{ transition: "y 400ms cubic-bezier(0,0,0.38,0.9), height 400ms cubic-bezier(0,0,0.38,0.9)" }} />
                {paired && <rect x={cx + 1} y={h - hb} width={bw} height={hb} rx="1" fill={colors[1]}
                  style={{ transition: "y 400ms cubic-bezier(0,0,0.38,0.9), height 400ms cubic-bezier(0,0,0.38,0.9)" }} />}
                {it.current && <rect x={slot * i + 2} y={h + 2} width={slot - 4} height="2" fill="var(--primary)" />}
                {i % every === 0 && <text x={cx} y={height - 3} text-anchor="middle">{it.label}</text>}
              </g>
            );
          })}
        </svg>
      )}
    </div>
  );
}

/** A donut. Ramp by series, not by sign; hover names a segment, click opens it. */
export function Donut({ slices, selected, onSelect, size = 140, center }: {
  slices: { label: string; value: number }[]; selected?: string | null; onSelect?: (label: string) => void; size?: number; center?: { top: string; value: string };
}) {
  const total = slices.reduce((s, x) => s + x.value, 0) || 1;
  const r = 40, c = 2 * Math.PI * r;
  let acc = 0;
  const ref = useRef<HTMLDivElement>(null);
  const [hover, setHover] = useState<string | null>(null);
  useReveal(ref, dataSig(slices.map((s) => s.value)), slices.length > 0);
  return (
    <div ref={ref} style={{ position: "relative", width: size, height: size, flex: "none" }}>
      <svg width={size} height={size} viewBox="0 0 100 100" style={{ transform: "rotate(-90deg)" }} role="img" aria-label="Donut chart">
        <circle cx="50" cy="50" r={r} fill="none" stroke="#2b2b2b" stroke-width="12" />
        {slices.map((s, i) => {
          const len = (s.value / total) * c;
          const off = -acc;
          acc += len;
          const sel = selected === s.label || hover === s.label;
          return (
            <circle key={s.label} class="hit" cx="50" cy="50" r={r} fill="none" stroke={SERIES[i % SERIES.length]} stroke-width={sel ? 15 : 12}
              style={{ transition: "stroke-width 110ms cubic-bezier(0.2,0,0.38,0.9)" }}
              stroke-dasharray={`${Math.max(0, len - 0.6)} ${c}`} stroke-dashoffset={off} tabIndex={0} role="button"
              aria-label={`${s.label}: ${money(s.value)}`}
              onMouseEnter={() => setHover(s.label)}
              onMouseMove={(e) => showTip(e, `${s.label}\n${money(s.value)} · ${Math.round((s.value / total) * 100)}%`)} onMouseLeave={() => { setHover(null); hideTip(); }}
              onClick={() => onSelect?.(s.label)} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onSelect?.(s.label)} />
          );
        })}
      </svg>
      {center && (
        <div style={{ position: "absolute", inset: 0, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", pointerEvents: "none" }}>
          <span class="label">{center.top}</span><span class="mono" style={{ fontSize: 16 }}>{center.value}</span>
        </div>
      )}
    </div>
  );
}

export function Legend({ slices, onSelect, selected, limit, total: whole, offset = 0 }: { slices: { label: string; value: number }[]; onSelect?: (l: string) => void; selected?: string | null; limit?: number; total?: number; offset?: number }) {
  const total = whole || slices.reduce((s, x) => s + x.value, 0) || 1;
  const shown = limit ? slices.slice(0, limit) : slices;
  return (
    <div class="legend" role="list">
      {shown.map((s, i) => (
        <div class="item" key={s.label} role="listitem" onClick={() => onSelect?.(s.label)} style={{ fontWeight: selected === s.label ? 600 : 400 }}>
          <span class="dot" style={{ background: SERIES[(i + offset) % SERIES.length] }} />
          <span class="ell tk-name" title={s.label}>{s.label}</span>
          <span class="label right">{Math.round((s.value / total) * 100)}%</span>
          <span class="mono right sec">{money(s.value, { compact: true, decimals: 0 })}</span>
        </div>
      ))}
      {limit && slices.length > limit ? <span class="label" style={{ gridColumn: "1 / -1" }}>+{slices.length - limit} more</span> : null}
    </div>
  );
}

export function Stack({ slices, onSelect }: { slices: { label: string; value: number }[]; onSelect?: (l: string) => void }) {
  const total = slices.reduce((s, x) => s + x.value, 0) || 1;
  const ref = useRef<HTMLDivElement>(null);
  const [hover, setHover] = useState<number | null>(null);
  useReveal(ref, dataSig(slices.map((s) => s.value)), slices.length > 0);
  return (
    <div ref={ref} style={{ display: "flex", height: 28, borderRadius: 4, overflow: "hidden", gap: 2 }} role="img" aria-label="Spending composition">
      {slices.map((s, i) => (
        <div key={s.label} class="hit" tabIndex={0} role="button" aria-label={`${s.label}: ${money(s.value)}`}
          style={{ width: `${(s.value / total) * 100}%`, background: SERIES[i % SERIES.length], cursor: "pointer", minWidth: 2, opacity: hover === null || hover === i ? 1 : 0.45, transition: "opacity 110ms" }}
          onMouseEnter={() => setHover(i)} onMouseMove={(e) => showTip(e, `${s.label}\n${money(s.value)}`)} onMouseLeave={() => { setHover(null); hideTip(); }}
          onClick={() => onSelect?.(s.label)} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onSelect?.(s.label)} />
      ))}
    </div>
  );
}

/** A dot-plot of upcoming renewals, dot size by amount (§6.1). */
export function Timeline({ items, start, days, onPick, height = 96 }: { items: { date: string; name: string; amount: number; id?: string }[]; start: string; days: number; onPick?: (i: number) => void; height?: number }) {
  const [ref, width] = useSize<HTMLDivElement>();
  useReveal(ref, dataSig(items.map((i) => [i.date, i.amount])), width > 0);
  const padB = 16;
  // Only as many dates as the width has room for.
  const steps = width >= 420 ? 4 : width >= 200 ? 2 : 1;
  const t0 = parseDay(start)?.getTime() ?? Date.now();
  const max = Math.max(1, ...items.map((i) => i.amount));
  const byDay = new Map<string, number>();
  return (
    <div ref={ref} style={{ width: "100%" }}>
      {width > 0 && (
        <svg class="chart" width={width} height={height} role="img" aria-label="Renewal timeline">
          <line class="gl" x1="0" x2={width} y1={height - padB} y2={height - padB} />
          {Array.from({ length: steps + 1 }, (_, i) => (
            <text key={i} x={(i / steps) * width} y={height - 3} text-anchor={i === 0 ? "start" : i === steps ? "end" : "middle"}>{shortDate(new Date(t0 + (i / steps) * days * 86400000).toISOString())}</text>
          ))}
          {items.map((it, i) => {
            const d = ((parseDay(it.date)?.getTime() ?? t0) - t0) / 86400000;
            const stack = byDay.get(it.date) ?? 0;
            byDay.set(it.date, stack + 1);
            const r = 3 + Math.sqrt(it.amount / max) * 7;
            const cx = clamp((d / days) * (width - 16) + 8, 8, width - 8);
            const cy = height - padB - 4 - r - stack * 12;
            return (
              <circle key={i} class="hit" cx={cx} cy={Math.max(r, cy)} r={r} fill="var(--series-1)" opacity="0.8" tabIndex={0} role="button"
                aria-label={`${it.name}, ${shortDate(it.date)}, ${money(it.amount)}`}
                onMouseMove={(e) => showTip(e, `${it.name}\n${shortDate(it.date)} · ${money(it.amount)}`)} onMouseLeave={hideTip}
                onClick={() => onPick?.(i)} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onPick?.(i)} />
            );
          })}
        </svg>
      )}
    </div>
  );
}

/** Bullet bar: planned track, actual fill. */
export function Bullet({ planned, actual }: { planned: number; actual: number }) {
  const max = Math.max(planned, actual, 1);
  const over = actual > planned && planned > 0;
  return (
    <div class="bar-track" style={{ height: 8, position: "relative" }} aria-hidden="true">
      <div class="bar-fill" style={{ width: `${(actual / max) * 100}%`, background: over ? "var(--negative)" : "var(--series-1)" }} />
      <div style={{ position: "absolute", top: -2, bottom: -2, left: `${(planned / max) * 100}%`, width: 2, background: "var(--text)" }} />
    </div>
  );
}

/** Paired bars around a midline: income grows up in green, spending down in red (the mockup's Weekly P&L). */
export function Diverging({ items, height = 120, onBar }: { items: { label: string; up: number; down: number; tip?: string }[]; height?: number; onBar?: (i: number) => void }) {
  const [ref, width] = useSize<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  useReveal(ref, dataSig(items.map((i) => [i.up, i.down])), width > 0);
  const padB = 18, h = height - padB, mid = h / 2;
  const max = Math.max(1, ...items.flatMap((i) => [i.up, i.down]));
  const slot = width / Math.max(1, items.length);
  const bw = Math.max(8, Math.min(80, slot - 12));
  return (
    <div ref={ref} style={{ width: "100%" }}>
      {width > 0 && (
        <svg class="chart" width={width} height={height} role="img" aria-label="Weekly in and out">
          {items.map((it, i) => {
            const cx = slot * i + slot / 2;
            const up = (it.up / max) * (mid - 2), down = (it.down / max) * (mid - 2);
            return (
              <g key={i} class="hit" tabIndex={onBar ? 0 : undefined} role={onBar ? "button" : undefined} aria-label={it.tip ?? it.label}
                style={{ opacity: hover === null || hover === i ? 1 : 0.45, transition: "opacity 110ms" }}
                onMouseEnter={() => setHover(i)} onMouseMove={(e) => showTip(e, it.tip ?? it.label)} onMouseLeave={() => { setHover(null); hideTip(); }}
                onClick={() => onBar?.(i)} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onBar?.(i)}>
                <rect x={slot * i} y="0" width={slot} height={height} fill="transparent" />
                <path d={`M${cx - bw / 2} ${mid} v${-Math.max(0, up - 3)} q0 -3 3 -3 h${bw - 6} q3 0 3 3 v${Math.max(0, up - 3)} z`} fill="var(--positive)" />
                <path d={`M${cx - bw / 2} ${mid} v${Math.max(0, down - 3)} q0 3 3 3 h${bw - 6} q3 0 3 -3 v${-Math.max(0, down - 3)} z`} fill="var(--negative)" />
                <text x={cx} y={height - 3} text-anchor="middle">{it.label}</text>
              </g>
            );
          })}
          <line x1="0" x2={width} y1={mid} y2={mid} stroke="var(--border-tile)" />
        </svg>
      )}
    </div>
  );
}
