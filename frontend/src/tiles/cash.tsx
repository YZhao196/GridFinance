// Cash flow tiles. Layouts are chosen from the measured box, in px.
import { api, type Row } from "../api";
import { Bars, Diverging, LineChart } from "../components/charts";
import { Chip } from "../components/ui";
import { money, pct, shortDate, signClass, plural } from "../format";
import { openPop, openRef, page, run, setPeriod, setTileConfig, sheetFilter } from "../state";
import { Blank, Fill, Foot, Head, Rows, Stats, Table, cash, points, short, viewOf, whole, type BodyProps, type TCol } from "./kit";

export function HeroPL({ data: d, config, box, hook }: BodyProps) {
  const view = viewOf(hook, config);
  const inc = d.extra.income as number, out = d.extra.expenses as number;
  const accounts = (d.extra.accounts ?? []) as { id: string; name: string; net: number }[];
  const label = d.extra.basis === "actual" ? "Actual net" : "Planned net";
  const chart = (
    <Fill>{(w, h) => d.has_series ? <LineChart points={points(d)} height={h} axis={w >= 260 && h >= 90} /> : <Blank text="A trend needs two months." />}</Fill>
  );
  if (view === "trend") return <><Head box={box} label={label} value={d.value} sign compact={box.h < 150} delta={d.delta} />{chart}</>;

  // The account list needs less room than a chart, and is what the default size shows.
  const beside = accounts.length > 0 ? box.w >= 330 && box.h >= 76 : box.w >= 430 && box.h >= 100;
  const leftW = beside ? Math.min(240, Math.round(box.w * 0.42)) : box.w;
  const figure = view === "in_out"
    ? <>
        <Stats width={leftW} min={box.h < 100 ? 56 : 90} big={box.h >= 100 || leftW >= 170} items={[
          { label: "In", value: (box.h < 100 ? short : cash)(inc), tone: "pos", title: money(inc) },
          { label: "Out", value: (box.h < 100 ? short : cash)(-out), tone: "neg", title: money(-out) },
        ]} />
        {d.delta != null && <span class="delta" title={`${label} against the previous period`}>Net <span class={signClass(d.delta)}>{short(d.delta, true)}</span> vs previous</span>}
      </>
    : <Head box={{ w: leftW, h: box.h }} label={label} value={d.value} sign delta={d.delta} compact={false} />;
  const stats = view !== "in_out" && box.h >= 115 && (
    <Stats width={leftW} min={52} oneRow={box.h < 150} items={[
      { label: "In", value: short(inc), tone: "pos", title: money(inc) },
      { label: "Out", value: short(-out), tone: "neg", title: money(-out) },
      ...(d.extra.savings_rate != null ? [{ label: "Saved", value: pct(d.extra.savings_rate) }] : []),
    ]} />
  );
  const list = accounts.length > 0 && (
    <Rows dense items={accounts.map((a) => ({ key: a.id, title: a.name, value: whole(a.net, true), tone: signClass(a.net), onClick: () => setTileConfig(hook, { account: a.id }) }))} />
  );
  if (!beside) return <>{figure}{stats}{box.h >= 210 && chart}</>;
  const roomy = box.w >= 540;
  return (
    <div class="tk-split">
      <div style={{ width: leftW, flex: "none" }}>{figure}{stats}{roomy && box.h >= 190 && list && <><span class="label">Actual net by account</span>{list}</>}</div>
      <div class="tk-side" style={{ flex: 1 }}>
        {!roomy && list ? <><span class="label">Actual net by account</span>{list}</> : chart}
      </div>
    </div>
  );
}

export function PeriodSummary({ data: d, box }: BodyProps) {
  const x = d.extra as { income: number; expenses: number; prev_income: number; prev_expenses: number; prev_net: number; prev_label: string; start: string; end: string };
  // "September 2026" → "Sep", "2025" and "Q3" stay, a week's long range becomes "prior".
  const words = String(x.prev_label ?? "").split(" ");
  const head = words.slice(0, words.length > 1 ? -1 : 1).join(" ");
  const prev = /^[A-Za-z]{3,}$/.test(head) ? head.slice(0, 3) : head.length <= 4 ? head : "prior";
  const open = (type: string) => () => { sheetFilter.value = { start: x.start, end: x.end, type }; page.value = "sheets"; };
  const cols = [
    { label: "In", value: x.income, was: x.prev_income, type: "in", tone: "pos" },
    { label: "Out", value: -x.expenses, was: -x.prev_expenses, type: "out", tone: "neg" },
    { label: "Net", value: d.value ?? 0, was: x.prev_net, type: "all", tone: signClass(d.value) },
  ];
  // A bar has no sign, so Net is charted only when neither period is negative.
  const bars = cols.filter((c) => c.label !== "Net" || (c.value >= 0 && !(c.was < 0)));
  if (box.w < 330) {
    return <Rows dense={box.h < 120} two={box.h >= 150} items={cols.map((c) => ({
      key: c.label, title: c.label, sub: prev ? `${whole(c.value - c.was, true)} vs ${prev}` : undefined,
      value: cash(c.value), tone: c.tone, onClick: open(c.type),
    }))} />;
  }
  return (
    <>
      <Stats big width={box.w} min={96} items={cols.map((c) => ({
        label: c.label, value: box.w >= 480 ? cash(c.value) : short(c.value), tone: c.tone, title: money(c.value),
        sub: prev && box.h >= 70 ? `${short(c.value - c.was, true)} vs ${prev}` : undefined, onClick: open(c.type),
      }))} />
      {box.h >= 150 && <>
        <Fill>{(_w, h) => <Bars height={h} colors={["var(--fg)", "var(--line-hover)"]}
          items={bars.map((c) => ({ label: c.label, a: Math.abs(c.value), b: Math.abs(c.was), tip: `${c.label}\nNow ${money(c.value)}\nBefore ${money(c.was)}` }))} />}</Fill>
        {prev && <Foot note={`White is this period, grey is ${prev === "prior" ? "the one before" : prev}`} />}
      </>}
    </>
  );
}

export function Ledger({ data: d, hook, box, config }: BodyProps) {
  const incoming = hook === "incoming_ledger";
  const rows = d.rows ?? [];
  const sort = (config.sort as { k: string; asc: boolean }) ?? { k: "detail", asc: true };
  const sortValue = (r: Row) => sort.k === "detail" ? r.detail : sort.k === "label" ? r.label : sort.k === "paid" ? (r.reference.paid ? 1 : 0) : r.value;
  const sorted = [...rows].sort((x, y) => {
    const a = sortValue(x) ?? "", b = sortValue(y) ?? "";
    return (a < b ? -1 : a > b ? 1 : 0) * (sort.asc ? 1 : -1);
  });
  const live = rows.filter((r) => !r.reference.cancelled);
  const paid = live.filter((r) => r.reference.paid).length;
  const cols: TCol<Row>[] = [
    { key: "detail", label: "Date", width: "48px", sortable: true, render: (r) => shortDate(r.detail) },
    { key: "label", label: "Item", sortable: true, render: (r) => (
      <span class="row" style={{ gap: 6 }} title={r.label}>
        {r.reference.priority ? <span class="dot" style={{ background: "var(--warning)" }} title="Priority" /> : null}
        <span class={`ell cell-item ${r.reference.cancelled ? "struck" : ""}`}>{r.label}</span>
        {box.w >= 560 && r.tags.slice(0, 2).map((t) => <Chip key={t}>{t}</Chip>)}
      </span>) },
    { key: "paid", label: "✓", width: "22px", sortable: true, render: (r) => r.reference.id ? (
      <input class="tick" type="checkbox" aria-label={`Mark ${r.label} paid`} checked={!!r.reference.paid} onClick={(e) => e.stopPropagation()}
        onChange={(e) => run(() => api.post(`/api/items/${r.reference.id}/occurrence`, { action: "paid", date: r.reference.date, paid: (e.target as HTMLInputElement).checked }))} />) : null },
    { key: "value", label: "Amount", width: "96px", money: true, sortable: true, render: (r) => <span class={signClass(r.value)} title={money(r.value)}>{cash(r.value)}</span> },
  ];
  return (
    <>
      <Head box={box} compact={box.h < 260} label={incoming ? "Planned in" : "Planned out"} value={incoming ? d.value : -(d.value ?? 0)} />
      <Table width={box.w} cols={cols} rows={sorted} onRow={(r) => openRef(r.reference, { hook })}
        sort={{ key: sort.k, dir: sort.asc ? "asc" : "desc" }} onSort={(k) => setTileConfig(hook, { sort: { k, asc: sort.k === k ? !sort.asc : true } })} />
      {box.h >= 150 && <Foot note={`${paid} of ${live.length} paid`} action="Add bill" onAction={() => openRef({ kind: "new_item" })} />}
    </>
  );
}

export function WeeklyPL({ data: d, box }: BodyProps) {
  const weeks = (d.extra.weeks ?? []) as { label: string; start: string; income: number; expenses: number; net: number }[];
  if (!weeks.length) return <Blank text={d.note ?? "No weeks in this period."} />;
  const inc = weeks.reduce((s, x) => s + x.income, 0), out = weeks.reduce((s, x) => s + x.expenses, 0);
  return (
    <>
      <Head box={box} compact={box.h < 210} label={`Net · ${plural(weeks.length, "week")}`} value={d.value} sign
        rightWidth={150} right={box.w >= 420 ? <Stats width={160} min={60} items={[{ label: "In", value: short(inc), tone: "pos" }, { label: "Out", value: short(-out), tone: "neg" }]} /> : undefined} />
      <Fill min={50}>{(_w, h) => <Diverging height={h}
        items={weeks.map((x) => ({ label: box.w / weeks.length >= 56 ? shortDate(x.start) : shortDate(x.start).split(" ")[0], up: x.income, down: x.expenses, tip: `${x.label}\nIn ${money(x.income)}\nOut ${money(x.expenses)}\nNet ${money(x.net, { sign: true })}` }))}
        onBar={(i) => setPeriod("week", weeks[i].start)} />}</Fill>
      {box.h >= 230 && <Foot note="Click a week to open it" />}
    </>
  );
}

export function PlanVsActual({ data: d, box }: BodyProps) {
  const x = d.extra;
  const rows = [
    { name: "In", plan: x.plan_in as number, actual: x.actual_in as number, peek: "incoming_ledger" },
    { name: "Out", plan: -x.plan_out, actual: -x.actual_out, peek: "outgoing_ledger" },
    { name: "Net", plan: x.plan_in - x.plan_out, actual: x.actual_in - x.actual_out, peek: "" },
  ];
  type R = (typeof rows)[number];
  const num = (v: number) => <span class={signClass(v)} title={money(v)}>{whole(v)}</span>;
  return (
    <>
      <div style={{ flex: "none" }}>
        <Table width={box.w} rows={rows} onRow={(r) => r.peek && openPop("peek", { hook: r.peek, title: r.name === "In" ? "Incoming ledger" : "Outgoing ledger" })} cols={[
          { key: "name", label: "", render: (r: R) => <span class="cell-item">{r.name}</span> },
          { key: "plan", label: "Plan", width: "68px", money: true, render: (r: R) => num(r.plan) },
          { key: "actual", label: "Actual", width: "68px", money: true, render: (r: R) => num(r.actual) },
          { key: "diff", label: "Diff", width: "68px", money: true, from: 340, render: (r: R) => <span class={signClass(r.actual - r.plan)}>{whole(r.actual - r.plan, true)}</span> },
        ]} />
      </div>
      {box.h >= 210 && <Fill min={60}>{(_w, h) => <Bars height={h} colors={["var(--line-hover)", "var(--fg)"]}
        items={[{ label: "In", a: x.plan_in, b: x.actual_in, tip: `In\nPlan ${money(x.plan_in)}\nActual ${money(x.actual_in)}` }, { label: "Out", a: x.plan_out, b: x.actual_out, tip: `Out\nPlan ${money(x.plan_out)}\nActual ${money(x.actual_out)}` }]} />}</Fill>}
      {box.h >= 150 && <Foot note={`${box.h >= 210 ? "Grey is plan, white is actual · " : ""}${x.settled} of ${x.occurrences} settled`} />}
    </>
  );
}

export function MonthTable({ data: d, box }: BodyProps) {
  const rows = d.rows ?? [];
  const total = (f: (r: Row) => number) => rows.reduce((s, r) => s + (f(r) || 0), 0);
  const signed = (v: number) => <span class={signClass(v)} title={money(v)}>{whole(v)}</span>;
  return (
    <>
      {box.h >= 250 && <Stats big width={box.w} min={90} items={[
        { label: "Plan in", value: short(total((r) => r.reference.income)), tone: "pos" },
        { label: "Plan out", value: short(-total((r) => r.reference.expenses)), tone: "neg" },
        { label: "Plan net", value: short(total((r) => r.value ?? 0), true), tone: signClass(total((r) => r.value ?? 0)) },
      ]} />}
      <Table width={box.w} rows={rows} onRow={(r) => openRef(r.reference)} cols={[
        { key: "label", label: "Month", render: (r: Row) => <span class="cell-item">{r.label}</span> },
        { key: "inc", label: "Plan in", width: "80px", money: true, from: 460, render: (r: Row) => whole(r.reference.income) },
        { key: "out", label: "Plan out", width: "80px", money: true, from: 460, render: (r: Row) => whole(-r.reference.expenses) },
        { key: "net", label: "Plan net", width: "80px", money: true, render: (r: Row) => signed(r.value ?? 0) },
        { key: "act", label: "Actual", width: "80px", money: true, from: 320, render: (r: Row) => signed(r.reference.actual_net) },
      ]} />
      {box.h >= 180 && <Foot note={d.note} />}
    </>
  );
}

export function PredictedIncome({ data: d, box, hook }: BodyProps) {
  const rows = d.rows ?? [];
  const list = box.h >= 100 && rows.length > 0;
  return (
    <>
      <Head box={box} compact={list && box.h < 210} label="Predicted" value={d.value} tone="pos" sub={d.note ?? undefined} />
      {list && <Rows items={rows.map((r, i) => ({ key: i, lead: box.w >= 240 ? shortDate(r.detail) : null, title: r.label, value: cash(r.value), tone: "pos", onClick: () => openRef(r.reference, { hook }) }))} />}
    </>
  );
}

export function SpentGained({ data: d, hook, box }: BodyProps) {
  const spent = hook === "spent";
  const rows = d.rows ?? [];
  const total = d.value ?? 0;
  const list = box.h >= 76 && rows.length > 0;
  return (
    <>
      <Head box={box} compact={box.h < (list ? 210 : 150)} label={spent ? "Spent" : "Gained"} value={spent ? -total : total} tone={spent ? "neg" : "pos"} sub={d.note ?? undefined} />
      {list && <Rows dense={box.h < 120} items={rows.map((r) => ({ key: r.label, title: r.label, value: cash(r.value), bar: total ? (r.value ?? 0) / total : 0, onClick: () => openRef(r.reference, { hook }) }))} />}
      {box.h >= 76 && !rows.length && <Blank text="Nothing in this period." />}
    </>
  );
}

export function Transactions({ data: d, hook, box }: BodyProps) {
  const rows = d.rows ?? [];
  const part = (r: Row, i: number) => r.detail.split(" · ")[i] ?? "";
  return (
    <>
      <Table width={box.w} rows={rows} empty="No transactions in this period." onRow={(r) => openRef(r.reference, { hook })} cols={[
        { key: "date", label: "Date", width: "48px", render: (r: Row) => shortDate(part(r, 0)) },
        { key: "label", label: "Description", render: (r: Row) => <span class="ell cell-item" title={r.label}>{r.label || "(no description)"}</span> },
        { key: "cat", label: "Category", width: "116px", from: 420, render: (r: Row) => <span class="ell sec tk-name" title={part(r, 2)}>{part(r, 2)}</span> },
        { key: "acct", label: "Account", width: "110px", from: 640, render: (r: Row) => <span class="ell sec tk-name" title={part(r, 1)}>{part(r, 1)}</span> },
        { key: "value", label: "Amount", width: "96px", money: true, render: (r: Row) => <span class={signClass(r.value)} title={money(r.value)}>{cash(r.value)}</span> },
      ]} />
      {box.h >= 100 && <Foot note={rows.length < (d.value ?? 0) ? `${rows.length} of ${d.value}` : d.note} action="Open all" onAction={() => (page.value = "sheets")} />}
    </>
  );
}
