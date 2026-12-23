// One renderer per hook. A renderer is a pure function of WidgetData and the tile's band:
// it never computes a competing figure, categorises a row or opens the database (§1, App. I).
import type { ComponentChildren } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { api, type Row, type WidgetData } from "../api";
import { Bars, Bullet, Diverging, Donut, Legend, LineChart, Spark, Stack, Timeline, SERIES, dataSig, useReveal } from "../components/charts";
import { Banner, Button, Chip, DataGrid, Empty, Icon, IconButton, Markdown, Menu, ModeSeg, Proposals, Toggle, ask, type Col } from "../components/ui";
import { EM, count, longDate, money, monthLabel, pct, shortDate, signClass, MINUS, plural } from "../format";
import { bandsFor, hPx } from "../grid";
import { countTo } from "../motion";
import { askAssistant, boot, closePop, errorText, openAssistant, openPop, openRef, page, refresh, run, selections, setPeriod, setSelection, setTileConfig, sheetFilter, toast, lens, anchor } from "../state";
import { NotesEditor } from "../surfaces/Notes";

export interface BodyProps {
  data: WidgetData;
  hook: string;
  w: number;
  h: number;
  config: Record<string, any>;
  /** 1 = the real tile; a peek popout renders at full size. */
  peek?: boolean;
}

// Hooks whose figure is money going out: shown negative, in the negative colour.
const OUT = new Set(["outgoing_ledger", "spent", "upcoming_expenses", "ai_renewal_advisor"]);
const figOf = (hook: string, d: WidgetData) => (d.value === null ? null : OUT.has(hook) && d.value > 0 ? -d.value : d.value);

/** The mockup's 700ms ease-out count-up when a figure changes (anime.js). */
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

const Fig = ({ v, cls = "h3", sign, plus }: { v: number | null; cls?: "h4" | "h3" | "micro" | "hero"; sign?: number; plus?: boolean }) => {
  const shown = useCountUp(v);
  return <div class={`fig ${cls} ${signClass(sign ?? v)}`} title={money(v)}>{money(shown, { sign: plus })}</div>;
};

// Lists fill the tile and scroll inside it, as in the mockup; no "+N more" truncation.
const rowsFit = (_h: number, _pitch = 34, _used = 56) => 80;

/** A list of rows. The whole row is the hit area; `+N more` ends it, never a scrollbar (§5.2). */
function RowList({ rows, max, hook, signed = true, detail = true, onRow, action }: {
  rows: Row[]; max: number; hook: string; signed?: boolean; detail?: boolean; onRow?: (r: Row) => void; action?: (r: Row) => ComponentChildren;
}) {
  const shown = rows.slice(0, max);
  const ref = useRef<HTMLDivElement>(null);
  useReveal(ref, dataSig(shown.map((r) => [r.label, r.value]), rows.length), rows.length > 0);
  return (
    <div ref={ref} class="col" style={{ gap: 0, minHeight: 0 }}>
      {shown.map((r, i) => (
        <div class="list-row" role="button" tabIndex={0} key={i}
          onClick={() => (onRow ?? ((x: Row) => openRef(x.reference, { hook })))(r)}
          onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), (onRow ?? ((x: Row) => openRef(x.reference, { hook })))(r))}>
          <span class="ell">{r.label}</span>
          <span class="row" style={{ gap: 8 }}>
            {r.tags?.slice(0, 2).map((t) => <Chip key={t}>{t}</Chip>)}
            {r.value !== null && <span class={`mono ${signed ? signClass(r.value) : ""}`}>{money(r.value)}</span>}
            {action?.(r)}
          </span>
          {detail && r.detail ? <span class="sub ell">{r.detail}</span> : null}
        </div>
      ))}
      {rows.length > shown.length && <div class="grid-more">+{rows.length - shown.length} more</div>}
    </div>
  );
}

const Note = ({ d }: { d: WidgetData }) => (d.note ? <div class="label">{d.note}</div> : null);
const spark = (d: WidgetData) => (d.has_series && d.series ? d.series.map((p) => p[1]) : []);
const points = (d: WidgetData, labels?: string[]) => (d.series ?? []).map((p, i) => ({ label: labels?.[i] ?? monthLabel(p[0]), value: p[1] }));

const viewOf = (hook: string, config: Record<string, any>) => config.view ?? boot.value?.views[hook]?.[0]?.id;

// ---- Glance --------------------------------------------------------------------------------------

function HeroPL({ data: d, config, w, h, hook }: BodyProps) {
  const b = bandsFor(w, h);
  const view = viewOf(hook, config);
  const inc = d.extra.income as number, out = d.extra.expenses as number;
  if (b.compact) {
    if (view === "in_out") return <div class="col" style={{ gap: 2 }}><Fig v={inc} cls="micro" sign={1} /><Fig v={-out} cls="micro" sign={-1} /></div>;
    if (view === "trend") return <Spark points={spark(d)} height={28} />;
    return <Fig v={d.value} cls="micro" plus />;
  }
  const figure = (
    <div class="col" style={{ gap: 10 }}>
      {!b.compact && <span class="label">{d.extra.basis === "actual" ? "Actual net this period" : "Planned net this period"}</span>}
      {view === "in_out" ? <div class="col" style={{ gap: 2 }}><Fig v={inc} cls="h3" sign={1} /><Fig v={-out} cls="h3" sign={-1} /></div>
        : view === "trend" && d.has_series ? <LineChart points={points(d)} height={Math.max(60, hPx(h) - 110)} axis={false} />
        : <Fig v={d.value} cls={b.wide ? "hero" : "h4"} plus />}
      <Delta d={d} />
    </div>
  );
  if (b.wide) {
    return (
      <div class="row" style={{ alignItems: "stretch", gap: 24, flex: 1, minHeight: 0 }}>
        <div class="col" style={{ justifyContent: "center", gap: 14, flex: "none" }}>
          {figure}
          <div class="kv" style={{ borderTop: "1px solid var(--border-tile)", paddingTop: 8 }}><span>In <b class="pos">{money(inc, { compact: true })}</b></span><span>Out <b>{money(-out, { compact: true })}</b></span>{d.extra.savings_rate != null && <span>Saved <b>{pct(d.extra.savings_rate)}</b></span>}</div>
        </div>
        <div class="grow" style={{ alignSelf: "center" }}>{d.has_series && <LineChart points={points(d)} height={Math.max(70, hPx(h) - 80)} axis={false} />}</div>
      </div>
    );
  }
  const accounts = ((d.extra.accounts ?? []) as { id: string; name: string; net: number }[]);
  if (!b.wide && w >= 8 && accounts.length > 0 && view !== "trend") {
    const shown = accounts.slice(0, Math.max(1, Math.floor((hPx(h) - 80) / 34)));
    return (
      <div class="row" style={{ gap: 24, alignItems: "stretch", flex: 1, minHeight: 0 }}>
        <div class="col" style={{ gap: 8, flex: "none" }}>{figure}</div>
        <div class="col grow" style={{ gap: 10, paddingLeft: 20, borderLeft: "1px solid var(--border-tile)", minWidth: 0 }}>
          <span class="label">Actual by account</span>
          {shown.map((x) => (
            <button class="col link-btn" style={{ gap: 2, color: "inherit", alignItems: "flex-start", textAlign: "left", minWidth: 0, maxWidth: "100%", overflow: "hidden" }} key={x.id}
              title={`Show only ${x.name}`} onClick={() => setTileConfig(hook, { account: x.id })}>
              <span class="cell-item ell" style={{ maxWidth: "100%" }} title={x.name}>{x.name}</span><span class={`mono ${signClass(x.net)}`} style={{ fontSize: 13, maxWidth: "100%", overflow: "hidden", textOverflow: "ellipsis" }} title={money(x.net, { sign: true })}>{money(x.net, { sign: true })}</span>
            </button>
          ))}
          {accounts.length > shown.length && <span class="label">+{accounts.length - shown.length} more</span>}
        </div>
      </div>
    );
  }
  return (
    <div class="col" style={{ gap: 8 }}>
      {figure}
      {h >= 5 && <div class="kv"><span>In <b class="pos">{money(inc, { compact: true })}</b></span><span>Out <b>{money(-out, { compact: true })}</b></span>{d.extra.savings_rate != null && <span>Saved <b>{pct(d.extra.savings_rate)}</b></span>}</div>}
    </div>
  );
}
const Delta = ({ d }: { d: WidgetData }) => (d.delta === null ? null : <div class="delta"><span class={`mono ${signClass(d.delta)}`}>{money(d.delta, { sign: true })}</span> vs previous period</div>);

function PeriodSummary({ data: d, w }: BodyProps) {
  const x = d.extra as { income: number; expenses: number; net: number; prev_income: number; prev_expenses: number; prev_net: number; prev_label: string; start: string; end: string };
  const prev = String(x.prev_label ?? "").split(" ")[0];
  const open = (type: string) => { sheetFilter.value = { start: x.start, end: x.end, type }; page.value = "sheets"; };
  const cols = [
    { label: "In", value: x.income, prevValue: x.prev_income, type: "in", cls: "pos" },
    { label: "Out", value: -x.expenses, prevValue: -x.prev_expenses, type: "out", cls: "neg" },
    { label: "Net", value: d.value ?? 0, prevValue: x.prev_net, type: "all", cls: signClass(d.value) },
  ];
  return (
    <div class="col" style={{ gap: 10, flex: 1, justifyContent: "center" }}>
      <div class="ps-grid" style={{ gridTemplateColumns: w >= 12 ? "repeat(3, minmax(0, 1fr))" : "1fr" }}>
        {cols.map((c) => (
          <button class="ps-col" key={c.label} onClick={() => open(c.type)} title={`View ${c.label.toLowerCase()}`}>
            <span class="label">{c.label}</span>
            <span class={`fig h3 ${c.cls}`}>{money(c.value, { sign: c.label === "Net" })}</span>
            {prev && <span class="label"><span class={`mono ${signClass(c.value - c.prevValue)}`}>{money(c.value - c.prevValue, { sign: true })}</span> vs {prev}</span>}
          </button>
        ))}
      </div>
    </div>
  );
}

function Ledger({ data: d, hook, w, h, config }: BodyProps) {
  const b = bandsFor(w, h);
  const rows = d.rows ?? [];
  const max = rowsFit(h, 34, 54);
  // Column sorting is view state carried on the tile, exactly as the mockup stores it.
  const sort = (config.sort as { k: string; asc: boolean }) ?? { k: "detail", asc: true };
  const sortValue = (r: Row) => sort.k === "detail" ? r.detail : sort.k === "label" ? r.label : sort.k === "paid" ? (r.reference.paid ? 1 : 0) : r.value;
  const sorted = [...rows].sort((x, y) => {
    const a = sortValue(x) ?? "", b = sortValue(y) ?? "";
    return (a < b ? -1 : a > b ? 1 : 0) * (sort.asc ? 1 : -1);
  });
  const cols: Col<Row>[] = [
    { key: "detail", label: "Date", width: "60px", sortable: true, render: (r) => <span class="mono">{shortDate(r.detail)}</span> },
    { key: "label", label: "Item", sortable: true, render: (r) => <span class="row" style={{ gap: 6 }}>{r.reference.priority ? <span class="dot" style={{ background: "var(--warning)" }} title="Priority" /> : null}<span class="ell cell-item">{r.label}</span>{r.reference.subscription ? <span title="Repeats" class="muted">↻</span> : null}{r.reference.cancelled ? <Chip>cancelled</Chip> : null}{w >= 16 && r.tags.slice(0, 2).map((t) => <Chip key={t}>{t}</Chip>)}</span> },
    { key: "paid", label: "Paid", width: "44px", sortable: true, render: (r) => r.reference.id ? (
      <input class="tick" type="checkbox" aria-label={`Mark ${r.label} paid`} checked={!!r.reference.paid} onClick={(e) => e.stopPropagation()}
        onChange={(e) => run(() => api.post(`/api/items/${r.reference.id}/occurrence`, { action: "paid", date: r.reference.date, paid: (e.target as HTMLInputElement).checked }))} />) : null },
    { key: "value", label: "Amount", width: "92px", money: true, sortable: true, render: (r) => <span class={signClass(r.value)}>{money(r.value)}</span> },
  ];
  return (
    <DataGrid cols={cols} rows={sorted.slice(0, max)} onRow={(r) => openRef(r.reference, { hook })} more={rows.length - max}
      sort={{ key: sort.k, dir: sort.asc ? "asc" : "desc" }}
      onSort={(k) => setTileConfig(hook, { sort: { k, asc: sort.k === k ? !sort.asc : true } })}
      empty={d.note ?? "Nothing in this period."} />
  );
}

function SpentGained({ data: d, hook, h, w }: BodyProps) {
  const b = bandsFor(w, h);
  const rows = d.rows ?? [];
  return (
    <div class="col" style={{ gap: 6 }}>
      <Fig v={figOf(hook, d)} cls={b.compact ? "micro" : "h3"} sign={hook === "spent" ? -1 : 1} />
      {b.tall && (rows.length ? <RowList rows={rows} max={rowsFit(h, 34, 50)} hook={hook} signed={false} /> : <Empty>{d.note ?? "Nothing in this period."}</Empty>)}
    </div>
  );
}

function WeeklyPL({ data: d, h }: BodyProps) {
  const weeks = (d.extra.weeks ?? []) as { label: string; start: string; income: number; expenses: number; net: number; is_current: boolean }[];
  if (!weeks.length) return <Empty>{d.note ?? "No weeks in this period."}</Empty>;
  return (
    <div class="col" style={{ gap: 8 }}>
      <Diverging height={Math.max(80, hPx(h) - 110)}
        items={weeks.map((x) => ({ label: shortDate(x.start).split(" ")[0], up: x.income, down: x.expenses, tip: `${x.label}\nIn ${money(x.income)}\nOut ${money(x.expenses)}\nNet ${money(x.net, { sign: true })}` }))}
        onBar={(i) => setPeriod("week", weeks[i].start)} />
      <div class="row" style={{ gap: 6, fontSize: 14 }}><span class="sec">Net</span><b>{money(d.value, { sign: true })}</b><span class="sec">over {plural(weeks.length, "week")}</span></div>
    </div>
  );
}

function DueSoon({ data: d, w, h }: BodyProps) {
  const x = d.extra;
  const rows = d.rows ?? [];
  // The mockup treats the whole tile as one target: it opens a list of exactly these rows.
  const open = (e: MouseEvent) => openPop("list", { title: "Due soon and overdue", rows }, e.currentTarget as HTMLElement);
  const visible = rows.slice(0, Math.max(0, Math.floor((hPx(h) - 130) / 30)));
  return (
    <div class="col" style={{ gap: 8, flex: 1, cursor: "pointer" }} role="button" tabIndex={0} onClick={open}
      onKeyDown={(e) => { if ((e.key === "Enter" || e.key === " ") && e.target === e.currentTarget) { e.preventDefault(); open(e as any); } }}>
      <div class="row" style={{ flexWrap: "wrap", gap: 6 }}>
        <Chip kind="warn">{x.due_soon_count} due soon</Chip>
        {x.overdue_count > 0 && <Chip kind="neg">{x.overdue_count} overdue</Chip>}
      </div>
      {visible.map((r) => (
        <div class="row" key={r.label + r.detail} style={{ gap: 8, width: "100%" }}>
          <span class="ell cell-item grow">{r.label}</span><span class="label">{r.detail}</span><span class="mono neg" style={{ fontSize: 12 }}>{money(r.value)}</span>
        </div>
      ))}
      {(h >= 4 || !bandsFor(w, h).compact) && (
        <div class="stat-pair" style={{ marginTop: "auto" }}>
          <div style={{ minWidth: 0 }}><div class="label">Overdue</div><div class="big neg ell">{money(x.overdue_amount, { compact: true, decimals: 0 })}</div></div>
          <div style={{ minWidth: 0 }}><div class="label">Due soon</div><div class="big ell">{money(x.due_soon_amount, { compact: true, decimals: 0 })}</div></div>
        </div>
      )}
    </div>
  );
}

function Upcoming({ data: d, hook, h, w }: BodyProps) {
  const rows = d.rows ?? [];
  const n = rowsFit(h, 34, 74);
  return (
    <div class="col" style={{ gap: 8, minHeight: 0 }}>
      <div class="col" style={{ gap: 2 }}><Fig v={figOf(hook, d)} cls="h3" sign={-1} /><span class="label">{d.note}</span></div>
      {rows.length ? <PlainRows rows={rows.slice(0, n)} onRow={(r) => openRef(r.reference, { hook })} more={rows.length - n} /> : <Empty>{d.note ?? "Nothing due."}</Empty>}
    </div>
  );
}

/** Rows with no header: date, name, amount. The shape the mockup uses under a figure. */

function Goals({ data: d, hook, h, w, config }: BodyProps) {
  const rows = d.rows ?? [];
  const view = viewOf(hook, config);
  const b = bandsFor(w, h);
  if (!rows.length) return <Empty>{d.note ?? "No goals yet."}</Empty>;
  const top = rows[0];
  const goalBar = (r: Row) => (
    <div class="col" style={{ gap: 4 }} key={r.label}>
      <div class="row"><button class="link-btn grow ell cell-item" style={{ color: "inherit" }} onClick={() => openRef(r.reference)}>{r.label}</button><span class="mono sec" style={{ fontSize: 12 }}>{money(r.value, { compact: true, decimals: 0 })} of {money(r.reference.target, { compact: true, decimals: 0 })}</span></div>
      <div class="bar-track"><div class="bar-fill" style={{ width: `${Math.min(100, (r.reference.progress ?? 0) * 100)}%`, background: "var(--link)" }} /></div>
    </div>
  );
  if (b.compact) return <div class="col" style={{ gap: 4 }}>{goalBar(top)}{rows.length > 1 && <span class="label">+{rows.length - 1}</span>}</div>;
  if (view === "rows" || (b.tall && h >= 7)) {
    return (
      <DataGrid tight cols={[
        { key: "label", label: "Goal", render: (r: Row) => <span class="cell-item ell">{r.label}</span> },
        { key: "saved", label: "Saved", width: "84px", money: true, render: (r) => money(r.value, { compact: true, decimals: 0 }) },
        { key: "target", label: "Target", width: "84px", money: true, render: (r) => money(r.reference.target, { compact: true, decimals: 0 }) },
        { key: "eta", label: "Done by", width: "84px", render: (r) => r.reference.eta ? `${monthLabel(r.reference.eta)} ${String(r.reference.eta).slice(0, 4)}` : r.reference.months > 1200 ? "100+ yrs" : EM },
      ]} rows={rows.slice(0, rowsFit(h, 30, 20))} onRow={(r) => openRef(r.reference)} />
    );
  }
  const pctDone = Math.round((top.reference.progress ?? 0) * 100);
  return (
    <div class="col" style={{ gap: 8 }}>
      <span class="label">{top.label}{top.reference.eta ? ` · ${monthLabel(top.reference.eta)} ${String(top.reference.eta).slice(0, 4)}` : top.reference.months > 1200 ? " · 100+ years away" : ""}</span>
      <button class="link-btn" style={{ color: "var(--link)", fontSize: 26, fontWeight: 600, lineHeight: 1.15, textAlign: "left" }} onClick={() => openRef(top.reference)}>{pctDone}%</button>
      <div class="bar-track"><div class="bar-fill" style={{ width: `${Math.min(100, pctDone)}%`, background: "var(--link)" }} /></div>
      <span class="label">{money(top.value)} of {money(top.reference.target)}</span>
      {rows.length > 1 && h >= 5 && rows.slice(1, rowsFit(h, 40, 130) + 1).map(goalBar)}
    </div>
  );
}

function CostSummary({ data: d }: BodyProps) {
  const x = d.extra;
  return (
    <div class="col" style={{ gap: 10 }}>
      <div><Fig v={d.value} cls="h3" /><span class="label">per month</span></div>
      <div class="stat-strip">
        <button class="stat click link-btn" style={{ color: "inherit" }} onClick={() => openPop("peek", { hook: "subscription_list", title: "Subscription list" })}><span class="v">{x.count}</span><span class="l">Count</span></button>
        <div class="stat"><span class="v">{money(x.yearly, { compact: true, decimals: 0 })}</span><span class="l">Yearly</span></div>
        <button class="stat click link-btn" style={{ color: "inherit" }} onClick={() => openPop("peek", { hook: "people_roster", title: "People" })}><span class="v">{money(x.owed, { compact: true, decimals: 0 })}</span><span class="l">Owed</span></button>
      </div>
    </div>
  );
}

function BillsCalendar({ data: d, w, h }: BodyProps) {
  const days = (d.extra.days ?? []) as { date: string; total: number; bills: { name: string; amount: number; paid: boolean; item_id: string; occurrence: string }[] }[];
  const [y, m] = (d.extra.month ?? [0, 0]) as number[];
  const calRef = useRef<HTMLDivElement>(null);
  useReveal(calRef, dataSig(d.extra.month, days.map((x) => [x.date, x.total])), days.length > 0);
  if (!y) return <Empty>{d.note ?? "No bills this month"}</Empty>;
  if (!days.length) return (
    <div class="col" style={{ flex: 1, alignItems: "center", justifyContent: "center", gap: 8 }}>
      <Empty>No bills this month</Empty>
      <button class="link-btn" onClick={() => openRef({ kind: "new_item" })}>Add a recurring bill</button>
    </div>
  );
  const by = new Map(days.map((x) => [x.date, x]));
  const first = new Date(y, m - 1, 1);
  const offset = (first.getDay() + 6) % 7;
  const count = new Date(y, m, 0).getDate();
  const cells: (number | null)[] = [...Array(offset).fill(null), ...Array.from({ length: count }, (_, i) => i + 1)];
  const peak = d.extra.peak || 1;
  const today = boot.value?.today;
  return (
    <div ref={calRef} class="cal">
      <div class="cal-dow">{["M", "T", "W", "T", "F", "S", "S"].map((x, i) => <span key={i}>{x}</span>)}</div>
      <div class="cal-grid" role="grid" aria-label="Bills this month">
        {cells.map((day, i) => {
          if (day === null) return <span key={i} />;
          const key = `${y}-${String(m).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
          const rec = by.get(key);
          const heat = rec ? 0.1 + 0.3 * Math.min(1, rec.total / peak) : 0;
          return (
            <button key={i} class={`cal-cell ${rec ? "has" : ""} ${key === today ? "today" : ""}`}
              title={rec ? rec.bills.map((x) => `${x.name} ${money(x.amount)}${x.paid ? " (paid)" : ""}`).join("\n") : undefined}
              style={rec ? { background: `rgba(255,131,137,${heat.toFixed(2)})` } : undefined}
              onClick={(e) => {
                // A bill opens its occurrence; a busy day lists its bills; empty space is that day in the ledger.
                if (!rec) { sheetFilter.value = { start: key, end: key }; page.value = "sheets"; return; }
                if (rec.bills.length === 1) { openRef({ kind: "item", id: rec.bills[0].item_id, date: rec.bills[0].occurrence }); return; }
                openPop("list", {
                  title: `Bills on ${longDate(key)}`,
                  rows: rec.bills.map((b) => ({ label: b.name, detail: b.paid ? "paid" : "due", value: -b.amount, reference: { kind: "item", id: b.item_id, date: b.occurrence } })),
                }, e.currentTarget as HTMLElement);
              }}>
              <span>{day}</span>
              {rec && h >= 6 && w >= 16 && <span class="amt">{money(rec.total, { compact: true, decimals: 0 })}</span>}
              {rec && <span class="pk" />}
            </button>
          );
        })}
      </div>
      <div class="label row"><span class="dot" style={{ background: "var(--warning)", width: 5, height: 5 }} /> Bill due</div>
    </div>
  );
}

function SpendingCalendar({ data: d, w, h }: BodyProps) {
  const days = (d.extra.days ?? []) as { date: string; total: number; bills: { name: string; amount: number; paid: boolean; item_id: string; occurrence: string }[] }[];
  const [y, m] = (d.extra.month ?? [0, 0]) as number[];
  const calRef = useRef<HTMLDivElement>(null);
  useReveal(calRef, dataSig(d.extra.month, days.map((x) => [x.date, x.total])), days.length > 0);
  if (!y) return <Empty>{d.note ?? "No spending this month"}</Empty>;
  const by = new Map(days.map((x) => [x.date, x]));
  const first = new Date(y, m - 1, 1);
  const offset = (first.getDay() + 6) % 7;
  const count = new Date(y, m, 0).getDate();
  const cells: (number | null)[] = [...Array(offset).fill(null), ...Array.from({ length: count }, (_, i) => i + 1)];
  const peak = d.extra.peak || 1;
  const today = boot.value?.today;
  return (
    <div ref={calRef} class="cal">
      <div class="cal-dow">{["M", "T", "W", "T", "F", "S", "S"].map((x, i) => <span key={i}>{x}</span>)}</div>
      <div class="cal-grid" role="grid" aria-label="Spending this month">
        {cells.map((day, i) => {
          if (day === null) return <span key={i} />;
          const key = `${y}-${String(m).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
          const rec = by.get(key);
          const heat = rec?.total ? 0.12 + 0.55 * Math.min(1, rec.total / peak) : 0;
          return (
            <button key={i} class={`cal-cell ${rec?.total ? "has" : ""} ${key === today ? "today" : ""}`}
              title={`${longDate(key)} · ${rec?.total ? money(-rec.total) : "no spend"}${rec?.bills.length ? ` · due: ${rec.bills.map((x) => x.name).join(", ")}` : ""}`}
              style={rec?.total ? { background: `rgba(255,131,137,${heat.toFixed(2)})` } : undefined}
              onClick={() => { sheetFilter.value = { start: key, end: key }; page.value = "sheets"; }}>
              <span>{day}</span>
              {rec?.total && w >= 16 && h >= 5 ? <span class="amt">{money(-rec.total, { compact: true, decimals: 0 })}</span> : null}
              {rec?.bills.length ? <span class="pk" /> : null}
            </button>
          );
        })}
      </div>
      <div class="label row"><span class="dot" style={{ background: "var(--warning)", width: 5, height: 5 }} /> Bill due</div>
    </div>
  );
}

function Subscriptions({ data: d, hook, h, w }: BodyProps) {
  const rows = d.rows ?? [];
  const cols: Col<Row>[] = [
    { key: "label", label: "Name" },
    { key: "value", label: "Monthly", width: "96px", money: true, render: (r) => money(r.value) },
    { key: "detail", label: "Status", width: w >= 16 ? "180px" : "140px", render: (r) => <span class="sec ell">{r.detail ? `waiting on ${(r.reference.unpaid ?? []).map(personName).join(", ") || "others"}` : EM}</span> },
    { key: "act", label: "", width: "88px", render: (r) => r.reference.id && r.reference.unpaid?.length ? <Button small onClick={(e) => { e.stopPropagation(); run(async () => { for (const p of r.reference.unpaid) await api.post(`/api/items/${r.reference.id}/occurrence`, { action: "share_paid", date: r.reference.date, person: p, paid: true }); }, "Marked paid"); }}>Mark paid</Button> : null },
  ];
  return <DataGrid cols={cols} rows={rows.slice(0, rowsFit(h))} onRow={(r) => openRef(r.reference, { hook })} more={rows.length - rowsFit(h)} empty={d.note ?? "No recurring costs."} />;
}
const personName = (id: string) => (peopleCache.get(id) ?? id);
export const peopleCache = new Map<string, string>();

function Transactions({ data: d, hook, h }: BodyProps) {
  const rows = d.rows ?? [];
  const n = rowsFit(h, 34, 24);
  const cols: Col<Row>[] = [
    { key: "date", label: "Date", width: "60px", render: (r) => <span class="mono">{shortDate(r.detail.split(" · ")[0])}</span> },
    { key: "label", label: "Description", render: (r) => <span class="ell cell-item" title={r.label || undefined}>{r.label || "(no description)"}</span> },
    { key: "acct", label: "Category", width: "150px", render: (r) => { const p = r.detail.split(" · "); return <span class="row" style={{ gap: 6 }}><span class="ell sec" style={{ fontSize: 12 }}>{p[2] ?? ""}</span>{r.tags.includes("review") && <Chip kind="warn">review</Chip>}</span>; } },
    { key: "value", label: "Amount", width: "96px", money: true, render: (r) => <span class={signClass(r.value)}>{money(r.value)}</span> },
  ];
  return (
    <div class="col" style={{ minHeight: 0, gap: 6 }}>
      <DataGrid cols={cols} rows={rows.slice(0, n)} onRow={(r) => openRef(r.reference, { hook })} more={rows.length - n} empty={d.note ?? "No transactions."} />
      {rows.length > 0 && <button class="link-btn" style={{ fontSize: 12 }} onClick={() => (page.value = "sheets")}>Open all in Spreadsheets</button>}
    </div>
  );
}

function UncategorisedReview({ data: d }: BodyProps) {
  const rest = (d.note ?? "").split(" · ").slice(1);
  return (
    <button class="col link-btn" style={{ gap: 2, color: "inherit", alignItems: "flex-start" }} onClick={() => openPop("suggestions")}>
      <span style={{ fontSize: 20, lineHeight: "23px", fontWeight: 600, color: d.value ? "var(--warning)" : "var(--text)" }}>{d.value ?? 0}</span>
      <span class="label">uncategorised{rest.length ? ` · ${rest.join(" · ")}` : ""}</span>
    </button>
  );
}

function Pending({ data: d, hook, h }: BodyProps) {
  const rows = d.rows ?? [];
  const suggested = rows.filter((r) => /\d+%/.test(r.detail)).length;
  return (
    <div class="col" style={{ gap: 10, minHeight: 0 }}>
      <div class="stat-strip" style={{ gridAutoColumns: "auto", justifyContent: "start", gap: 28 }}>
        <div class="stat"><span class="v" style={{ fontSize: 22, color: "var(--warning)" }}>{d.value ?? 0}</span><span class="l">Waiting</span></div>
        <div class="stat"><span class="v" style={{ fontSize: 22 }}>{suggested}</span><span class="l">Suggested</span></div>
      </div>
      {rows.length ? (
        <div class="col" style={{ gap: 0 }}>
          {rows.slice(0, rowsFit(h, 40, 90)).map((r, i) => (
            <button class="list-row" key={i} onClick={() => openRef(r.reference)}>
              <span class="ell" title={r.label || undefined}>{r.label || "(no description)"}</span><span class={`mono ${signClass(r.value)}`} style={{ fontSize: 13 }}>{money(r.value)}</span>
              <span class="sub" style={{ fontSize: 11, color: /\d+%/.test(r.detail) ? "var(--purple)" : "var(--warning)" }}>{r.detail}</span>
            </button>
          ))}
        </div>
      ) : <Empty>{d.note ?? "Nothing is waiting."}</Empty>}
      <button class="link-btn" onClick={() => (page.value = "pending")}>Open Pending</button>
    </div>
  );
}

function Renewals({ data: d, w }: BodyProps) {
  const r = (d.extra.renewals ?? []) as { date: string; name: string; amount: number; item_id: string }[];
  if (!r.length) return <Empty>{d.note ?? "No renewals ahead."}</Empty>;
  return (
    <div class="col" style={{ gap: 6 }}>
      <div class="row"><span class="mono">{money(d.extra.total)}</span><span class="label">{d.note}</span></div>
      <Timeline items={r} start={r[0].date} days={d.extra.days ?? 60} onPick={(i) => openRef({ kind: "item", id: r[i].item_id, date: r[i].date })} />
    </div>
  );
}

function Untracked({ data: d, h }: BodyProps) {
  const rows = d.rows ?? [];
  return (
    <div class="col" style={{ gap: 6 }}>
      <div class="row"><Fig v={d.value} cls="h3" /><span class="label">per month</span></div>
      <RowList rows={rows} max={rowsFit(h, 34, 70)} hook="untracked_charges" action={(r) => <Button small onClick={(e) => { e.stopPropagation(); run(() => api.post("/api/charges/track", { name: r.label, merchant: r.reference.merchant, average: r.reference.average, interval_days: r.reference.interval_days, ids: r.reference.ids }), `Tracking ${r.label}`); }}>Track this</Button>} />
    </div>
  );
}

function People({ data: d, hook, h, w, config }: BodyProps) {
  const rows = d.rows ?? [];
  rows.forEach((r) => r.reference.id && peopleCache.set(r.reference.id, r.label));
  const view = viewOf(hook, config);
  const b = bandsFor(w, h);
  if (b.compact) return view === "roster" && rows[0] ? <div class="col" style={{ gap: 2 }}><span class="ell">{rows[0].label}</span><span class="mono">{money(rows[0].value)}</span><span class="label">{plural(rows.length, "person", "people")}</span></div> : <Fig v={d.value} cls="micro" />;
  return (
    <div class="col" style={{ gap: 6, minHeight: 0 }}>
      {view !== "roster" && <><Fig v={d.value} cls="h3" /><div class="label">outstanding · {d.note}</div></>}
      <RowList rows={rows} max={rowsFit(h, 34, view === "roster" ? 8 : 70)} hook={hook}
        action={(r) => r.value && r.value > 0.004 ? <Button small onClick={(e) => { e.stopPropagation(); run(() => api.post(`/api/people/${r.reference.id}/settle`), `Settled up with ${r.label}`); }}>Settle up</Button> : <Chip kind="pos">settled</Chip>} />
    </div>
  );
}

function Consumables({ data: d, hook, h, w, config }: BodyProps) {
  const view = viewOf(hook, config);
  const rows = d.rows ?? [];
  const b = bandsFor(w, h);
  if (b.compact || (!b.tall && view !== "grid")) return <div class="col" style={{ gap: 4 }}><Fig v={d.extra.per_year ?? d.value} cls="h3" /><span class="label">per year · {d.note}</span></div>;
  return (
    <DataGrid tight cols={[
      { key: "label", label: "Name" },
      { key: "qty", label: "Left", width: "56px", money: true, render: (r) => String(r.detail.split(" uses")[0]) },
      { key: "use", label: "Per use", width: "72px", money: true, render: (r) => money(r.reference.per_use) },
      { key: "day", label: "Per day", width: "72px", money: true, render: (r) => money(r.reference.per_day) },
      { key: "yr", label: "Per year", width: "84px", money: true, render: (r) => money(r.reference.per_year, { decimals: 0 }) },
    ]} rows={rows.slice(0, rowsFit(h, 26))} onRow={(r) => openRef(r.reference)} empty={d.note ?? "Nothing tracked."} />
  );
}

function FigureList({ data: d, hook, h, w }: BodyProps) {
  const rows = d.rows ?? [];
  const b = bandsFor(w, h);
  return (
    <div class="col" style={{ gap: 6, minHeight: 0 }}>
      <Fig v={figOf(hook, d)} cls={b.compact ? "micro" : "h3"} />
      {b.tall && rows.length ? <RowList rows={rows} max={rowsFit(h, 34, 60)} hook={hook} /> : <Note d={d} />}
    </div>
  );
}

function NetWorth({ data: d, w, h }: BodyProps) {
  const b = bandsFor(w, h);
  const foreign = (d.extra.foreign ?? []) as any[];
  return (
    <div class="col" style={{ gap: 6, flex: 1, minHeight: 0 }}>
      {d.has_series && !b.compact && <LineChart points={points(d)} height={Math.max(40, hPx(h) - 130)} axis={false} />}
      <Fig v={d.value} cls={b.compact ? "micro" : "h3"} />
      {d.delta !== null && <div class="delta"><span class={`mono ${signClass(d.delta)}`}>{money(d.delta, { sign: true })}</span> since last reading</div>}
      {foreign.length > 0 && <div class="label">{foreign.length} foreign-currency account{foreign.length > 1 ? "s" : ""} not included</div>}
    </div>
  );
}

function Accounts({ data: d, h }: BodyProps) {
  const rows = d.rows ?? [];
  return (
    <div class="col" style={{ gap: 6, minHeight: 0 }}>
      <Fig v={d.value} cls="h3" />
      <DataGrid cols={[
        { key: "label", label: "Account" },
        { key: "detail", label: "Detail", width: "160px", render: (r) => <span class="sec ell" title={r.detail}>{r.detail}</span> },
        { key: "value", label: "Balance", width: "110px", money: true, render: (r) => money(r.value) },
      ]} rows={rows.slice(0, rowsFit(h))} onRow={(r) => openRef(r.reference)} empty={d.note ?? "No accounts."} />
    </div>
  );
}

function BudgetPace({ data: d, h }: BodyProps) {
  const rows = d.rows ?? [];
  if (!rows.length) return <Empty>{d.note ?? "No budgets yet."}</Empty>;
  return (
    <div class="col" style={{ gap: 10, minHeight: 0 }}>
      {rows.slice(0, Math.max(1, Math.floor((hPx(h) - 70) / 46))).map((r) => {
        const over = !!r.reference.over_pace;
        const color = over ? "var(--warning)" : "var(--positive)";
        return (
          <button class="col link-btn" key={r.label} style={{ gap: 4, color: "inherit", textAlign: "left", width: "100%" }} onClick={() => openRef(r.reference)}>
            <span class="row" style={{ gap: 8, width: "100%" }}>
              <span class="dot" style={{ background: color, width: 7, height: 7 }} />
              <span class="ell cell-item" style={{ fontSize: 13 }}>{r.label}</span>
              <span style={{ fontSize: 12, color }}>{over ? "Ahead of pace" : "On track"}</span>
              <span class="grow" />
              <span class="mono" style={{ fontSize: 12, fontWeight: 500, color: "var(--text-secondary)" }}>{money(-(r.reference.actual ?? 0), { decimals: 0 })} / {money(r.reference.planned, { decimals: 0 })}</span>
            </span>
            <span class="bar-track" style={{ width: "100%" }}><span class="bar-fill" style={{ display: "block", width: `${Math.min(100, (r.reference.progress ?? 0) * 100)}%`, background: color }} /></span>
          </button>
        );
      })}
    </div>
  );
}

function MetricStrip({ data: d }: BodyProps) {
  const metrics = (d.extra.metrics ?? []) as { key: string; label: string; value: number; series: [string, number][] }[];
  return (
    <div class="stat-strip" style={{ alignItems: "end" }}>
      {metrics.map((m, i) => (
        <div class="stat" key={m.key}><span class="l">{m.label}</span><span class={`v ${m.key === "income" ? "pos" : ""}`}>{money(m.value, { compact: true, decimals: 0 })}</span><Spark points={m.series.map((p) => p[1])} height={28} color={SERIES[i]} /></div>
      ))}
    </div>
  );
}

function Records({ data: d }: BodyProps) {
  const recs = (d.extra.records ?? []) as { key: string; label: string; value: number | null; when: string; sign: number | null; count?: boolean }[];
  if (!recs.length) return <Empty>{d.note ?? ""}</Empty>;
  return (
    <div class="stat-strip">
      {recs.map((r) => (
        <div class="stat" key={r.key}>
          <span class="l">{r.label}</span>
          <span class={`v ${r.count ? "" : signClass(r.sign ?? r.value)}`}>{r.value === null ? EM : r.count ? String(r.value) : money(r.value, { compact: true, sign: ["best", "worst", "growth"].includes(r.key) })}</span>
          <span class="l">{r.when}</span>
        </div>
      ))}
    </div>
  );
}

function PLTrend({ data: d, w, h, hook }: BodyProps) {
  if (!d.has_series) return <><Fig v={d.value} cls="h3" /><Note d={d} /></>;
  const labels = (d.extra.labels ?? []) as string[];
  const pts = (d.extra.points ?? []) as { date: string; label: string; net: number }[];
  const sel = d.extra.selected ? pts.findIndex((p) => p.label === d.extra.selected || p.date === d.extra.selected) : -1;
  const chosen = selections.value["category_donut"]?.["month"] as string | undefined;
  return (
    <div class="col" style={{ gap: 4 }} onClick={(e) => e.target === e.currentTarget && setSelection("category_donut", null)}>
      <LineChart points={points(d, pts.map((p) => monthLabel(p.date)))} height={Math.max(90, hPx(h) - 90)}
        selected={pts.findIndex((p) => p.date === chosen)} onPoint={(i) => { const same = chosen === pts[i].date; for (const h of ["category_donut", "spending_composition"]) setSelection(h, same ? null : { anchor: pts[i].date }); }} />
    </div>
  );
}

function CategoryDonut({ data: d, w, h, hook }: BodyProps) {
  const slices = (d.extra.slices ?? []) as { label: string; value: number }[];
  if (!slices.length) return <Empty>{d.note ?? "No spending."}</Empty>;
  const sel = d.extra.selected as string;
  const size = Math.max(90, Math.min(170, hPx(h) - 90, hPx(1) * 0 + (w >= 14 ? 160 : 140)));
  return (
    <div class="row" style={{ alignItems: "center", gap: 16, minHeight: 0, flex: 1 }}>
      <Donut slices={slices} selected={sel} size={size} center={{ top: "Spent", value: money(d.value, { compact: true, decimals: 0 }) }}
        onSelect={(l) => openRef({ kind: "category", category: l })} />
      <div class="grow" style={{ minWidth: 0 }}><Legend slices={slices} selected={sel} limit={Math.max(3, Math.floor((hPx(h) - 80) / 26))} onSelect={(l) => openRef({ kind: "category", category: l })} /></div>
    </div>
  );
}

function MonthTable({ data: d, h }: BodyProps) {
  const rows = d.rows ?? [];
  const cur = d.note ? null : null;
  return (
    <DataGrid tight cols={[
      { key: "label", label: "Month" },
      { key: "inc", label: "Plan in", width: "96px", money: true, render: (r) => money(r.reference.income, { decimals: 0 }) },
      { key: "out", label: "Plan out", width: "96px", money: true, render: (r) => money(-r.reference.expenses, { decimals: 0 }) },
      { key: "net", label: "Plan net", width: "96px", money: true, render: (r) => <span class={signClass(r.value)}>{money(r.value, { decimals: 0 })}</span> },
      { key: "act", label: "Actual net", width: "104px", money: true, render: (r) => <span class={signClass(r.reference.actual_net)}>{money(r.reference.actual_net, { decimals: 0 })}</span> },
    ]} rows={rows.slice(0, rowsFit(h, 26, 20))} onRow={(r) => openRef(r.reference)} more={rows.length - rowsFit(h, 26, 20)} empty={d.note ?? ""} />
  );
}

function BudgetVsActual({ data: d, h }: BodyProps) {
  const rows = d.rows ?? [];
  if (!rows.length) return <Empty>{d.note === "no budgets yet" ? "There are no budgets yet. Add planned expenses with a category to see them here." : d.note ?? "No budgets."}</Empty>;
  return (
    <div class="col" style={{ gap: 8, minHeight: 0 }}>
      {rows.slice(0, Math.max(2, Math.floor((hPx(h) - 70) / 38))).map((r) => (
        <button class="list-row" key={r.label} style={{ display: "grid", gridTemplateColumns: "160px minmax(0,1fr) 150px", gap: 16 }} onClick={() => openRef(r.reference)}>
          <span class="ell">{r.label}</span><Bullet planned={r.reference.planned ?? 0} actual={r.reference.actual ?? 0} />
          <span class="mono right sec">{money(r.reference.actual, { decimals: 0 })} of {money(r.reference.planned, { decimals: 0 })}</span>
        </button>
      ))}
    </div>
  );
}

function Forecast({ data: d, h }: BodyProps) {
  const pts = (d.extra.points ?? []) as { label: string; balance: number; low: number; high: number }[];
  if (pts.length < 2) return <><Fig v={d.value} cls="h3" /><Note d={d} /></>;
  const firstNeg = pts.findIndex((p) => p.balance < 0);
  return (
    <div class="col" style={{ gap: 6 }}>
      <div class="kv"><span>Opening <b>{money(d.extra.opening, { compact: true })}</b></span><span>Low <b>{money(d.extra.low, { compact: true })}</b></span><span>High <b>{money(d.extra.high, { compact: true })}</b></span><span>σ <b>{money(d.extra.sigma, { compact: true })}</b></span></div>
      <LineChart points={pts.map((p) => ({ label: p.label.split(" ")[0].slice(0, 3), value: p.balance }))} band={pts.map((p) => ({ lo: p.low, hi: p.high }))} height={Math.max(100, hPx(h) - 90)}
        marker={firstNeg >= 0 ? { index: firstNeg, label: `Negative in ${pts[firstNeg].label}` } : undefined} />
      {d.extra.first_negative ? <Banner kind="warn">The balance first goes negative in {String(d.extra.first_negative)}.</Banner> : null}
    </div>
  );
}

function Composition({ data: d, w }: BodyProps) {
  const slices = (d.extra.slices ?? []) as { label: string; value: number }[];
  if (!slices.length) return <Empty>{d.note ?? "No spending."}</Empty>;
  return <div class="col" style={{ gap: 10 }}><Stack slices={slices} onSelect={(l) => openRef({ kind: "category", category: l })} /><Legend slices={slices} limit={8} onSelect={(l) => openRef({ kind: "category", category: l })} /></div>;
}

function PlanVsActual({ data: d, w, hook }: BodyProps) {
  const x = d.extra;
  const wide = w >= 16;
  const cell = (label: string, v: number, ref: string) => <button class="stat click link-btn" style={{ color: "inherit" }} onClick={() => openPop("peek", { hook: ref, title: label })}><span class={`v ${signClass(v)}`}>{money(v, { compact: true, decimals: 0 })}</span><span class="l">{label}</span></button>;
  return (
    <div class="col" style={{ gap: 10 }}>
      <div class="stat-strip">{cell("Plan in", x.plan_in, "incoming_ledger")}{cell("Plan out", -x.plan_out, "outgoing_ledger")}<div class="stat"><span class={`v ${signClass(d.value)}`}>{money(d.value, { compact: true, decimals: 0 })}</span><span class="l">Plan net</span></div></div>
      {wide && <div class="stat-strip"><div class="stat"><span class="v">{money(x.actual_in, { compact: true, decimals: 0 })}</span><span class="l">Actual in</span></div><div class="stat"><span class="v">{money(-x.actual_out, { compact: true, decimals: 0 })}</span><span class="l">Actual out</span></div><div class="stat"><span class="v">{x.settled} of {x.occurrences}</span><span class="l">Settled</span></div></div>}
    </div>
  );
}

function AreaFigure({ data: d, h }: BodyProps) {
  const labels = (d.extra.labels ?? []) as string[];
  return (
    <div class="col" style={{ gap: 6 }}>
      <div class="row"><Fig v={d.value} cls="h3" /><Note d={d} /></div>
      {d.has_series ? <LineChart points={points(d, labels.map((l) => l.slice(0, 3)))} height={Math.max(70, hPx(h) - 110)} /> : null}
    </div>
  );
}

function DailySpend({ data: d, h }: BodyProps) {
  const s = d.series ?? [];
  if (!s.length) return <Empty>{d.note ?? "No spending."}</Empty>;
  return <Bars items={s.map((p) => ({ label: String(Number(p[0].slice(8))), a: p[1], tip: `${longDate(p[0])}\n${money(p[1])}` }))} peak={d.extra.peak} colors={["var(--series-1)"]} height={Math.max(80, hPx(h) - 70)} />;
}

function Merchants({ data: d, h, hook }: BodyProps) {
  const rows = d.rows ?? [];
  const max = Math.max(1, ...rows.map((r) => r.value ?? 0));
  return (
    <div class="col" style={{ gap: 6, minHeight: 0 }}>
      {rows.slice(0, rowsFit(h, 40, 0)).map((r) => (
        <button class="list-row" key={r.label} onClick={() => openRef(r.reference)}>
          <span class="ell">{r.label} <span class="label">{r.detail}</span></span><span class="mono">{money(r.value, { decimals: 0 })}</span>
          <div class="bar-track" style={{ gridColumn: "1 / -1" }}><div class="bar-fill" style={{ width: `${((r.value ?? 0) / max) * 100}%` }} /></div>
        </button>
      ))}
      {!rows.length && <Empty>{d.note ?? ""}</Empty>}
    </div>
  );
}

function BudgetReport({ data: d, h }: BodyProps) {
  const rows = d.rows ?? [];
  if (!rows.length) return <Empty>{d.note === "no budgets yet" ? "There are no budgets yet. Add planned expenses with a category to see them here." : d.note ?? ""}</Empty>;
  return (
    <DataGrid tight cols={[
      { key: "label", label: "Category" },
      { key: "plan", label: "Planned", width: "96px", money: true, render: (r) => money(r.reference.planned) },
      { key: "act", label: "Actual", width: "96px", money: true, render: (r) => money(r.reference.actual) },
      { key: "var", label: "Variance", width: "96px", money: true, render: (r) => <span class={signClass(-(r.reference.variance ?? 0))}>{money(r.reference.variance, { sign: true })}</span> },
      { key: "cov", label: "Detail", width: "170px", render: (r) => <span class="sec ell">{r.detail.split(" · ")[1] ?? ""}</span> },
    ]} rows={rows.slice(0, rowsFit(h, 26, 20))} onRow={(r) => openRef(r.reference)} more={rows.length - rowsFit(h, 26, 20)} />
  );
}

// ---- Assistant, AI and notes ----------------------------------------------------------------------

function AIRows({ data: d, hook, h, w, verb, ctx }: BodyProps & { verb: string; ctx?: string }) {
  const rows = d.rows ?? [];
  return (
    <div class="col" style={{ gap: 6, minHeight: 0 }}>
      <div class="row"><Note d={d} /><span class="grow" />{rows.length > 0 && <Button small onClick={() => askAssistant(`${verb}\n\n${rows.map((r) => `- ${r.label}: ${money(r.value)} ${r.detail}`).join("\n")}`, ctx)}>{verb === "Explain" ? "Explain" : verb}</Button>}</div>
      {rows.length ? <RowList rows={rows} max={rowsFit(h, 34, 40)} hook={hook} /> : <Empty>{d.note ?? "Nothing to show."}</Empty>}
    </div>
  );
}

interface ChatMsg { id: string; role: "user" | "assistant" | "tool"; content: string; thinking: string; tool_calls: any[] }

function AIChat({ h }: BodyProps) {
  const b = boot.value!;
  const ready = b.ai.configured;
  const [msgs, setMsgs] = useState<ChatMsg[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [menu, setMenu] = useState<{ x: number; y: number } | null>(null);
  const [modelMenu, setModelMenu] = useState<{ x: number; y: number } | null>(null);
  const [tools, setTools] = useState<{ name: string; description: string; write: boolean; on: boolean }[] | null>(null);
  const [toolsOpen, setToolsOpen] = useState(false);
  const ctrl = useRef<AbortController | null>(null);
  const logRef = useRef<HTMLDivElement>(null);
  const load = () => api.get<{ messages: ChatMsg[] }>("/api/chat?limit=40").then((r) => setMsgs(r.messages)).catch(() => {});
  useEffect(() => { load(); }, []);
  useEffect(() => { const el = logRef.current; if (el) el.scrollTop = el.scrollHeight; }, [msgs.length, busy]);
  const send = async (text: string) => {
    const t = text.trim();
    if (!t || busy || !ready) return;
    setBusy(true); setErr(null); setDraft("");
    const c = new AbortController(); ctrl.current = c;
    setMsgs((m) => [...m, { id: `u-${Date.now()}`, role: "user", content: t, thinking: "", tool_calls: [] }]);
    try {
      const r = await api.post<{ messages: ChatMsg[] }>("/api/chat", { message: t }, c.signal);
      setMsgs(r.messages); refresh();
    } catch (e) {
      if (e instanceof DOMException && e.name === "AbortError") {
        setMsgs((m) => [...m, { id: `s-${Date.now()}`, role: "assistant", content: "Stopped.", thinking: "", tool_calls: [] }]);
      } else { setErr(errorText(e)); setDraft(t); }
    } finally { ctrl.current = null; setBusy(false); }
  };
  const stop = () => ctrl.current?.abort();
  const copy = (t: string) => navigator.clipboard?.writeText(t).then(() => toast("Copied"), () => toast("Could not copy"));
  const openTools = async () => {
    setToolsOpen((o) => !o);
    if (!tools) {
      try { setTools((await api.get<{ tools: typeof tools }>("/api/ai/tools")).tools); } catch (e) { toast(errorText(e), undefined, true); }
    }
  };
  const setTool = async (name: string, on: boolean) => {
    const next = (tools ?? []).map((t) => (t.name === name ? { ...t, on } : t));
    setTools(next);
    await run(() => api.patch("/api/settings", { ai_tools_off: next.filter((t) => !t.on).map((t) => t.name) }));
  };
  const truncate = async (id: string) => {
    try { return (await api.post<{ messages: ChatMsg[] }>("/api/chat/truncate", { from: id })).messages; }
    catch (e) { toast(errorText(e), undefined, true); return null; }
  };
  const removeMessage = async (id: string) => {
    try { setMsgs((await api.del<{ messages: ChatMsg[] }>(`/api/chat/${id}`)).messages); }
    catch (e) { toast(errorText(e), undefined, true); }
  };
  const editMessage = async (m: ChatMsg) => {
    const left = await truncate(m.id);
    if (left) { setMsgs(left); setDraft(m.content); }
  };
  const retryMessage = async (m: ChatMsg) => {
    const index = shown.findIndex((x) => x.id === m.id);
    let at = index - 1;
    while (at >= 0 && shown[at].role !== "user") at--;
    if (at < 0) return;
    const prompt = shown[at];
    const left = await truncate(prompt.id);
    if (left) { setMsgs(left); send(prompt.content); }
  };
  const starters = ["Where did my money go?", "What's due this week?", "Compare to last month", "How are my goals?"];
  const shown = msgs.filter((m) => m.role !== "tool");
  const lastUser = [...shown].reverse().find((m) => m.role === "user");
  const visible = shown.slice(-40);
  // Tool-call rounds are stored as separate empty assistant turns; fold them into the
  // answer they produced so the tile shows one "Used N tools" line, not empty bubbles.
  type DisplayTurn = { role: "user"; m: ChatMsg } | { role: "assistant"; m?: ChatMsg; calls: any[]; thinking: string };
  const turns: DisplayTurn[] = [];
  let pendingCalls: any[] = [];
  let pendingThinking: string[] = [];
  for (const m of visible) {
    if (m.role === "user") {
      if (pendingCalls.length || pendingThinking.length) {
        turns.push({ role: "assistant", calls: pendingCalls, thinking: pendingThinking.join("\n\n") });
        pendingCalls = []; pendingThinking = [];
      }
      turns.push({ role: "user", m });
      continue;
    }
    if ((m.tool_calls ?? []).length) pendingCalls.push(...m.tool_calls);
    if (m.thinking) pendingThinking.push(m.thinking);
    if (m.content.trim()) {
      turns.push({ role: "assistant", m, calls: pendingCalls, thinking: pendingThinking.join("\n\n") });
      pendingCalls = []; pendingThinking = [];
    }
  }
  if (pendingCalls.length || pendingThinking.length) {
    turns.push({ role: "assistant", calls: pendingCalls, thinking: pendingThinking.join("\n\n") });
  }
  const toolNames = (calls: any[]) =>
    [...new Set(calls.map((c) => c?.name ?? c?.function?.name).filter(Boolean))].join(", ");
  return (
    <div class="col" style={{ gap: 10, flex: 1, minHeight: 0 }}>
      <div class="chat-head">
        <button class="chat-model" data-menu-trigger="1" title={`Model and effort · ${b.ai.provider || "no provider"} · ${b.ai.model || "no model"}`}
          onClick={(e) => { if (modelMenu) { setModelMenu(null); return; } setMenu(null); const r = (e.currentTarget as HTMLElement).getBoundingClientRect(); setModelMenu({ x: r.left, y: r.bottom + 4 }); }}>
          <span class="dot" style={{ background: "var(--purple)", width: 6, height: 6 }} /><span class="mono ell">{b.ai.model || "no model"}</span>
        </button>
        <div class="chat-head-actions">
          <IconButton icon="maximize" label="Open full chat" onClick={() => openAssistant()} />
          <IconButton icon="more" label="Chat options" menuTrigger onClick={(e) => { if (menu) { setMenu(null); return; } setModelMenu(null); const r = (e.currentTarget as HTMLElement).getBoundingClientRect(); setMenu({ x: r.right - 200, y: r.bottom + 4 }); }} />
        </div>
        <div class="chat-mode"><ModeSeg /></div>
      </div>
      {modelMenu && <Menu at={modelMenu} onClose={() => setModelMenu(null)} items={[
        { label: `${b.ai.provider || "No provider"} · ${b.ai.model || "no model"}`, disabled: true },
        { label: "", divider: true },
        ...(["low", "medium", "high"] as const).map((v) => ({
          label: `Effort: ${v[0].toUpperCase()}${v.slice(1)}${(b.settings.ai_effort || "high") === v ? "  ✓" : ""}`,
          onClick: () => { run(() => api.patch("/api/settings", { ai_effort: v }), `Effort set to ${v}`); refresh(); },
        })),
        { label: "", divider: true },
        { label: "Change provider or model…", onClick: () => openPop("settings", { section: "Assistant" }) },
      ]} />}
      {menu && <Menu at={menu} onClose={() => setMenu(null)} items={[
        { label: "Open full chat", onClick: () => openAssistant() },
        { label: "", divider: true },
        { label: "New chat", disabled: !msgs.length, reason: "No conversation yet", onClick: () => ask("Start a new chat?", "Clears this conversation. Changes already applied to your ledger stay.", "New chat", async () => { await api.del("/api/chat"); setMsgs([]); refresh(); toast("New chat"); }, true) },
        { label: "Copy conversation", disabled: !msgs.length, reason: "No conversation yet", onClick: () => copy(msgs.map((m) => `${m.role === "user" ? "You" : "Assistant"}: ${m.content}`).join("\n\n")) },
        { label: toolsOpen ? "Hide tools" : "Manage tools", onClick: openTools },
        { label: "Assistant settings", onClick: () => openPop("settings", { section: "Assistant" }) },
      ]} />}
      {toolsOpen && (
        <div class="chat-tools">
          {tools === null ? <span class="label"><span class="spin" /> Loading tools</span> : tools.map((t) => (
            <div class="chat-tool" key={t.name}>
              <div class="col" style={{ gap: 1, minWidth: 0 }}><span class="mono" style={{ fontSize: 12 }}>{t.name}</span><span class="label ell">{t.description}</span></div>
              <span class={`tool-badge ${t.write ? "w" : "r"}`}>{t.write ? "Edits" : "Reads"}</span>
              <Toggle checked={t.on} label={t.name} onChange={(v) => setTool(t.name, v)} />
            </div>
          ))}
        </div>
      )}
      <Proposals />
      <div ref={logRef} class="col grow" style={{ gap: 12, overflowY: "auto", minHeight: 0 }}>
        {turns.length === 0 && !busy && <div class="sec" style={{ fontSize: 14 }}>Ask about your money. Answers come from your ledger.</div>}
        {turns.map((t, i) => t.role === "user" ? (
          <div class="chat-user" key={t.m.id}>
            <Markdown text={t.m.content} />
            <div class="row" style={{ gap: 6, justifyContent: "flex-end" }}>
              <button class="link-btn" disabled={busy} onClick={() => editMessage(t.m)}>Edit</button>
              <button class="link-btn" onClick={() => copy(t.m.content)}>Copy</button>
              <button class="link-btn" disabled={busy} onClick={() => removeMessage(t.m.id)}>Delete</button>
            </div>
          </div>
        ) : (
          <div class="chat-ai" key={t.m?.id ?? `turn-${i}`}>
            {t.calls.length > 0 && (
              <details class="disc">
                <summary>Used {t.calls.length} tool{t.calls.length === 1 ? "" : "s"}{toolNames(t.calls) ? ` · ${toolNames(t.calls)}` : ""}</summary>
                <pre>{JSON.stringify(t.calls, null, 2)}</pre>
              </details>
            )}
            {t.thinking && <details class="disc"><summary>Thinking</summary><pre>{t.thinking}</pre></details>}
            {t.m?.content.trim()
              ? <Markdown text={t.m.content} />
              : !t.m && <span class="label">No reply was saved. <button class="link-btn" onClick={() => openAssistant()}>Open the full chat</button></span>}
            {t.m && (
              <div class="row" style={{ gap: 6 }}>
                <button class="link-btn" onClick={() => t.m && copy(t.m.content)}>Copy</button>
                <button class="link-btn" disabled={busy} onClick={() => t.m && retryMessage(t.m)}>Retry</button>
                <button class="link-btn" disabled={busy} onClick={() => t.m && removeMessage(t.m.id)}>Delete</button>
              </div>
            )}
          </div>
        ))}
        {busy && <div class="row" style={{ gap: 8 }}><span class="spin" /><span class="label">Working on it</span><button class="link-btn" onClick={stop}>Stop</button></div>}
        {err && <div class="label" style={{ color: "var(--negative)" }}>{err}</div>}
      </div>
      <div class="chat-starters">
        {starters.map((s) => <button class="suggest" key={s} disabled={!ready || busy} onClick={() => send(s)}>{s}</button>)}
      </div>
      <div class="label" style={{ flex: "none" }}>AI can be wrong; not financial advice.</div>
      <div class="composer-box">
        <button class="chat-plus" aria-label="Tools" title="Tools" onClick={openTools}>+</button>
        <input value={draft} disabled={!ready} data-chat-input placeholder={ready ? "Ask, or tell me what to change" : "Set up a provider in Settings to chat"} aria-label="Ask the assistant"
          onInput={(e) => setDraft((e.target as HTMLInputElement).value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(draft); return; }
            if (e.key === "ArrowUp" && !draft && lastUser) { e.preventDefault(); setDraft(lastUser.content); }
            if (e.key === "Escape" && busy) { e.stopPropagation(); stop(); }
          }} />
        {busy ? <button class="send" aria-label="Stop" onClick={stop}><span style={{ fontSize: 11 }}>Stop</span></button>
          : <button class="send" aria-label="Send" disabled={!ready || !draft.trim()} onClick={() => send(draft)}><Icon name="send" size={16} /></button>}
      </div>
      {!ready && <button class="link-btn" onClick={() => openPop("settings", { section: "Assistant" })}>Open assistant settings</button>}
    </div>
  );
}

function AICanvas({ data: d, hook }: BodyProps) {
  return (
    <div class="col" style={{ gap: 4 }}>
      <Note d={d} />
      {(d.rows ?? []).map((r) => <button class="list-row" key={r.label} onClick={() => askAssistant(String(r.reference.prompt), `Tiles in view: ${(d.extra.peers ?? []).join(", ")}`)}><span>{r.label}</span><span /></button>)}
    </div>
  );
}

function TileBuilder({ data: d, h }: BodyProps) {
  const rows = d.rows ?? [];
  return (
    <div class="col" style={{ gap: 6 }}>
      <div class="row"><Note d={d} /><span class="grow" /><Button small kind="primary" onClick={() => askAssistant("Build me a custom tile. Ask what metric I want, write the query, validate it and save it with create_custom_tile.")}>Build a tile</Button></div>
      <RowList rows={rows} max={rowsFit(h, 34, 40)} hook="ai_tile_builder" />
    </div>
  );
}

function Notepad({ data: d, h }: BodyProps) {
  return <NotesEditor compact version={boot.value?.version} />;
}

function TextTile({ data: d, config, hook }: BodyProps) {
  const text: string = config.text ?? "";
  const [edit, setEdit] = useState(false);
  const [draft, setDraft] = useState(text);
  useEffect(() => setDraft(text), [text]);
  if (edit) {
    const save = () => { setEdit(false); setTileConfig(hook, { text: draft }); };
    return <textarea class="txt" style={{ flex: 1, resize: "none" }} autoFocus value={draft} aria-label="Text" onInput={(e) => setDraft((e.target as HTMLTextAreaElement).value)}
      onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); save(); } if (e.key === "Escape") { e.stopPropagation(); setDraft(text); setEdit(false); } }} onBlur={save} />;
  }
  return <div style={{ flex: 1, overflow: "auto", cursor: "text" }} tabIndex={0} onDblClick={() => setEdit(true)} onKeyDown={(e) => e.key === "Enter" && setEdit(true)}>{text ? <Markdown text={text} /> : <span class="muted">Double-click to write.</span>}</div>;
}

function Records_({ data: d, hook, h }: BodyProps) {
  const rows = d.rows ?? [];
  const n = rowsFit(h, 34, 20);
  if (hook === "import_history") {
    return <div class="col"><div class="row"><span class="fig micro">{count(d.value)}</span><Note d={d} /></div><DataGrid cols={[{ key: "label", label: "File" }, { key: "detail", label: "Result", width: "230px", render: (r) => <span class="sec ell" title={r.detail}>{r.detail}</span> }]} rows={rows.slice(0, n)} onRow={(r) => openRef(r.reference)} more={rows.length - n} empty={d.note ?? "No imports yet."} /></div>;
  }
  if (hook === "rules_overview") {
    return <div class="col"><div class="row"><span class="fig micro">{count(d.value)}</span><span class="label">active</span></div><DataGrid cols={[{ key: "label", label: "Pattern" }, { key: "detail", label: "Rule", width: "240px", render: (r) => <span class="sec ell" title={r.detail}>{r.detail}</span> }]} rows={rows.slice(0, n)} onRow={(r) => openRef(r.reference)} more={rows.length - n} empty={d.note ?? "No rules yet."} /></div>;
  }
  return <AuditBody rows={rows} n={n} note={d.note} />;
}
function AuditBody({ rows, n, note }: { rows: Row[]; n: number; note: string | null }) {
  const [actor, setActor] = useState("");
  const shown = rows.filter((r) => !actor || r.reference.actor === actor);
  const actors = [...new Set(rows.map((r) => r.reference.actor))];
  return (
    <div class="col" style={{ gap: 6 }}>
      <div class="row">{["", ...actors].map((a) => <button key={a} class={`chip ${actor === a ? "ai" : ""}`} style={{ border: 0, cursor: "pointer" }} aria-pressed={actor === a} onClick={() => setActor(a)}>{a ? ({ user: "You", ai: "AI", mcp: "MCP" } as any)[a] ?? a : "All"}</button>)}</div>
      <DataGrid cols={[{ key: "label", label: "Action", width: "150px" }, { key: "detail", label: "Actor and target", render: (r) => <span class="sec ell" title={r.detail}>{r.detail}</span> }]} rows={shown.slice(0, n)} onRow={(r) => openRef(r.reference)} more={shown.length - n} empty={note ?? "No changes logged yet."} />
    </div>
  );
}

function Generic({ data: d, hook, h, w }: BodyProps) {
  const rows = d.rows ?? [];
  return <div class="col" style={{ gap: 6 }}>{d.value !== null && <Fig v={d.value} />}{d.has_series && <LineChart points={points(d)} height={80} axis={false} />}{rows.length ? <RowList rows={rows} max={rowsFit(h)} hook={hook} /> : <Note d={d} />}</div>;
}

function PlainRows({ rows, onRow, more }: { rows: Row[]; onRow: (r: Row) => void; more?: number }) {
  return (
    <div class="col" style={{ gap: 0, minHeight: 0 }}>
      {rows.map((r, i) => (
        <div class="prow" role="button" tabIndex={0} key={i} onClick={() => onRow(r)} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), onRow(r))}>
          <span class="mono lab">{shortDate((r.detail.match(/\d{4}-\d{2}-\d{2}/) ?? [r.detail])[0])}</span>
          <span class="ell cell-item">{r.label}</span>
          <span class={`mono ${signClass(r.value)}`}>{money(r.value)}</span>
        </div>
      ))}
      {more && more > 0 ? <div class="grid-more">+{more} more</div> : null}
    </div>
  );
}

const BODIES: Record<string, (p: BodyProps) => any> = {
  hero_pl: HeroPL, period_summary: PeriodSummary, incoming_ledger: Ledger, outgoing_ledger: Ledger, spent: SpentGained, gained: SpentGained, weekly_pl: WeeklyPL,
  due_soon: DueSoon, upcoming_expenses: Upcoming, savings_goals: Goals, cost_summary: CostSummary, bills_calendar: BillsCalendar,
  subscription_list: Subscriptions, transactions_recent: Transactions, uncategorised_review: UncategorisedReview, pending_categorisation: Pending,
  renewal_timeline: Renewals, untracked_charges: Untracked, people_roster: People, consumables: Consumables, predicted_income: FigureList,
  net_worth: NetWorth, accounts_overview: Accounts, budget_pace: BudgetPace, metric_strip: MetricStrip, record_months: Records, savings_record: Records,
  pl_trend: PLTrend, category_donut: CategoryDonut, month_table: MonthTable, budget_vs_actual: BudgetVsActual, liquid_forecast: Forecast,
  spending_composition: Composition, plan_vs_actual: PlanVsActual, cumulative_savings: AreaFigure, spend_by_tag: Merchants, daily_spend: DailySpend,
  top_merchants: Merchants, budget_report: BudgetReport, spending_calendar: SpendingCalendar,
  ai_chat: AIChat, ai_insight: (p) => <AIRows {...p} verb="Explain" />, ai_anomalies: (p) => <AIRows {...p} verb="Explain" />,
  ai_goal_coach: (p) => <AIRows {...p} verb="Coach me" />, ai_renewal_advisor: (p) => <AIRows {...p} verb="Advise" />,
  ai_canvas: AICanvas, ai_tile_builder: TileBuilder, notepad: Notepad, text_tile: TextTile,
  import_history: Records_, rules_overview: Records_, audit_log: Records_,
};

// Tiles that are never "No data": they invite input or carry a considered empty state.
export const ALWAYS = new Set(["ai_chat", "ai_canvas", "ai_tile_builder", "notepad", "text_tile", "audit_log", "import_history", "rules_overview", "bills_calendar", "budget_vs_actual", "budget_report", "ai_insight", "ai_anomalies", "ai_goal_coach", "ai_renewal_advisor"]);

export function TileBody(props: BodyProps) {
  const { data, hook } = props;
  if (data.is_empty && !ALWAYS.has(hook)) return <div class="tile-nodata">No data</div>;
  const Body = BODIES[hook] ?? (hook.startsWith("custom:") ? Custom : Generic);
  return <Body {...props} />;
}

/** A custom tile: its three kinds map onto the ordinary tile grammar. */
function Custom({ data: d, h, hook }: BodyProps) {
  if (d.rows && d.rows.length) return <div class="col" style={{ minHeight: 0 }}><RowList rows={d.rows} max={rowsFit(h)} hook={hook} detail signed={false} onRow={() => {}} /><Note d={d} /></div>;
  if (d.has_series) return <div class="col"><LineChart points={points(d)} height={Math.max(80, hPx(h) - 80)} /><Note d={d} /></div>;
  return <div class="col"><Fig v={d.value} cls="h3" /><Note d={d} /></div>;
}
