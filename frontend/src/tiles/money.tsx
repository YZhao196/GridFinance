// Spending, insight and savings tiles.
import type { Row } from "../api";
import { Bars, Donut, Legend, LineChart, Spark, Stack, SERIES } from "../components/charts";
import { Banner } from "../components/ui";
import { longDate, money, monthLabel, pct, shortDate, signClass, plural, EM } from "../format";
import { boot, openRef, selections, setSelection, page, sheetFilter } from "../state";
import { Blank, Fill, Foot, Head, Rows, Stats, Table, cash, points, short, viewOf, whole, type BodyProps, type TCol } from "./kit";

type Slice = { label: string; value: number };
const openCategory = (l: string) => openRef({ kind: "category", category: l });
const share = (v: number, total: number) => (total ? `${Math.round((v / total) * 100)}%` : "");

export function DailySpend({ data: d, box }: BodyProps) {
  const s = d.series ?? [];
  if (!s.length) return <Blank text={d.note ?? "No spending in this period."} />;
  const spent = s.filter((p) => p[1] > 0).length;
  // Days still to come are not part of the average.
  const elapsed = s.filter((p) => p[0] <= (boot.value?.today ?? "9999")).length || s.length;
  const average = (d.value ?? 0) / elapsed;
  return (
    <>
      <Head box={box} compact={box.h < 210} label="Spent" value={-(d.value ?? 0)} tone="neg"
        rightWidth={170} right={box.w >= 520 ? <Stats width={190} min={70} items={[
          { label: "Avg day", value: short(average), title: money(average) },
          { label: "Peak", value: short(d.extra.peak), title: money(d.extra.peak), tone: "warn" },
        ]} /> : undefined} />
      <Fill>{(_w, h) => <Bars height={h} peak={d.extra.peak} colors={["var(--series-1)"]}
        items={s.map((p) => ({ label: String(Number(p[0].slice(8))), a: p[1], tip: `${longDate(p[0])}\n${money(p[1])}` }))}
        onBar={(i) => { sheetFilter.value = { start: s[i][0], end: s[i][0] }; page.value = "sheets"; }} />}</Fill>
      {box.h >= 230 && <Foot note={`${plural(spent, "day")} with spending`} />}
    </>
  );
}

/** Names the biggest slice where a full legend does not fit, so the chart is never unlabelled. */
const Biggest = ({ slices }: { slices: Slice[] }) => {
  const total = slices.reduce((s, x) => s + x.value, 0) || 1;
  const top = slices.reduce((a, b) => (b.value > a.value ? b : a));
  return <Foot note={`Most on ${top.label}, ${share(top.value, total)}`} />;
};

export function CategoryDonut({ data: d, box }: BodyProps) {
  const slices = (d.extra.slices ?? []) as Slice[];
  if (!slices.length) return <Blank text={d.note ?? "No spending in this period."} />;
  const sel = d.extra.selected as string;
  const beside = box.w >= 330;
  const foot = box.h >= 220;
  const room = box.h - (foot || !beside ? 26 : 0);
  // The ring's centre names the period, which the tile header does not.
  const month = /^([A-Z][a-z]+) \d{4}$/.exec(d.note ?? "")?.[1];
  const period = month ? month.slice(0, 3) : d.note === "recurring plan" ? "Plan" : "Spent";
  const donut = (size: number) => (
    <Donut slices={slices} selected={sel} size={size} center={size >= 96 ? { top: period, value: short(d.value) } : undefined} onSelect={openCategory} />
  );
  return (
    <>
      {beside ? (
        <div class="tk-split" style={{ alignItems: "center" }}>
          <div style={{ flex: "none" }}>{donut(Math.min(220, room, Math.round(box.w * 0.36)))}</div>
          <div class="tk-scroll" style={{ flex: 1, maxHeight: room }}><Legend slices={slices} selected={sel} onSelect={openCategory} /></div>
        </div>
      ) : (
        <div style={{ flex: 1, minHeight: 0, display: "flex", alignItems: "center", justifyContent: "center" }}>{donut(Math.min(room, box.w, 220))}</div>
      )}
      {!beside ? <Biggest slices={slices} /> : foot && <Foot note={d.note} />}
    </>
  );
}

export function Composition({ data: d, box }: BodyProps) {
  const slices = (d.extra.slices ?? []) as Slice[];
  if (!slices.length) return <Blank text={d.note ?? "No spending in this period."} />;
  const two = box.w >= 560;
  const half = Math.ceil(slices.length / 2);
  return (
    <>
      <Head box={box} compact={box.h < 190} label={box.h < 190 ? d.note ?? "Spent" : "Spent"} value={-(d.value ?? 0)} tone="neg" sub={d.note ?? undefined} />
      <div style={{ flex: "none" }}><Stack slices={slices} onSelect={openCategory} /></div>
      {box.h < 110 ? <Biggest slices={slices} /> : (
        <div class="tk-scroll">
          {two ? (
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", columnGap: 24, alignItems: "start" }}>
              <Legend slices={slices.slice(0, half)} total={d.value ?? 0} onSelect={openCategory} />
              <Legend slices={slices.slice(half)} total={d.value ?? 0} offset={half} onSelect={openCategory} />
            </div>
          ) : <Legend slices={slices} onSelect={openCategory} />}
        </div>
      )}
    </>
  );
}

export function SpendByTag({ data: d, box }: BodyProps) {
  const slices = (d.extra.slices ?? []) as Slice[];
  if (!slices.length) return <Blank text={d.note ?? "No tagged spending."} />;
  const total = d.value ?? 0;
  const max = Math.max(...slices.map((s) => s.value), 1);
  return (
    <>
      <Rows two={box.h >= 170} items={slices.map((s) => ({
        key: s.label, title: s.label, sub: `${share(s.value, total)} of tagged spend`, value: cash(s.value), bar: s.value / max,
        onClick: () => { sheetFilter.value = { tag: s.label }; page.value = "sheets"; },
      }))} />
      {box.h >= 180 && <Foot note={d.note} />}
    </>
  );
}

export function TopMerchants({ data: d, box }: BodyProps) {
  const rows = d.rows ?? [];
  if (!rows.length) return <Blank text={d.note ?? "No merchants in this period."} />;
  const max = Math.max(1, ...rows.map((r) => r.value ?? 0));
  return (
    <>
      <Rows two={box.h >= 170} items={rows.map((r, i) => {
        const visits = plural(Number(r.detail.replace("×", "")), "visit");
        const count = r.detail.replace("×", "");
        return {
          key: r.label, lead: box.w >= 250 ? i + 1 : null, title: r.label, sub: visits,
          // One line keeps the count beside the amount, so the name is not squeezed.
          value: cash(r.value), pre: box.h < 170 && box.w >= 250 ? `${count}×` : undefined,
          bar: (r.value ?? 0) / max, onClick: () => openRef(r.reference),
        };
      })} />
      {box.h >= 200 && <Foot note={d.note} />}
    </>
  );
}

// ---- insights -----------------------------------------------------------------------

export function MetricStrip({ data: d, box }: BodyProps) {
  const metrics = (d.extra.metrics ?? []) as { key: string; label: string; value: number; series: [string, number][] }[];
  const cols = box.w >= 430 ? 4 : 2;
  const spark = box.h >= (cols === 4 ? 72 : 150);
  return (
    <>
      <Stats big width={box.w} min={cols === 4 ? 90 : Math.floor(box.w / 2) - 14} items={metrics.map((m, i) => ({
        label: m.label,
        value: m.key === "rate" ? pct(m.value) : short(m.value),
        title: m.key === "rate" ? pct(m.value, 1) : money(m.value),
        tone: m.key === "income" ? "pos" : m.key === "net" ? signClass(m.value) : "",
        extra: spark && m.series.length > 1 ? <Spark points={m.series.map((p) => p[1])} height={cols === 4 ? Math.min(90, Math.max(28, box.h - 70)) : 28} color={SERIES[i]} /> : undefined,
      }))} />
      {box.h >= 170 && <Foot note={d.note} />}
    </>
  );
}

/** Record months and Savings record share a shape: four named facts. */
export function Records({ data: d, box }: BodyProps) {
  const recs = (d.extra.records ?? []) as { key: string; label: string; value: number | null; when: string; sign?: number | null; count?: boolean }[];
  if (!recs.length) return <Blank text={d.note ?? "No months recorded yet."} />;
  const cols = box.w >= 500 ? 4 : 2;
  const when = box.h >= (cols === 4 ? 52 : 120);
  const signed = (k: string) => k === "best" || k === "worst" || k === "growth";
  return (
    <>
      <Stats big width={box.w} min={cols === 4 ? 108 : Math.floor(box.w / 2) - 14} items={recs.map((r) => ({
        label: r.label,
        value: r.value === null ? EM : r.count ? String(r.value) : short(r.value, signed(r.key)),
        title: `${r.label}: ${r.value === null ? EM : r.count ? r.value : money(r.value)} ${r.when}`,
        tone: r.count || r.value === null ? "" : signClass(r.sign ?? r.value),
        sub: when ? r.when : undefined,
      }))} />
      {box.h >= 180 && <Foot note={d.note} />}
    </>
  );
}

export function PLTrend({ data: d, box }: BodyProps) {
  if (!d.has_series) return <><Head box={box} label="Net" value={d.value} sign /><Blank text="A trend needs two months." /></>;
  const pts = (d.extra.points ?? []) as { date: string; label: string; net: number }[];
  const chosen = selections.value["category_donut"]?.["anchor"] as string | undefined;
  const best = pts.reduce((a, b) => (b.net > a.net ? b : a), pts[0]);
  const worst = pts.reduce((a, b) => (b.net < a.net ? b : a), pts[0]);
  const pick = (i: number) => {
    const same = chosen === pts[i].date;
    for (const h of ["category_donut", "spending_composition"]) setSelection(h, same ? null : { anchor: pts[i].date });
  };
  return (
    <>
      <Head box={box} compact={box.h < 210} label={`Net · ${plural(pts.length, "month")}`} value={d.value} sign
        rightWidth={200} right={box.w >= 560 ? <Stats width={200} min={70} items={[
          { label: `Best · ${monthLabel(best.date)}`, value: short(best.net, true), tone: signClass(best.net) },
          { label: `Worst · ${monthLabel(worst.date)}`, value: short(worst.net, true), tone: signClass(worst.net) },
        ]} /> : undefined} />
      <Fill min={50}>{(w, h) => <LineChart height={h} axis={w >= 260 && h >= 90} points={points(d, pts.map((p) => monthLabel(p.date)))}
        selected={pts.findIndex((p) => p.date === chosen)} onPoint={pick} />}</Fill>
      {box.h >= 230 && <Foot note={chosen ? "Filtering the spending tiles" : "Click a month to filter the spending tiles"}
        action={chosen ? "Clear" : undefined} onAction={() => { setSelection("category_donut", null); setSelection("spending_composition", null); }} />}
    </>
  );
}

// ---- savings and net worth ----------------------------------------------------------

export function Goals({ data: d, hook, box, config }: BodyProps) {
  const rows = d.rows ?? [];
  if (!rows.length) return <Blank text={d.note ?? "No goals yet."} />;
  const eta = (r: Row) => r.reference.complete ? "Complete" : r.reference.eta ? `${monthLabel(r.reference.eta)} ${String(r.reference.eta).slice(0, 4)}` : r.reference.months > 1200 ? "100+ yrs" : EM;
  if (viewOf(hook, config) === "rows") {
    return <Table width={box.w} rows={rows} onRow={(r) => openRef(r.reference)} cols={[
      { key: "label", label: "Goal", render: (r: Row) => <span class="ell cell-item" title={r.label}>{r.label}</span> },
      { key: "saved", label: "Saved", width: "56px", money: true, render: (r: Row) => short(r.value) },
      { key: "target", label: "Target", width: "56px", money: true, from: 250, render: (r: Row) => short(r.reference.target) },
      { key: "eta", label: "By", width: "68px", from: 400, render: eta },
    ] as TCol<Row>[]} />;
  }
  const pctDone = d.extra.progress as number;
  return (
    <>
      {box.h >= 180 && <Head box={box} label={`Saved of ${short(d.extra.target)}`} value={d.value} sub={`${pct(pctDone)} · ${d.note}`} />}
      <Rows two={box.h >= 130} items={rows.map((r) => ({
        key: r.label, title: r.label, sub: `${pct(r.reference.progress)} · ${eta(r)}`,
        // One line has no room for a second, so the percent and date join the amounts.
        mid: box.h < 130 && box.w >= 380 ? <span class="label">{eta(r)}</span> : undefined,
        value: `${box.h < 130 && box.w >= 250 ? `${pct(r.reference.progress)} · ` : ""}${short(r.value)} / ${short(r.reference.target)}`, tone: "sec",
        bar: r.reference.progress ?? 0, barTone: r.reference.complete ? "pos" : "", onClick: () => openRef(r.reference),
      }))} />
    </>
  );
}

export function Cumulative({ data: d, box }: BodyProps) {
  const labels = (d.extra.labels ?? []) as string[];
  return (
    <>
      <Head box={box} compact={box.h < 210} label="Saved" value={d.value} sub={d.note ?? undefined} />
      <Fill>{(w, h) => d.has_series ? <LineChart height={h} axis={w >= 260 && h >= 90} points={points(d, labels.map((l) => l.slice(0, 3)))} /> : <Blank text="A trend needs two months." />}</Fill>
    </>
  );
}

export function NetWorth({ data: d, box }: BodyProps) {
  const foreign = (d.extra.foreign ?? []) as unknown[];
  const chart = d.has_series && box.h >= 130;
  const left = foreign.length ? `${plural(foreign.length, "foreign account")} excluded` : d.note;
  return (
    <>
      <Head box={box} compact={box.h < 64} label="Net worth" value={d.value}
        sub={d.delta !== null ? `${short(d.delta, true)} since ${d.series?.[0] ? longDate(d.series[0][0]) : "the first reading"}` : undefined} />
      {chart ? <Fill>{(w, h) => <LineChart height={h} axis={w >= 260 && h >= 90} points={points(d)} />}</Fill>
        : box.h >= 130 ? <Blank text="History appears after a second balance reading." /> : null}
      {box.h >= 200 && <Foot note={left} />}
    </>
  );
}

export function Forecast({ data: d, box }: BodyProps) {
  const pts = (d.extra.points ?? []) as { label: string; balance: number; low: number; high: number }[];
  if (pts.length < 2) return <><Head box={box} label="Forecast" value={d.value} /><Blank text="A forecast needs two months ahead." /></>;
  const neg = pts.findIndex((p) => p.balance < 0);
  return (
    <>
      <Head box={box} compact={box.h < 230} label={`Balance in ${pts[pts.length - 1].label.split(" ")[0].slice(0, 3)}`} value={d.value}
        rightWidth={220} right={box.w >= 540 ? <Stats width={220} min={64} items={[
          { label: "Now", value: short(d.extra.opening), title: money(d.extra.opening) },
          { label: "Range low", value: short(d.extra.low), title: money(d.extra.low), tone: signClass(d.extra.low) },
          { label: "Range high", value: short(d.extra.high), title: money(d.extra.high) },
        ]} /> : undefined} />
      <Fill min={50}>{(w, h) => <LineChart height={h} axis={w >= 260 && h >= 90}
        points={pts.map((p) => ({ label: p.label.split(" ")[0].slice(0, 3), value: p.balance }))} band={pts.map((p) => ({ lo: p.low, hi: p.high }))}
        marker={neg >= 0 ? { index: neg, label: "Below zero" } : undefined} />}</Fill>
      {d.extra.first_negative
        ? (box.h >= 250 ? <div style={{ flex: "none" }}><Banner kind="warn">The balance first goes negative in {String(d.extra.first_negative)}.</Banner></div>
          : <Foot tone="neg" note={`Below zero from ${String(d.extra.first_negative)}`} />)
        : box.h >= 250 ? <Foot note="Shaded area is the likely range" /> : null}
    </>
  );
}

export function Accounts({ data: d, box }: BodyProps) {
  const rows = d.rows ?? [];
  return (
    <>
      <Head box={box} compact={box.h < 220} label="Net worth" value={d.value} sub={d.note ?? undefined} />
      {rows.length
        ? <Rows two={box.h >= 150} items={rows.map((r, i) => ({
            key: i, title: r.label, sub: r.detail.replace(/as of (\d{4}-\d{2}-\d{2})/, (_, x) => `as of ${shortDate(x)}`),
            // A foreign balance is not dollars and is not in the total (§22).
            ...(r.reference.foreign
              ? { pre: "not in total", value: `${r.reference.currency} ${(r.value ?? 0).toLocaleString("en-AU", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` }
              : { value: cash(r.value), tone: signClass(r.value) }),
            onClick: () => openRef(r.reference),
          }))} />
        : <Blank text="No accounts yet." />}
      {box.h >= 180 && box.h < 220 && <Foot note={d.note} />}
    </>
  );
}
