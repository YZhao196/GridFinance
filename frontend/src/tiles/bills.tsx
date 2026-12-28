// Bills, subscriptions and budget tiles.
import { useEffect, useRef, useState } from "preact/hooks";
import type { ComponentChildren } from "preact";
import { api, type Row } from "../api";
import { Bullet, Timeline, dataSig, useReveal } from "../components/charts";
import { Button } from "../components/ui";
import { longDate, money, plural, shortDate, signClass } from "../format";
import { boot, openPop, openRef, page, run, sheetFilter } from "../state";
import { Blank, Fill, Foot, Head, Rows, Stats, Table, cash, short, whole, type BodyProps, type Box, type TCol } from "./kit";

const addBill = () => openRef({ kind: "new_item" });
const isoIn = (s: string) => (s.match(/\d{4}-\d{2}-\d{2}/) ?? [""])[0];

export function DueSoon({ data: d, box }: BodyProps) {
  const x = d.extra;
  const rows = d.rows ?? [];
  const list = (e: MouseEvent) => openPop("list", { title: "Due soon and overdue", rows }, e.currentTarget as HTMLElement);
  const count = (n: number) => (box.w >= 260 ? ` · ${n}` : "");
  return (
    <>
      {box.h < 100 && box.w >= 250 ? (
        // One line for both totals, so a short tile still lists more than one bill.
        <button class="tk-head tk-plain inline" onClick={list}>
          <span class={`tk-v ${x.overdue_count ? "neg" : ""}`} title={money(x.overdue_amount)}>{short(x.overdue_amount)}</span><span class="label">{x.overdue_count} late</span>
          <span class="tk-v" title={money(x.due_soon_amount)}>{short(x.due_soon_amount)}</span><span class="label">{x.due_soon_count} soon</span>
        </button>
      ) : (
        <Stats big={box.h >= 100} width={box.w} min={box.h < 100 ? 64 : 80} items={[
          { label: box.h < 100 ? `${x.overdue_count} late` : `Overdue${count(x.overdue_count)}`, value: short(x.overdue_amount), tone: x.overdue_count ? "neg" : "", title: money(x.overdue_amount), onClick: list },
          { label: box.h < 100 ? `${x.due_soon_count} soon` : `Due soon${count(x.due_soon_count)}`, value: short(x.due_soon_amount), title: money(x.due_soon_amount), onClick: list },
        ]} />
      )}
      <Rows two={box.h >= 230} dense={box.h < 100} items={rows.map((r, i) => ({
        key: i,
        lead: box.w >= 240 ? shortDate(String(r.reference.due ?? "")) : null,
        leadTone: r.reference.overdue ? "neg" : "",
        title: r.label,
        sub: r.reference.overdue ? "Overdue" : "Due soon",
        value: cash(r.value),
        tone: r.reference.overdue ? "neg" : "",
        onClick: () => openRef(r.reference),
      }))} />
      {box.h >= 180 && <Foot note={d.note} action="Add bill" onAction={addBill} />}
    </>
  );
}

/** Person names, fetched once: the share rows carry ids. */
function usePeople(): Map<string, string> {
  const [names, setNames] = useState(new Map<string, string>());
  useEffect(() => {
    api.get<{ rows: { id: string; name: string }[] }>("/api/e/people")
      .then((r) => setNames(new Map(r.rows.map((p) => [p.id, p.name])))).catch(() => {});
  }, []);
  return names;
}

export function Subscriptions({ data: d, hook, box }: BodyProps) {
  const rows = d.rows ?? [];
  const names = usePeople();
  const settle = (r: Row) => run(async () => {
    for (const p of r.reference.unpaid) await api.post(`/api/items/${r.reference.id}/occurrence`, { action: "share_paid", date: r.reference.date, person: p, paid: true });
  }, "Marked paid");
  return (
    <>
      <Head box={box} compact={box.h < 220} label="Owed to you" value={d.value} />
      <Rows two={box.h >= 150} items={rows.map((r, i) => {
        const unpaid: string[] = r.reference.unpaid ?? [];
        return {
          key: i, title: r.label, value: cash(r.value), pre: "bill", // the headline is their share, not this
          sub: unpaid.length ? `Waiting on ${unpaid.map((p) => names.get(p) ?? p).join(", ")}` : "Settled",
          right: unpaid.length && box.w >= 250 ? <Button small onClick={(e) => { e.stopPropagation(); settle(r); }}>Mark paid</Button> : undefined,
          onClick: () => openRef(r.reference, { hook }),
        };
      })} />
      {box.h >= 150 && <Foot note={d.note} action="Add bill" onAction={addBill} />}
    </>
  );
}

export function CostSummary({ data: d, box }: BodyProps) {
  const x = d.extra;
  const rows = d.rows ?? [];
  const peek = (hook: string, title: string) => () => openPop("peek", { hook, title });
  return (
    <>
      <Head box={box} compact={box.h < 170} label="Per month" value={-(d.value ?? 0)} tone="neg" sub={plural(x.count, "subscription")} />
      {box.h >= 64 && <Stats width={box.w} min={52} items={[
        { label: "Count", value: String(x.count), onClick: peek("subscription_list", "Subscription list") },
        { label: "Yearly", value: short(x.yearly), title: money(x.yearly) },
        { label: "Owed", value: short(x.owed), title: money(x.owed), onClick: peek("people_roster", "People") },
      ]} />}
      {box.h >= 170 && <Rows items={rows.map((r, i) => ({ key: i, title: r.label, value: cash(r.value), tone: "neg" }))} />}
    </>
  );
}

export function Renewals({ data: d, box }: BodyProps) {
  const items = (d.extra.renewals ?? []) as { date: string; occurrence: string; name: string; amount: number; item_id: string }[];
  if (!items.length) return <Blank text={d.note ?? "No renewals ahead."} />;
  const open = (i: number) => openRef({ kind: "item", id: items[i].item_id, date: items[i].occurrence });
  const chart = box.w >= 300;
  const list = !chart || box.h >= 220;
  const timeline = (h: number) => <Timeline height={h} items={items} start={items[0].date} days={d.extra.days ?? 60} onPick={open} />;
  return (
    <>
      <Head box={box} compact={box.h < 200} label={`${plural(items.length, "renewal")} · ${d.note}`} value={-d.extra.total} tone="neg" />
      {chart && (list
        ? <div style={{ flex: "none", height: 96 }}>{timeline(96)}</div>
        : <Fill min={48}>{(_w, h) => timeline(Math.min(h, 130))}</Fill>)}
      {list && <Rows items={items.map((r, i) => ({ key: i, lead: shortDate(r.date), title: r.name, value: cash(-r.amount), tone: "neg", onClick: () => open(i) }))} />}
    </>
  );
}

export function Untracked({ data: d, box }: BodyProps) {
  const rows = d.rows ?? [];
  const track = (r: Row) => run(() => api.post("/api/charges/track", { name: r.label, merchant: r.reference.merchant, average: r.reference.average, interval_days: r.reference.interval_days, ids: r.reference.ids }), `Tracking ${r.label}`);
  return (
    <>
      <Head box={box} compact={box.h < 220} label="Per month" value={-(d.value ?? 0)} tone="neg" />
      <Rows two={box.h >= 150} items={rows.map((r, i) => ({
        key: i, title: r.label, sub: r.detail, value: cash(r.value),
        right: <Button small onClick={(e) => { e.stopPropagation(); track(r); }}>Track</Button>,
        onClick: () => openRef(r.reference),
      }))} />
      {box.h >= 160 && <Foot note={d.note} />}
    </>
  );
}

export function Upcoming({ data: d, hook, box }: BodyProps) {
  const rows = d.rows ?? [];
  return (
    <>
      <Head box={box} compact={box.h < 220} label="Coming up" value={-(d.value ?? 0)} tone="neg" sub={d.note ?? undefined} />
      {rows.length
        ? <Rows items={rows.map((r, i) => ({ key: i, lead: shortDate(isoIn(r.detail)), title: r.label, value: cash(-(r.value ?? 0)), tone: "neg", onClick: () => openRef(r.reference, { hook }) }))} />
        : <Blank text="Nothing due." />}
      {box.h >= 150 && <Foot note={box.h < 220 ? d.note : null} action="Add bill" onAction={addBill} />}
    </>
  );
}

// ---- calendars ----------------------------------------------------------------------

type Bill = { name: string; amount: number; paid: boolean; item_id: string; occurrence: string };
type Day = { date: string; total: number; bills: Bill[] };

/** The month grid both calendars draw into. `cell` renders one day's contents and behaviour. */
export function MonthGrid({ y, m, w, h, label, title, cell }: {
  y: number; m: number; w: number; h: number; label: string; title?: string;
  cell: (key: string, day: number, roomy: boolean) => ComponentChildren;
}) {
  const offset = (new Date(y, m - 1, 1).getDay() + 6) % 7;
  const count = new Date(y, m, 0).getDate();
  const weeks = Math.ceil((offset + count) / 7);
  const cellH = (h - 17 - (title ? 16 : 0) - (weeks - 1) * 3) / weeks;
  const roomy = cellH >= 32 && (w - 18) / 7 >= 40;
  return (
    <div class="cal" style={{ height: h }}>
      {title && <span class="label">{title}</span>}
      <div class="cal-dow">{["M", "T", "W", "T", "F", "S", "S"].map((x, i) => <span key={i}>{x}</span>)}</div>
      <div class="cal-grid" role="grid" aria-label={label}>
        {Array.from({ length: offset }, (_, i) => <span key={`b${i}`} />)}
        {Array.from({ length: count }, (_, i) => cell(`${y}-${String(m).padStart(2, "0")}-${String(i + 1).padStart(2, "0")}`, i + 1, roomy))}
      </div>
    </div>
  );
}

/** The list's share of a wide calendar tile, so its headline is sized to it and not the tile. */
const sideOf = (box: Box) => ({ w: Math.floor((box.w - 41) / 2.6), h: box.h });

/** Calendar on the left; once the tile is wide enough, a list beside it. */
function CalendarLayout({ box, grid, side }: { box: Box; grid: (w: number, h: number) => ComponentChildren; side: ComponentChildren }) {
  const beside = box.w >= 540;
  const main = <Fill min={60}>{grid}</Fill>;
  if (!beside) return main;
  return (
    <div class="tk-split">
      <div style={{ flex: 1.6 }}>{main}</div>
      <div class="tk-side" style={{ flex: 1 }}>{side}</div>
    </div>
  );
}

export function BillsCalendar({ data: d, box }: BodyProps) {
  const days = (d.extra.days ?? []) as Day[];
  const [y, m] = (d.extra.month ?? [0, 0]) as number[];
  const ref = useRef<HTMLDivElement>(null);
  useReveal(ref, dataSig(d.extra.month, days.map((x) => [x.date, x.total])), days.length > 0);
  if (!y) return <Blank text={d.note ?? "No bills this month"} action="Add a recurring bill" onAction={addBill} />;
  const by = new Map(days.map((x) => [x.date, x]));
  const peak = d.extra.peak || 1;
  const today = boot.value?.today;
  const openBill = (b: Bill) => openRef({ kind: "item", id: b.item_id, date: b.occurrence });
  const all = days.flatMap((x) => x.bills.map((b) => ({ ...b, date: x.date })));
  return (
    <div ref={ref} class="tk">
      <CalendarLayout box={box}
        grid={(w, h) => <MonthGrid y={y} m={m} w={w} h={h} label="Bills this month" cell={(key, day, roomy) => {
          const rec = by.get(key);
          const heat = rec ? 0.1 + 0.3 * Math.min(1, rec.total / peak) : 0;
          return (
            <button key={key} class={`cal-cell ${rec ? "has" : ""} ${key === today ? "today" : ""}`}
              title={rec ? rec.bills.map((x) => `${x.name} ${money(x.amount)}${x.paid ? " (paid)" : ""}`).join("\n") : longDate(key)}
              style={rec ? { background: `rgba(255,131,137,${heat.toFixed(2)})` } : undefined}
              onClick={(e) => {
                // A bill opens its occurrence; a busy day lists its bills; empty space is that day in the ledger.
                if (!rec) { sheetFilter.value = { start: key, end: key }; page.value = "sheets"; return; }
                if (rec.bills.length === 1) return openBill(rec.bills[0]);
                openPop("list", { title: `Bills on ${longDate(key)}`, rows: rec.bills.map((b) => ({ label: b.name, detail: b.paid ? "paid" : "due", value: -b.amount, reference: { kind: "item", id: b.item_id, date: b.occurrence } })) }, e.currentTarget as HTMLElement);
              }}>
              <span>{day}</span>
              {rec && roomy && <span class="amt">{short(rec.total)}</span>}
              {rec && <span class="pk" />}
            </button>
          );
        }} />}
        side={<>
          <Head box={sideOf(box)} compact label={all.length ? d.note ?? "" : "Due"} value={-(d.value ?? 0)} tone="neg" />
          {all.length
            ? <Rows items={all.map((b, i) => ({ key: i, lead: shortDate(b.date), title: b.name, value: cash(-b.amount), tone: b.paid ? "muted" : "neg", sub: b.paid ? "Paid" : "Due", onClick: () => openBill(b) }))} />
            : <Blank text="No bills this month" action="Add a recurring bill" onAction={addBill} />}
        </>} />
    </div>
  );
}

export function SpendingCalendar({ data: d, box }: BodyProps) {
  const days = (d.extra.days ?? []) as Day[];
  const [y, m] = (d.extra.month ?? [0, 0]) as number[];
  const ref = useRef<HTMLDivElement>(null);
  useReveal(ref, dataSig(d.extra.month, days.map((x) => [x.date, x.total])), days.length > 0);
  if (!y) return <Blank text={d.note ?? "No spending this month"} />;
  const by = new Map(days.map((x) => [x.date, x]));
  const peak = d.extra.peak || 1;
  const today = boot.value?.today;
  const show = (key: string) => { sheetFilter.value = { start: key, end: key }; page.value = "sheets"; };
  // Over a quarter or year the grid shows the latest month with spending, and the side totals that month.
  const long = days.length > 31;
  const shown = long ? [...days].reverse().find((x) => x.total > 0)?.date.slice(0, 7) : undefined;
  const [gy, gm] = shown ? shown.split("-").map(Number) : [y, m];
  const inGrid = shown ? days.filter((x) => x.date.startsWith(shown)) : days;
  const total = shown ? inGrid.reduce((s, x) => s + x.total, 0) : d.value ?? 0;
  const monthName = new Date(gy, gm - 1, 1).toLocaleString("en-US", { month: "long" });
  const top = inGrid.filter((x) => x.total > 0).sort((a, b) => b.total - a.total).slice(0, 10);
  return (
    <div ref={ref} class="tk">
      <CalendarLayout box={box}
        grid={(w, h) => <MonthGrid y={gy} m={gm} w={w} h={h} title={long && box.w < 540 ? `${monthName} ${gy}` : undefined} label="Spending this month" cell={(key, day, roomy) => {
          const rec = by.get(key);
          const heat = rec?.total ? 0.12 + 0.55 * Math.min(1, rec.total / peak) : 0;
          return (
            <button key={key} class={`cal-cell ${rec?.total ? "has" : ""} ${key === today ? "today" : ""}`}
              title={`${longDate(key)} · ${rec?.total ? money(-rec.total) : "no spend"}${rec?.bills.length ? ` · due: ${rec.bills.map((x) => x.name).join(", ")}` : ""}`}
              style={rec?.total ? { background: `rgba(255,131,137,${heat.toFixed(2)})` } : undefined}
              onClick={() => show(key)}>
              <span>{day}</span>
              {rec?.total && roomy ? <span class="amt">{short(rec.total)}</span> : null}
              {rec?.bills.length ? <span class="pk" /> : null}
            </button>
          );
        }} />}
        side={<>
          <Head box={sideOf(box)} compact label={long ? monthName.slice(0, 3) : "Spent"} value={-total} tone="neg" />
          <span class="label">Biggest days</span>
          <Rows items={top.map((x) => ({ key: x.date, lead: shortDate(x.date), title: new Date(`${x.date}T00:00`).toLocaleDateString("en-US", { weekday: "long" }), value: cash(-x.total), tone: "neg", onClick: () => show(x.date) }))} />
        </>} />
    </div>
  );
}

// ---- budgets ------------------------------------------------------------------------

const noBudgets = (note: string | null) => (note === "no budgets yet" ? "No budgets yet. Add planned expenses with a category." : note ?? "No budgets yet.");

export function BudgetPace({ data: d, box }: BodyProps) {
  const rows = d.rows ?? [];
  if (!rows.length) return <Blank text={noBudgets(d.note)} action="Add bill" onAction={addBill} />;
  // A finished period has no pace, so "over budget" is checked on its own.
  const over = rows.filter((r) => !r.reference.on_track).length;
  const ahead = rows.filter((r) => r.reference.over_pace && r.reference.on_track).length;
  // Trouble first, so a short tile shows the categories the headline counts.
  const rank = (r: Row) => (!r.reference.on_track ? (r.reference.planned ? 3 : 2) : r.reference.over_pace ? 1 : 0);
  return (
    <>
      <Head box={box} compact={box.h < 230} label={over ? "Over budget" : ahead ? "Ahead of pace" : "On track"}
        value={`${over || ahead || rows.length} of ${rows.length}`} tone={over ? "neg" : ahead ? "warn" : "pos"} />
      <Rows two={box.h >= 200} items={[...rows].sort((a, b) => rank(b) - rank(a)).map((r) => {
        const state = !r.reference.on_track ? "neg" : r.reference.over_pace ? "warn" : "";
        return {
          key: r.label, title: r.label, sub: !r.reference.planned ? "No budget" : state === "neg" ? "Over budget" : state === "warn" ? "Ahead of pace" : "On track",
          value: `${whole(r.reference.actual ?? 0)} of ${whole(r.reference.planned)}`, tone: state || "sec",
          bar: r.reference.progress ?? 0, barTone: state || "pos",
          onClick: () => openRef(r.reference),
        };
      })} />
    </>
  );
}

export function BudgetVsActual({ data: d, box }: BodyProps) {
  const rows = d.rows ?? [];
  if (!rows.length) return <Blank text={noBudgets(d.note)} action="Add bill" onAction={addBill} />;
  const planned = d.extra.planned as number, actual = d.extra.actual as number;
  const wide = box.w >= 460;
  return (
    <>
      {box.h >= 190
        ? <Stats big width={box.w} min={80} items={[
            { label: "Planned", value: short(planned), title: money(planned) },
            { label: "Actual", value: short(actual), title: money(actual) },
            { label: "Left", value: short(planned - actual, true), tone: signClass(planned - actual) },
          ]} />
        : <Head box={box} compact label="Left" value={planned - actual} />}
      <Rows items={rows.map((r) => ({
        key: r.label, title: r.label,
        mid: wide ? <Bullet planned={r.reference.planned ?? 0} actual={r.reference.actual ?? 0} /> : undefined,
        value: `${whole(r.reference.actual)} of ${whole(r.reference.planned)}`, tone: "sec",
        bar: wide ? undefined : (r.reference.planned ? r.reference.actual / r.reference.planned : 0),
        barTone: r.reference.actual > r.reference.planned ? "neg" : "",
        onClick: () => openRef(r.reference),
      }))} />
    </>
  );
}

export function BudgetReport({ data: d, box }: BodyProps) {
  const rows = d.rows ?? [];
  if (!rows.length) return <Blank text={noBudgets(d.note)} action="Add bill" onAction={addBill} />;
  const variance = rows.reduce((s, r) => s + (r.reference.variance ?? 0), 0);
  const money80 = { width: "76px", money: true };
  const cols: TCol<Row>[] = [
    { key: "label", label: "Category", render: (r) => <span class="ell cell-item" title={r.label}>{r.label}</span> },
    { key: "plan", label: "Plan", ...money80, from: 340, render: (r) => whole(r.reference.planned) },
    { key: "act", label: "Actual", ...money80, from: 340, render: (r) => whole(r.reference.actual) },
    { key: "var", label: "Diff", ...money80, render: (r) => <span class={signClass(r.reference.variance ?? 0)}>{whole(r.reference.variance, true)}</span> },
    { key: "bar", label: "Used", width: "120px", from: 560, render: (r) => <Bullet planned={r.reference.planned ?? 0} actual={r.reference.actual ?? 0} /> },
  ];
  return (
    <>
      {box.h >= 190
        ? <Stats big width={box.w} min={80} items={[
            { label: "Planned", value: short(d.extra.planned) },
            { label: "Actual", value: short(d.extra.actual) },
            { label: "Diff", value: short(variance, true), tone: signClass(variance) },
          ]} />
        : <Head box={box} compact label="Difference" value={variance} sign tone={signClass(variance)} />} {/* variance is planned − actual: positive is under budget */}
      <Table width={box.w} cols={cols} rows={rows} onRow={(r) => openRef(r.reference)} />
      {box.h >= 150 && <Foot note={d.note} />}
    </>
  );
}
