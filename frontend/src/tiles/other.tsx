// People, review, assistant (except chat), notes and custom tiles.
import { useEffect, useState } from "preact/hooks";
import { api, type Row } from "../api";
import { LineChart } from "../components/charts";
import { Button, Chip, Markdown } from "../components/ui";
import { money, signClass, plural, symbol } from "../format";
import { askAssistant, boot, openPop, openRef, page, run, setTileConfig } from "../state";
import { NotesEditor } from "../surfaces/Notes";
import { Blank, Fill, Foot, Head, Rows, Table, cash, points, short, viewOf, whole, type BodyProps, type RowItem, type TCol } from "./kit";

// ---- people and shared costs --------------------------------------------------------

export function People({ data: d, hook, box, config }: BodyProps) {
  const rows = d.rows ?? [];
  const roster = viewOf(hook, config) === "roster";
  const settle = (r: Row) => run(() => api.post(`/api/people/${r.reference.id}/settle`), `Settled up with ${r.label}`);
  return (
    <>
      {!roster && <Head box={box} compact={box.h < 220} label="Outstanding" value={d.value} sub={d.note ?? undefined} />}
      <Rows two={box.h >= 150} items={rows.map((r, i) => ({
        key: i, title: r.label, sub: r.detail, value: cash(r.value),
        right: r.value && r.value > 0.004
          ? <Button small onClick={(e) => { e.stopPropagation(); settle(r); }}>{box.w >= 260 ? "Settle up" : "Settle"}</Button>
          : box.w >= 260 ? <Chip kind="pos">settled</Chip> : undefined,
        onClick: () => openRef(r.reference, { hook }),
      }))} />
      {box.h >= 180 && (roster || box.h < 220) && <Foot note={d.note} />}
    </>
  );
}

export function Consumables({ data: d, hook, box, config }: BodyProps) {
  const rows = d.rows ?? [];
  if (!rows.length) return <Blank text="Nothing tracked yet." />;
  const left = (r: Row) => r.detail.match(/^([\d.]+) uses?/)?.[1] ?? "—";
  if (viewOf(hook, config) === "grid") {
    return <Table width={box.w} rows={rows} onRow={(r) => openRef(r.reference)} cols={[
      { key: "label", label: "Name", render: (r: Row) => <span class="ell cell-item" title={r.label}>{r.label}</span> },
      { key: "qty", label: "Uses", width: "36px", money: true, from: 250, render: left },
      { key: "use", label: "Per use", width: "80px", money: true, from: 320, render: (r: Row) => cash(r.reference.per_use) },
      { key: "day", label: "Per day", width: "80px", money: true, from: 420, render: (r: Row) => cash(r.reference.per_day) },
      { key: "yr", label: "Per year", width: "76px", money: true, render: (r: Row) => whole(r.reference.per_year) },
    ] as TCol<Row>[]} />;
  }
  return (
    <>
      <Head box={box} compact={box.h < 220} label="Per year" value={-(d.extra.per_year ?? d.value ?? 0)} tone="neg" />
      <Rows two={box.h >= 150} items={rows.map((r, i) => ({
        key: i, title: r.label, sub: `${money(r.reference.per_use)} a use · ${money(r.reference.per_day)} a day`,
        value: `${whole(r.reference.per_year)}/yr`, onClick: () => openRef(r.reference),
      }))} />
      {box.h >= 180 && <Foot note={d.note} />}
    </>
  );
}

// ---- review -------------------------------------------------------------------------

export function Uncategorised({ data: d, box }: BodyProps) {
  const rows = d.rows ?? [];
  const review = () => openPop("suggestions");
  const list = box.h >= 100 && rows.length > 0;
  return (
    <>
      <Head box={box} compact={list || box.h < 70} label="Uncategorised" value={String(d.value ?? 0)} tone={d.value ? "warn" : ""} onClick={review}
        rightWidth={rows.length ? 90 : 48} right={box.h < 72 ? <button class="link-btn" onClick={review}>{rows.length ? `Review ${plural(rows.length, "rule")}` : "Review"}</button> : undefined} />
      {list && <Rows two={box.h >= 170} items={rows.map((r, i) => ({ key: i, title: r.label, sub: r.detail, value: cash(r.value), onClick: () => openRef(r.reference) }))} />}
      {box.h >= 72 && <Foot note={list ? "Make a rule" : null} action="Review suggestions" onAction={review} />}
    </>
  );
}

export function Pending({ data: d, box }: BodyProps) {
  const rows = d.rows ?? [];
  const more = (d.value ?? 0) - rows.length;
  return (
    <>
      <Head box={box} compact={box.h < 230} label="Waiting" value={String(d.value ?? 0)} tone="warn"
        sub={`${d.extra.suggested ?? 0} with a suggestion`} />
      {rows.length
        ? <Rows two={box.h >= 120} items={rows.map((r, i) => ({ key: i, title: r.label || "(no description)", sub: r.detail, value: cash(r.value), tone: signClass(r.value), onClick: () => openRef(r.reference) }))} />
        : <Blank text="Nothing is waiting." />}
      {box.h >= 100 && <Foot note={more > 0 ? `+${more} more` : null} action="Open Pending" onAction={() => (page.value = "pending")} />}
    </>
  );
}

export function Rules({ data: d, box }: BodyProps) {
  const rows = d.rows ?? [];
  const part = (r: Row, i: number) => r.detail.split(" · ")[i] ?? "";
  return (
    <>
      <Head box={box} compact={box.h < 270} label="Active rules" value={String(Math.round(d.value ?? 0))} />
      <Table width={box.w} rows={rows} empty="No rules yet. Accept a suggestion to make one." onRow={(r) => openRef(r.reference)} cols={[
        { key: "label", label: "Pattern", render: (r: Row) => <span class="ell cell-item" title={r.label}>{r.label}{r.detail.endsWith("· off") ? " (off)" : ""}</span> },
        { key: "cat", label: "Category", width: "96px", render: (r: Row) => <span class="ell sec tk-name" title={part(r, 0)}>{part(r, 0)}</span> },
        { key: "type", label: "Match", width: "76px", from: 380, render: (r: Row) => <span class="sec">{part(r, 1).replace("_", " ")}</span> },
        { key: "hits", label: "Hits", width: "48px", from: 460, render: (r: Row) => <span class="sec">{part(r, 2).replace(/ hits?/, "")}</span> },
      ]} />
      {box.h >= 180 && <Foot note={d.note} />}
    </>
  );
}

// ---- assistant ----------------------------------------------------------------------

/** The four assistant list tiles: facts, one action that sends them to the assistant. */
function Advice({ data: d, box, items, verb, ctx, empty }: BodyProps & { items: RowItem[]; verb: string; ctx?: string; empty: string }) {
  const ask = () => askAssistant(`${verb}\n\n${(d.rows ?? []).map((r) => `- ${r.label}: ${money(r.value)} ${r.detail}`).join("\n")}`, ctx);
  if (!items.length) return <Blank text={d.note || empty} />;
  return (
    <>
      <Rows two={box.h >= 120} dense={box.h < 90} items={items} />
      <Foot note={d.note} action={verb} onAction={ask} />
    </>
  );
}

export function Insight(p: BodyProps) {
  const items = (p.data.rows ?? []).map((r, i) => ({
    key: i, title: r.label, sub: r.detail, value: r.value === null ? undefined : cash(r.value, true),
    tone: r.sign > 0 ? "pos" : r.sign < 0 ? "neg" : "", onClick: () => openRef(r.reference, { hook: p.hook }),
  }));
  return <Advice {...p} items={items} verb="Explain" empty="Nothing stands out yet." />;
}

export function Anomalies(p: BodyProps) {
  const items = (p.data.rows ?? []).map((r, i) => ({ key: i, title: r.label, sub: r.detail, value: cash(r.value), tone: "neg", onClick: () => openRef(r.reference, { hook: p.hook }) }));
  return <Advice {...p} items={items} verb="Explain" empty="Nothing unusual this period." />;
}

export function GoalCoach(p: BodyProps) {
  const items = (p.data.rows ?? []).map((r, i) => ({ key: i, title: r.label, sub: r.detail, value: short(r.value), onClick: () => openRef(r.reference, { hook: p.hook }) }));
  return <Advice {...p} items={items} verb="Coach me" empty="No goals yet." />;
}

export function RenewalAdvisor({ data: d, hook, box }: BodyProps) {
  const rows = d.rows ?? [];
  if (!rows.length) return <Blank text={d.note || "Nothing due in the next 60 days."} />;
  const ask = () => askAssistant(`Advise\n\n${rows.map((r) => `- ${r.label}: ${money(r.value)} ${r.detail}`).join("\n")}`);
  return (
    <>
      <Head box={box} compact={box.h < 230} label="Next 60 days" value={-(d.value ?? 0)} tone="neg" sub={d.note ?? undefined} />
      <Rows two={box.h >= 150} items={rows.map((r, i) => ({ key: i, title: r.label, sub: r.detail, value: cash(-(r.value ?? 0)), tone: "neg", onClick: () => openRef(r.reference, { hook }) }))} />
      <Foot note={box.h < 230 ? d.note : null} action="Advise" onAction={ask} />
    </>
  );
}

export function AskCanvas({ data: d, box }: BodyProps) {
  const ctx = `Tiles in view: ${(d.extra.peers ?? []).join(", ")}`;
  return (
    <>
      <Rows dense={box.h < 110} items={(d.rows ?? []).map((r) => ({ key: r.label, title: r.label, right: <span class="muted">→</span>, onClick: () => askAssistant(String(r.reference.prompt), ctx) }))} />
      {box.h >= 150 && <Foot note={d.note} />}
    </>
  );
}

export function TileBuilder({ data: d, hook, box }: BodyProps) {
  const rows = d.rows ?? [];
  const build = () => askAssistant("Build me a custom tile. Ask what metric I want, write the query, validate it and save it with create_custom_tile.");
  if (!rows.length) return <Blank text="Describe a metric and the assistant builds a tile for it." action="Build a tile" onAction={build} />;
  return (
    <>
      <Rows two={box.h >= 120} items={rows.map((r, i) => ({ key: i, title: r.label, sub: r.detail, onClick: () => openRef(r.reference, { hook }) }))} />
      <Foot note={d.note} action="Build a tile" onAction={build} />
    </>
  );
}

// ---- notes and system ---------------------------------------------------------------

export function Notepad() {
  return <NotesEditor compact version={boot.value?.version} />;
}

export function TextTile({ config, hook, box }: BodyProps) {
  const text: string = config.text ?? "";
  const [edit, setEdit] = useState(false);
  const [draft, setDraft] = useState(text);
  useEffect(() => setDraft(text), [text]);
  if (edit) {
    const save = () => { setEdit(false); setTileConfig(hook, { text: draft }); };
    return <textarea class="txt tk-edit" autoFocus value={draft} aria-label="Text" onInput={(e) => setDraft((e.target as HTMLTextAreaElement).value)}
      onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); save(); } if (e.key === "Escape") { e.stopPropagation(); setDraft(text); setEdit(false); } }} onBlur={save} />;
  }
  return (
    <>
      <div class="tk-scroll" style={{ cursor: "text" }} tabIndex={0} title="Double-click to edit" onDblClick={() => setEdit(true)} onKeyDown={(e) => e.key === "Enter" && setEdit(true)}>
        {text ? <Markdown text={text} /> : <button class="link-btn" onClick={() => setEdit(true)}>Write a note</button>}
      </div>
      {box.h >= 100 && <Foot note="Markdown" action="Edit" onAction={() => setEdit(true)} />}
    </>
  );
}

export function ImportHistory({ data: d, box }: BodyProps) {
  const rows = d.rows ?? [];
  // source · account · n new · n duplicate [· status]; the account is empty for some sources.
  const num = (r: Row, word: string) => r.detail.match(new RegExp(`(\\d+) ${word}`))?.[1] ?? "0";
  return (
    <>
      <Table width={box.w} rows={rows} empty="No imports yet." onRow={(r) => openRef(r.reference)} cols={[
        { key: "label", label: "File", render: (r: Row) => <span class="ell cell-item" title={`${r.label} · ${r.detail}`}>{r.label}</span> },
        { key: "src", label: "Source", width: "64px", from: 420, render: (r: Row) => <span class="ell sec">{r.detail.split(" · ")[0]}</span> },
        { key: "new", label: "New", width: "40px", money: true, render: (r: Row) => r.detail.endsWith("· error") ? <span class="neg" title="Import failed">fail</span> : num(r, "new") },
        { key: "dup", label: "Dup", width: "40px", money: true, from: 340, render: (r: Row) => num(r, "duplicate") },
      ]} />
      {box.h >= 100 && <Foot note={d.note} action="Import a file" onAction={() => openPop("import", { tab: "file" })} />}
    </>
  );
}

const ACTORS: Record<string, string> = { user: "You", ai: "AI", mcp: "MCP" };

export function AuditLog({ data: d, box }: BodyProps) {
  const rows = d.rows ?? [];
  const [actor, setActor] = useState("");
  const shown = rows.filter((r) => !actor || r.reference.actor === actor);
  const actors = [...new Set(rows.map((r) => r.reference.actor as string))].filter(Boolean);
  return (
    <>
      <div class="tk-chips">{["", ...actors].map((a) => <button key={a} class={`chip ${actor === a ? "ai" : ""}`} aria-pressed={actor === a} onClick={() => setActor(a)}>{a ? ACTORS[a] ?? a : "All"}</button>)}</div>
      <Table width={box.w} rows={shown} empty="No changes logged yet." onRow={(r) => openRef(r.reference)} cols={[
        { key: "label", label: "Action", render: (r: Row) => <span class="ell cell-item" title={`${r.label} · ${r.detail}`}>{r.label}</span> },
        { key: "who", label: "Who", width: "44px", render: (r: Row) => <span class="sec">{ACTORS[r.reference.actor as string] ?? r.reference.actor}</span> },
        { key: "target", label: "Target", width: "minmax(0, 1fr)", from: 380, render: (r: Row) => <span class="ell sec tk-name" title={String(r.reference.target ?? "")}>{r.reference.target}</span> },
      ]} />
      {box.h >= 250 && <Foot note={`${plural(shown.length, "change")} shown`} />}
    </>
  );
}

/** A custom tile: its three kinds map onto the ordinary tile grammar. Also the fallback. */
export function Custom({ data: d, box }: BodyProps) {
  // A custom tile is money only when its unit says so; a count must not read as dollars.
  const unit: string | undefined = d.extra?.unit;
  const isMoney = unit === undefined || [symbol(), boot.value?.settings.currency, "money"].some((u) => u && u.toLowerCase() === unit.trim().toLowerCase());
  const figure = (v: number) => (isMoney ? cash(v) : v.toLocaleString("en-AU", { maximumFractionDigits: 2 }));
  if (d.rows && d.rows.length) {
    return (
      <>
        <Rows two={box.h >= 150} items={d.rows.map((r, i) => ({ key: i, title: r.label, sub: r.detail, value: r.value === null ? undefined : figure(r.value) }))} />
        {box.h >= 150 && d.note && <Foot note={d.note} />}
      </>
    );
  }
  if (d.has_series) {
    return (
      <>
        <Fill>{(w, h) => <LineChart height={h} axis={w >= 260 && h >= 90} points={points(d)} />}</Fill>
        {box.h >= 150 && d.note && <Foot note={d.note} />}
      </>
    );
  }
  if (d.value === null) return <Blank text={d.note ?? "No data"} />;
  return <Head box={box} label={d.note || "Value"} value={isMoney ? d.value : figure(d.value)} tone={signClass(d.value)} compact={box.h < 70} />;
}
