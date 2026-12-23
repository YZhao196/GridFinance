// The reference editors (§6.5): one surface per `reference.kind`, and no second path to any of them.
import { useEffect, useRef, useState } from "preact/hooks";
import { api, type Ref, type WidgetData } from "../api";
import { Banner, Busy, Button, Check, CategoryPicker, Chip, Empty, Field, Popout, PopBody, Select, Toggle, ask } from "../components/ui";
import { longDate, money, pct, plural, signClass, shortDate } from "../format";
import { boot, closePop, errorText, openPop, openRef, page, refresh, requestClose, run, sheetFilter, toast, type Pop } from "../state";
import { TileBody } from "../tiles/bodies";
import { ReviewEditor } from "./Pending";

type FT = "text" | "num" | "date" | "bool" | "select" | "tags" | "area" | "ro";
interface F { k: string; label: string; t: FT; opts?: { id: string; label: string }[]; help?: string; get?: (d: any) => any; set?: (d: any, v: any) => any }

const opt = (xs: string[]) => xs.map((x) => ({ id: x, label: x || "None" }));

function FieldRow({ f, d, set }: { f: F; d: any; set: (v: any) => void }) {
  const raw = f.get ? f.get(d) : d[f.k];
  const common = { "aria-label": f.label } as any;
  let control;
  switch (f.t) {
    case "ro": control = <div class="sec" style={{ minHeight: 32, display: "flex", alignItems: "center" }}>{raw === null || raw === undefined || raw === "" ? "—" : String(raw)}</div>; break;
    case "bool": return <Toggle checked={!!raw} label={f.label} onChange={set} />;
    case "num": control = <input {...common} class="inp mono" type="number" step="0.01" value={raw ?? ""} onInput={(e) => set((e.target as HTMLInputElement).value === "" ? null : Number((e.target as HTMLInputElement).value))} />; break;
    case "date": control = <input {...common} class="inp" type="date" value={raw ?? ""} onInput={(e) => set((e.target as HTMLInputElement).value || null)} />; break;
    case "select": control = <Select label={f.label} value={String(raw ?? "")} options={f.opts ?? []} onChange={set} />; break;
    case "tags": control = <input {...common} class="inp" value={(raw ?? []).join(", ")} placeholder="Comma separated" onInput={(e) => set((e.target as HTMLInputElement).value.split(",").map((s) => s.trim()).filter(Boolean))} />; break;
    case "area": control = <textarea {...common} class="txt" rows={3} value={raw ?? ""} onInput={(e) => set((e.target as HTMLTextAreaElement).value)} />; break;
    default: control = <input {...common} class="inp" value={raw ?? ""} onInput={(e) => set((e.target as HTMLInputElement).value)} />;
  }
  return <Field label={f.label} help={f.help}>{control}</Field>;
}

/** Load one entity, edit a draft, save or delete through the store. */
function EntityForm({ table, id, fields, top, onChange, deletable = true, noun, extra }: {
  table: string; id: string; fields: F[]; top?: (d: any, reload: () => void) => any; onChange?: () => void; deletable?: boolean; noun: string; extra?: (d: any, set: (k: string, v: any) => void) => any;
}) {
  const [d, setD] = useState<any>(null);
  const orig = useRef<any>(null); // the entity as loaded: what Undo puts back
  const [err, setErr] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const load = () => api.get(`/api/e/${table}/${id}`).then((x) => { orig.current = x; setD(x); }).catch((e) => setErr(errorText(e)));
  useEffect(() => { load(); }, [table, id]);
  if (err && !d) return <PopBody><Banner kind="err">{err}</Banner></PopBody>;
  if (!d) return <PopBody><Busy>Loading</Busy></PopBody>;
  const set = (k: string, v: any) => setD((x: any) => ({ ...x, [k]: v }));
  const save = async () => {
    setSaving(true); setErr(null);
    try {
      const before = orig.current;
      await api.put(`/api/e/${table}/${id}`, d); orig.current = d; await refresh();
      toast("Saved", async () => { try { await api.put(`/api/e/${table}/${id}`, before); await refresh(); toast("Change undone"); } catch (e) { toast(errorText(e), undefined, true); } });
      onChange?.();
    }
    catch (e) { setErr(errorText(e)); }
    finally { setSaving(false); }
  };
  const del = () => ask(`Delete this ${noun}?`, `"${d.name ?? d.title ?? d.match ?? d.description ?? id}" will be deleted. This cannot be undone, but the store keeps a revision first.`, `Delete ${noun}`, async () => {
    try {
      const before = orig.current ?? d;
      await api.del(`/api/e/${table}/${id}`); await refresh();
      toast(`${noun[0].toUpperCase()}${noun.slice(1)} deleted`, async () => { try { await api.post(`/api/e/${table}`, before); await refresh(); toast(`${noun[0].toUpperCase()}${noun.slice(1)} restored`); } catch (e) { toast(errorText(e), undefined, true); } });
      onChange?.();
    }
    catch (e) { setErr(errorText(e)); }
  }, true);
  return (
    <>
      <PopBody>
        {JSON.stringify(d) !== JSON.stringify(orig.current) && <span hidden data-dirty />}
        {top?.(d, load)}
        {err && <Banner kind="err">{err}</Banner>}
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
          {fields.map((f) => (
            <div key={f.k} style={{ gridColumn: f.t === "area" || f.t === "tags" || f.t === "bool" ? "1 / -1" : undefined }}>
              <FieldRow f={f} d={d} set={(v) => (f.set ? setD(f.set(d, v)) : set(f.k, v))} />
            </div>
          ))}
        </div>
        {extra?.(d, set)}
      </PopBody>
      <div class="pop-foot">{deletable && <Button kind="ghost" onClick={del}>Delete</Button>}<span class="spacer" /><Button kind="primary" onClick={save} disabled={saving}>{saving ? "Saving" : "Save"}</Button></div>
    </>
  );
}

// ---- per-kind surfaces --------------------------------------------------------------------------------------

const cats = () => (boot.value?.categories.names ?? []).map((n) => ({ id: n, label: n }));
const accountsOpts = () => [{ id: "", label: "None" }, ...(boot.value?.accounts ?? []).map((a) => ({ id: a.id, label: a.name }))];

const RECURRENCE = [
  { id: "", label: "Does not repeat" }, { id: "FREQ=WEEKLY", label: "Weekly" }, { id: "FREQ=WEEKLY;INTERVAL=2", label: "Fortnightly" },
  { id: "FREQ=MONTHLY", label: "Monthly" }, { id: "FREQ=MONTHLY;INTERVAL=3", label: "Quarterly" }, { id: "FREQ=YEARLY", label: "Yearly" },
];

function Occurrence({ item, date, reload }: { item: any; date: string; reload: () => void }) {
  const over = item.overrides?.[date] ?? {};
  const paid = (item.paid ?? []).includes(date);
  const cancelled = (item.cancelled ?? []).includes(date);
  const act = (body: any, msg?: string) => run(() => api.post(`/api/items/${item.id}/occurrence`, { date, ...body }), msg).then(reload);
  const members: string[] = item.shared?.members ?? [];
  const sharesPaid: string[] = item.shares_paid?.[date] ?? [];
  const [amount, setAmount] = useState(String(over.amount ?? ""));
  return (
    <div class="card">
      <div class="row"><b>Occurrence on {longDate(date)}</b><span class="grow" />{paid && <Chip kind="pos">paid</Chip>}{cancelled && <Chip kind="neg">cancelled</Chip>}</div>
      <div class="row" style={{ flexWrap: "wrap", gap: 16 }}>
        <Toggle label="Paid" checked={paid} onChange={(v) => act({ action: "paid", paid: v })} />
        <Toggle label="Cancelled" checked={cancelled} onChange={(v) => act({ action: v ? "cancel" : "uncancel" })} />
      </div>
      <div class="row">
        <Field label="Amount for this date only" class="grow"><input class="inp mono" type="number" step="0.01" data-dirty={amount !== String(over.amount ?? "") || undefined} placeholder={String(item.amount)} value={amount} onInput={(e) => setAmount((e.target as HTMLInputElement).value)} /></Field>
        <Button small onClick={() => amount !== "" && act({ action: "override", field: "amount", value: Number(amount) }, "Override saved")}>Set</Button>
        {over.amount !== undefined && <Button small kind="ghost" onClick={() => { setAmount(""); act({ action: "clear_override", field: "amount" }); }}>Clear</Button>}
      </div>
      {members.length > 0 && (
        <div class="col" style={{ gap: 2 }}><span class="label">Shares</span>
          {members.map((p) => <Check key={p} label={`${boot.value ? personLabel(p) : p} has paid`} checked={sharesPaid.includes(p)} onChange={(v) => act({ action: "share_paid", person: p, paid: v })} />)}
        </div>
      )}
    </div>
  );
}
const people = new Map<string, string>();
const personLabel = (id: string) => people.get(id) ?? id;

const itemFields = (): F[] => [
  { k: "name", label: "Name", t: "text" },
  { k: "type", label: "Type", t: "select", opts: [{ id: "expense", label: "Expense" }, { id: "income", label: "Income" }] },
  { k: "amount", label: "Amount", t: "num" },
  { k: "category", label: "Category", t: "select", opts: [{ id: "", label: "None" }, ...cats()] },
  { k: "recurrence", label: "Repeats", t: "select", opts: RECURRENCE, get: (d) => d.recurrence?.rrule ?? "", set: (d, v) => ({ ...d, recurrence: v ? { rrule: v } : null }), help: "Other schedules are kept as they are." },
  { k: "start", label: "Starts", t: "date" },
  { k: "end", label: "Ends", t: "date" },
  { k: "due", label: "Due day", t: "text", help: "Day of month, or a date" },
  { k: "priority", label: "Priority", t: "num" },
  { k: "tags", label: "Tags", t: "tags" },
  { k: "subscription", label: "Subscription", t: "bool" },
  { k: "note", label: "Note", t: "area" },
];

function ItemEditor({ r, close }: { r: Ref; close: () => void }) {
  const [version, setVersion] = useState(0);
  useEffect(() => { api.get<{ rows: any[] }>("/api/e/people").then((x) => x.rows.forEach((p) => people.set(p.id, p.name))); }, []);
  const fields = itemFields();
  return (
    <EntityForm key={version} table="items" id={String(r.id)} fields={fields} noun="item" onChange={close}
      top={(d, reload) => <>{r.date && <Occurrence item={d} date={String(r.date)} reload={() => { reload(); }} />}</>}
      extra={(d, set) => <PeopleShare d={d} set={set} />} />
  );
}

/** A blank plan item, defaulting to a monthly expense: the Add bill flow. */
function NewItemEditor({ close, leave }: { close: () => void; leave: () => void }) {
  const [initial] = useState<any>(() => ({
    name: "", type: "expense", amount: null, category: "",
    recurrence: { rrule: "FREQ=MONTHLY" }, start: boot.value?.today ?? "", end: null,
    due: "", priority: 0, tags: [], subscription: false, note: "",
  }));
  const [d, setD] = useState<any>(initial);
  const [err, setErr] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const fields = itemFields();
  const set = (k: string, v: any) => setD((x: any) => ({ ...x, [k]: v }));
  const save = async () => {
    const name = String(d.name ?? "").trim();
    if (!name) { setErr("Give the bill a name."); return; }
    const amount = Number(d.amount);
    if (!Number.isFinite(amount) || amount <= 0) { setErr("Enter an amount above zero."); return; }
    if (d.start && d.end && d.end < d.start) { setErr("End date must be on or after the start date."); return; }
    const due = String(d.due ?? "").trim();
    if (due && !(/^\d+$/.test(due) && +due >= 1 && +due <= 31) && !/^\d{4}-\d{2}-\d{2}$/.test(due)) { setErr("Due day must be a day of the month from 1 to 31, or a date."); return; }
    setSaving(true); setErr(null);
    try {
      await api.post("/api/e/items", {
        ...d, name, amount,
        recurrence: d.recurrence?.rrule ? { rrule: d.recurrence.rrule } : null,
        start: d.start || null, end: d.end || null,
        due: d.due ? String(d.due).trim() : null,
      });
      await refresh();
      toast("Bill added");
      close();
    } catch (e) { setErr(errorText(e)); }
    finally { setSaving(false); }
  };
  return (
    <>
      <PopBody>
        {JSON.stringify(d) !== JSON.stringify(initial) && <span hidden data-dirty />}
        <div class="label">A bill is a plan item. It appears in the ledgers, Due soon and the Bills calendar; it does not move money.</div>
        {err && <Banner kind="err">{err}</Banner>}
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
          {fields.map((f) => (
            <div key={f.k} style={{ gridColumn: f.t === "area" || f.t === "tags" || f.t === "bool" ? "1 / -1" : undefined }}>
              <FieldRow f={f} d={d} set={(v) => (f.set ? setD(f.set(d, v)) : set(f.k, v))} />
            </div>
          ))}
        </div>
      </PopBody>
      <div class="pop-foot">
        <Button kind="ghost" onClick={leave}>Cancel</Button><span class="spacer" />
        <Button kind="primary" disabled={saving} onClick={save}>{saving ? "Saving" : "Save bill"}</Button>
      </div>
    </>
  );
}

function PeopleShare({ d, set }: { d: any; set: (k: string, v: any) => void }) {
  const [list, setList] = useState<any[]>([]);
  useEffect(() => { api.get<{ rows: any[] }>("/api/e/people").then((x) => setList(x.rows)); }, []);
  if (!list.length) return null;
  const members: string[] = d.shared?.members ?? [];
  const toggle = (id: string, on: boolean) => {
    const next = on ? [...members, id] : members.filter((m) => m !== id);
    set("shared", next.length ? { members: next, split: d.shared?.split ?? "even" } : null);
  };
  return (
    <div class="card"><b>Shared with</b>{list.map((p) => <Check key={p.id} label={p.name} checked={members.includes(p.id)} onChange={(v) => toggle(p.id, v)} />)}<span class="label">Shares split evenly, you included.</span></div>
  );
}

function TransactionEditor({ r, close, leave }: { r: Ref; close: () => void; leave: () => void }) {
  const fields: F[] = [
    { k: "date", label: "Date", t: "ro" }, { k: "amount", label: "Amount", t: "ro", get: (d) => money(d.amount) },
    { k: "description", label: "Description", t: "ro" }, { k: "account", label: "Account", t: "ro", get: (d) => boot.value?.accounts.find((a) => a.id === d.account)?.name ?? d.account },
    { k: "merchant", label: "Merchant", t: "text" },
    { k: "category", label: "Category", t: "select", opts: [{ id: "", label: "Uncategorised" }, ...cats()] },
    { k: "tags", label: "Tags", t: "tags" }, { k: "note", label: "Note", t: "area" },
  ];
  return <EntityForm table="transactions" id={String(r.id)} fields={fields} noun="transaction" onChange={close}
    extra={(d) => (
      <div class="col" style={{ gap: 8 }}>
        <span class="label">{d.category_source ? `Categorised by ${d.category_source}${d.category_confidence != null ? ` at ${pct(d.category_confidence)}` : ""}` : "Not categorised yet"}</span>
        <div class="row" style={{ gap: 8 }}>
          {d.merchant && <Button small onClick={() => { sheetFilter.value = { merchant: d.merchant }; page.value = "sheets"; leave(); }}>See every transaction from this merchant</Button>}
          <Button small kind="ghost" onClick={() => { sheetFilter.value = { merchant: d.merchant ?? "" }; page.value = "sheets"; leave(); }}>View transactions</Button>
        </div>
      </div>
    )} />;
}

function PersonEditor({ r, close }: { r: Ref; close: () => void }) {
  return <EntityForm table="people" id={String(r.id)} noun="person" onChange={close}
    fields={[{ k: "name", label: "Name", t: "text" }, { k: "email", label: "Email", t: "text" }, { k: "phone", label: "Phone", t: "text" }]}
    top={() => <div class="card"><div class="row"><span>Outstanding</span><span class="grow" /><span class={`mono ${signClass(r.owed - (r.settled ?? 0))}`}>{money((r.owed ?? 0) - (r.settled ?? 0))}</span></div><span class="label">{money(r.settled)} settled of {money(r.owed)}{r.oldest ? ` since ${longDate(r.oldest)}` : ""}</span>
      <Button small onClick={() => run(() => api.post(`/api/people/${r.id}/settle`), "Settled up")}>Settle up</Button></div>} />;
}

const EditorByKind: Record<string, (p: { r: Ref; close: () => void; leave: () => void }) => any> = {
  item: ItemEditor,
  new_item: ({ close, leave }) => <NewItemEditor close={close} leave={leave} />,
  transaction: TransactionEditor,
  person: PersonEditor,
  consumable: ({ r, close }) => <EntityForm table="tracker" id={String(r.id)} noun="consumable" onChange={close} fields={[{ k: "name", label: "Name", t: "text" }, { k: "quantity", label: "Quantity left", t: "num" }, { k: "per_use_amount", label: "Cost per use", t: "num" }, { k: "purchased_on", label: "Purchased on", t: "date" }]}
    top={() => <div class="label">About {money(r.per_day)} a day, {money(r.per_year, { decimals: 0 })} a year at the pace so far.</div>} />,
  goal: ({ r, close }) => <EntityForm table="goals" id={String(r.id)} noun="goal" onChange={close} fields={[{ k: "name", label: "Name", t: "text" }, { k: "target", label: "Target", t: "num" }, { k: "saved", label: "Saved so far", t: "num" }]}
    top={() => <div class="card"><div class="bar-track" style={{ height: 8 }}><div class="bar-fill" style={{ width: `${Math.min(100, (r.progress ?? 0) * 100)}%` }} /></div>
      <div class="row"><span>{pct(r.progress)} of {money(r.target)}</span><span class="grow" />{r.complete ? <Chip kind="pos">complete</Chip> : r.on_track ? <Chip kind="pos">on track</Chip> : <Chip kind="warn">off track</Chip>}</div>
      <span class="label">{r.eta ? `Projected ${longDate(r.eta)}` : r.months > 1200 ? "More than 100 years away at this pace" : "No projection yet"}{r.monthly ? ` · ${money(r.monthly)} a month` : ""}</span></div>} />,
  account: ({ r, close }) => <EntityForm table="accounts" id={String(r.id)} noun="account" onChange={close} fields={[{ k: "name", label: "Name", t: "text" }, { k: "kind", label: "Kind", t: "select", opts: opt(["transaction", "savings", "credit", "investment", "other"]) }, { k: "currency", label: "Currency", t: "ro" }, { k: "balance", label: "Balance", t: "num" }, { k: "masked", label: "Masked number", t: "ro" }, { k: "balance_as_of", label: "Balance as of", t: "ro" }]} />,
  rule: ({ r, close }) => <EntityForm table="rules" id={String(r.id)} noun="rule" onChange={close}
    fields={[{ k: "match", label: "Pattern", t: "text" }, { k: "match_type", label: "Match type", t: "select", opts: opt(["contains", "merchant", "exact", "starts_with", "regex"]) }, { k: "category", label: "Category", t: "select", opts: cats() }, { k: "priority", label: "Priority", t: "num" }, { k: "active", label: "Active", t: "bool" }, { k: "name", label: "Name", t: "text" }, { k: "hit_count", label: "Hits", t: "ro" }]} />,
  tile: ({ r, close }) => <EntityForm table="custom_tiles" id={String(r.id)} noun="custom tile" onChange={close}
    fields={[{ k: "title", label: "Title", t: "text" }, { k: "kind", label: "Kind", t: "select", opts: opt(["metric", "series", "table"]) }, { k: "sql", label: "Query (SELECT or WITH only)", t: "area" }, { k: "value_column", label: "Value column", t: "text" }, { k: "label_column", label: "Label column", t: "text" }, { k: "x_column", label: "X column", t: "text" }, { k: "y_column", label: "Y column", t: "text" }, { k: "unit", label: "Unit", t: "text" }]}
    top={() => <div class="label">A custom tile is a saved read-only query. The query is checked when you save it.</div>} />,
};

function Category({ r, close }: { r: Ref; close: () => void }) {
  const [items, setItems] = useState<any[]>([]);
  useEffect(() => { api.get<{ rows: any[] }>("/api/e/items").then((x) => setItems(x.rows.filter((i) => i.category === r.category))); }, [r.category]);
  const planned = r.planned, actual = r.actual;
  return (
    <PopBody>
      {planned !== undefined ? <div class="card">
        <div class="row"><span>Planned</span><span class="grow" /><span class="mono">{money(planned)}</span></div>
        <div class="row"><span>Actual</span><span class="grow" /><span class="mono">{money(actual)}</span></div>
        <div class="row"><span>Variance</span><span class="grow" /><span class={`mono ${signClass(-(r.variance ?? 0))}`}>{money(r.variance, { sign: true })}</span></div>
        {r.over_pace !== undefined && (r.over_pace ? <Chip kind="neg">over pace</Chip> : <Chip kind="pos">on track</Chip>)}
      </div> : <div class="sec">No budget figures for this category in this period.</div>}
      <div class="row"><Button onClick={() => { sheetFilter.value = { category: String(r.category) }; page.value = "sheets"; close(); }}>View transactions</Button></div>
      {items.length > 0 && <div class="col" style={{ gap: 0 }}><span class="label">Planned items in {r.category}</span>{items.map((i) => <button key={i.id} class="list-row" onClick={() => openRef({ kind: "item", id: i.id })}><span>{i.name}</span><span class="mono">{money(i.amount)}</span></button>)}</div>}
    </PopBody>
  );
}

function Charge({ r, close }: { r: Ref; close: () => void }) {
  return (
    <>
      <PopBody>
        <div>Recurring about every {plural(r.interval_days, "day")}, around {money(r.average)} each time.</div>
        <div class="sec">Tracking it adds a plan item so it shows in the ledgers and the calendar. Nothing is written until you do.</div>
      </PopBody>
      <div class="pop-foot"><Button kind="primary" onClick={async () => { await run(() => api.post("/api/charges/track", { name: r.merchant, merchant: r.merchant, average: r.average, interval_days: r.interval_days, ids: r.ids }), "Now tracking"); close(); }}>Track this</Button></div>
    </>
  );
}

function SuggestionEditor({ r, close }: { r: Ref; close: () => void }) {
  const [cat, setCat] = useState<string>(String(r.category ?? ""));
  const accept = async () => {
    try {
      const list = await api.get<{ rows: { index: number; merchant: string }[] }>("/api/suggestions");
      const hit = list.rows.find((x) => x.merchant === r.merchant);
      if (!hit) return toast("That suggestion has changed. Reopen the list.");
      await api.post("/api/suggestions/accept", { index: hit.index, category: cat });
      await refresh(); toast("Rule added"); close();
    } catch (e) { toast(errorText(e), undefined, true); }
  };
  return (<><PopBody><div><b>{r.merchant}</b> appears on {plural((r.ids ?? []).length, "uncategorised transaction")}.</div><CategoryPicker options={boot.value?.categories.options ?? []} value={cat} onChange={setCat} /></PopBody>
    <div class="pop-foot"><Button kind="primary" disabled={!cat} reason="Choose a category first" onClick={accept}>Accept</Button></div></>);
}

function AuditDetail({ r }: { r: Ref }) {
  const [e, setE] = useState<any>(null);
  useEffect(() => { api.get(`/api/e/audit/${r.id}`).then(setE).catch(() => setE({})); }, [r.id]);
  if (!e) return <PopBody><Busy>Loading</Busy></PopBody>;
  return <PopBody><div class="card"><div class="row"><b>{e.action}</b><span class="grow" /><Chip kind={e.actor === "ai" ? "ai" : ""}>{({ user: "You", ai: "AI", mcp: "MCP" } as any)[e.actor] ?? e.actor}</Chip></div><div class="label">{e.at ? new Date(e.at).toLocaleString("en-AU") : ""}</div><div>Target: <span class="mono">{e.target || "—"}</span></div><div class="sec">{e.detail || "No further detail."}</div></div></PopBody>;
};

const TITLES: Record<string, string> = { item: "Item", new_item: "Add bill", transaction: "Transaction", person: "Person", consumable: "Consumable", category: "Budget", goal: "Goal", charge: "Untracked charge", suggestion: "Rule suggestion", review: "Review", account: "Account", rule: "Rule", tile: "Custom tile", audit: "Audit entry" };

/** The one editor popout: it picks its surface from `reference.kind`. */
export function EditorPop({ pop }: { pop: Pop }) {
  const r: Ref = pop.props.ref;
  const close = () => closePop(pop.id);
  const kind = String(r.kind);
  let body: any;
  if (kind === "category") body = <Category r={r} close={close} />;
  else if (kind === "charge") body = <Charge r={r} close={close} />;
  else if (kind === "suggestion") body = <SuggestionEditor r={r} close={close} />;
  else if (kind === "audit") body = <AuditDetail r={r} />;
  else if (kind === "review") body = <PopBody><ReviewEditor id={String(r.id)} compact onDone={close} /></PopBody>;
  else if (EditorByKind[kind]) { const E = EditorByKind[kind]; body = <E r={r} close={close} leave={() => requestClose(pop.id)} />; }
  else body = <PopBody><Empty>There is no editor for "{kind}".</Empty></PopBody>;
  const title = kind === "category" ? String(r.category) : TITLES[kind] ?? "Details";
  return <Popout title={title} id={pop.id} width={kind === "tile" ? 640 : 560}>{body}</Popout>;
}

/** A plain list popout — the mockup's Due soon list. A row opens what its reference names. */
export function ListPop({ pop }: { pop: Pop }) {
  const rows: { label: string; detail?: string; value?: number | null; reference?: Ref }[] = pop.props.rows ?? [];
  const close = () => closePop(pop.id);
  return (
    <Popout title={pop.props.title ?? "Items"} id={pop.id} side="anchor" anchor={pop.anchor} width={360}>
      <PopBody style={{ gap: 0, padding: "6px 0" }}>
        {rows.length === 0 ? <Empty>Nothing to show.</Empty> : rows.map((r, i) => (
          <button class="list-row" key={i} style={{ padding: "8px 20px" }} onClick={() => { close(); openRef(r.reference); }}>
            <span class="ell">{r.label}</span><span class="label">{r.detail ?? ""}</span>
            <span class={`mono ${signClass(r.value)}`}>{money(r.value)}</span>
          </button>
        ))}
      </PopBody>
    </Popout>
  );
}

/** Another tile's full data in a popout: "the ledger that feeds this figure". */
export function PeekPop({ pop }: { pop: Pop }) {
  const { hook, title } = pop.props;
  const [data, setData] = useState<WidgetData | null | undefined>(undefined);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    api.post<{ tiles: Record<string, { data?: WidgetData | null; error?: string }> }>("/api/tiles", { lens: boot.value?.settings.lens, tiles: [{ key: hook, hook, config: {} }] })
      .then((x) => { const t = x.tiles[hook]; setErr(t.error ?? null); setData(t.data ?? null); }).catch((e) => setErr(errorText(e)));
  }, [hook]);
  return (
    <Popout title={title} id={pop.id} width={640} height={520}>
      <PopBody style={{ display: "flex" }}>
        {err ? <Banner kind="err">{err}</Banner> : data === undefined ? <Busy>Loading</Busy> : data === null ? <Empty>No data</Empty> : <div class="col" style={{ flex: 1, minHeight: 0 }}><TileBody data={data} hook={hook} w={12} h={11} config={{}} peek /></div>}
      </PopBody>
    </Popout>
  );
}

/** A custom date range for Spent / Gained (§4.7). An inverted range is refused here. */
export function RangePop({ pop }: { pop: Pop }) {
  const { hook, config } = pop.props;
  const [s, setS] = useState<string>(config.start ?? "");
  const [e, setE] = useState<string>(config.end ?? "");
  const bad = !s || !e ? "Choose both dates." : s > e ? "The start date is after the end date." : null;
  const apply = async () => { const { setTileConfig } = await import("../state"); await setTileConfig(hook, { start: s, end: e, period: null, anchor: null }); closePop(pop.id); };
  return (
    <Popout title="Custom range" id={pop.id} width={380} foot={<><Button kind="ghost" onClick={async () => { const { setTileConfig } = await import("../state"); await setTileConfig(hook, { start: null, end: null, period: null, anchor: null }); closePop(pop.id); }}>Reset</Button><Button kind="primary" disabled={!!bad} reason={bad ?? undefined} onClick={apply}>Apply</Button></>}>
      <PopBody><Field label="From" error={s && e && s > e ? bad : null}><input class="inp" type="date" data-dirty={s !== (config.start ?? "") || undefined} value={s} onInput={(x) => setS((x.target as HTMLInputElement).value)} /></Field><Field label="To"><input class="inp" type="date" data-dirty={e !== (config.end ?? "") || undefined} value={e} onInput={(x) => setE((x.target as HTMLInputElement).value)} /></Field></PopBody>
    </Popout>
  );
}

/** The Uncategorised review dialog: bulk accept of suggested rules (§6.1). */
export function SuggestionsPop({ pop }: { pop: Pop }) {
  const [rows, setRows] = useState<any[] | null>(null);
  const [picks, setPicks] = useState<Record<number, string>>({});
  const load = () => api.get<{ rows: any[] }>("/api/suggestions").then((x) => { setRows(x.rows); setPicks(Object.fromEntries(x.rows.map((r) => [r.index, r.category ?? ""]))); });
  useEffect(() => { load(); }, []);
  const accept = async (r: any) => {
    try { await api.post("/api/suggestions/accept", { index: r.index, category: picks[r.index] }); await refresh(); toast(`Rule added for ${r.merchant}`); await load(); }
    catch (e) { toast(errorText(e), undefined, true); }
  };
  return (
    <Popout title="Suggested rules" id={pop.id} width={640} height={480}>
      <PopBody>
        {rows === null ? <Busy>Loading</Busy> : rows.length === 0 ? <Empty>No suggestions. Every repeated merchant already has a category.</Empty> : rows.map((r) => (
          <div class="card" key={r.index}>
            <div class="row"><b class="grow ell">{r.merchant}</b><span class="label">{plural(r.occurrences, "transaction")} · {money(r.total)}</span></div>
            <div class="label ell">{r.sample}</div>
            <div class="row"><Select class="grow" label={`Category for ${r.merchant}`} value={picks[r.index] ?? ""} options={[{ id: "", label: "Choose a category" }, ...(boot.value?.categories.options ?? []).map((c) => ({ id: c, label: c }))]} onChange={(v) => setPicks({ ...picks, [r.index]: v })} />
              <Button kind="primary" disabled={!picks[r.index]} reason="Choose a category first" onClick={() => accept(r)}>Accept</Button></div>
          </div>
        ))}
      </PopBody>
    </Popout>
  );
}
