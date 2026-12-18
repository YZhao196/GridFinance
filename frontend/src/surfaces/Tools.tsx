// Transfers, SQL console, profile, export and migration popouts (§11.5–§11.9).
import { useEffect, useRef, useState } from "preact/hooks";
import { api } from "../api";
import { Banner, Busy, Button, Check, Chip, Empty, Markdown, Popout, PopBody, Select, ask } from "../components/ui";
import { EM, money, plural, shortDate } from "../format";
import { boot, closePop, errorText, refresh, toast, type Pop } from "../state";

// ---- transfers --------------------------------------------------------------------------------

interface Pair { debit_id: string; credit_id: string; amount: number; day_gap: number; date: string | null; from: string; to: string; protected: boolean }
export function TransfersPop({ pop }: { pop: Pop }) {
  const [rows, setRows] = useState<Pair[] | null>(null);
  const [pick, setPick] = useState<Set<string>>(new Set());
  const [err, setErr] = useState<string | null>(null);
  const [filed, setFiled] = useState<number | null>(null);
  const key = (p: Pair) => `${p.debit_id}|${p.credit_id}`;
  const scan = async () => {
    setRows(null); setErr(null);
    try { const r = await api.get<{ rows: Pair[] }>("/api/transfers"); setRows(r.rows); setPick(new Set(r.rows.filter((p) => !p.protected).map(key))); } catch (e) { setErr(errorText(e)); }
  };
  useEffect(() => { scan(); }, []);
  const chosen = (rows ?? []).filter((p) => pick.has(key(p)));
  const file = () => ask(`File ${chosen.length} transfers?`, "They will be excluded from spending and income.", "File transfers", async () => {
    try { const r = await api.post<{ filed: number }>("/api/transfers", { pairs: chosen.map((p) => ({ debit_id: p.debit_id, credit_id: p.credit_id })) }); setFiled(r.filed); await refresh(); toast(`${r.filed} filed`); scan(); } catch (e) { setErr(errorText(e)); }
  });
  const eligible = (rows ?? []).filter((p) => !p.protected);
  return (
    <Popout title="Find transfers" id={pop.id} width={720} height={560}
      foot={<><span class="grow label">{rows ? `${plural(rows.length, "pair")} · ${money(rows.reduce((a, p) => a + p.amount, 0))}` : ""}</span><Button kind="ghost" disabled={!eligible.length} onClick={() => setPick(new Set(eligible.map(key)))}>Select all</Button><Button kind="primary" disabled={!chosen.length} reason="Select at least one pair" onClick={file}>File selected</Button></>}>
      <PopBody>
        {err && <Banner kind="err">{err}</Banner>}
        {filed !== null && <Banner kind="ok">{filed} filed. Undo from the latest revision in Settings, Data.</Banner>}
        {rows === null && !err ? <Busy>Scanning for matching pairs</Busy> : rows && rows.length === 0 ? <Empty>No transfers found.</Empty> : (rows ?? []).map((p) => (
          <label class="card" key={key(p)} style={{ flexDirection: "row", alignItems: "center", opacity: p.protected ? 0.6 : 1 }}>
            <input type="checkbox" disabled={p.protected} checked={pick.has(key(p))} onChange={() => setPick((s) => { const n = new Set(s); n.has(key(p)) ? n.delete(key(p)) : n.add(key(p)); return n; })} />
            <span class="sec" style={{ width: 70 }}>{shortDate(p.date)}</span><span class="grow ell">{p.from} → {p.to}</span><span class="mono">{money(p.amount)}</span>
            {p.protected && <Chip kind="warn">keeps its category</Chip>}
          </label>
        ))}
      </PopBody>
    </Popout>
  );
}

// ---- SQL console ------------------------------------------------------------------------------

export function SqlPop({ pop }: { pop: Pop }) {
  const [schema, setSchema] = useState<{ name: string; columns: string[] }[]>([]);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [sql, setSql] = useState("SELECT category, ROUND(SUM(amount), 2) AS total\nFROM transactions\nGROUP BY category\nORDER BY total");
  const [res, setRes] = useState<{ columns: string[]; rows: any[]; count: number; ms: number } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [limit, setLimit] = useState("200");
  const [hist, setHist] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const ta = useRef<HTMLTextAreaElement>(null);
  useEffect(() => { api.get<{ tables: any[] }>("/api/schema").then((s) => setSchema(s.tables)); }, []);
  const insert = (text: string) => {
    const el = ta.current; if (!el) return setSql((s) => s + text);
    const a = el.selectionStart, b = el.selectionEnd;
    setSql(sql.slice(0, a) + text + sql.slice(b));
    setTimeout(() => { el.focus(); el.selectionStart = el.selectionEnd = a + text.length; }, 0);
  };
  const exec = async () => {
    setBusy(true); setErr(null);
    try { const r = await api.post<any>("/api/sql", { sql, limit: Number(limit) }); setRes(r); setHist((h) => [sql, ...h.filter((x) => x !== sql)].slice(0, 20)); } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };
  const csv = () => { if (!res) return ""; const q = (v: any) => `"${String(v ?? "").replace(/"/g, '""')}"`; return [res.columns.join(","), ...res.rows.map((r) => res.columns.map((c) => q(r[c])).join(","))].join("\n"); };
  return (
    <Popout title="SQL console" id={pop.id} width={900} height={640} actions={<Chip kind="pos">Read-only</Chip>}>
      <div class="sql-wrap">
        <aside aria-label="Schema">
          {schema.map((t) => (
            <div key={t.name}>
              <button class="tbl" onClick={() => insert(t.name)} onDblClick={() => setOpen((s) => { const n = new Set(s); n.has(t.name) ? n.delete(t.name) : n.add(t.name); return n; })}>{open.has(t.name) ? "▾" : "▸"} {t.name}</button>
              {open.has(t.name) && t.columns.map((c) => <button key={c} style={{ paddingLeft: 28 }} onClick={() => insert(c)}>{c}</button>)}
            </div>
          ))}
          <div class="label" style={{ padding: "8px 16px" }}>Click inserts a name. Double-click opens columns.</div>
        </aside>
        <div class="sql-main">
          <textarea ref={ta} class="txt code" rows={8} value={sql} aria-label="SQL" spellcheck={false} onInput={(e) => setSql((e.target as HTMLTextAreaElement).value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); exec(); }
              // Plain Tab must leave the editor (no keyboard trap); Ctrl+] indents instead.
              if (e.key === "]" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); insert("  "); }
            }} />
          <div class="row" style={{ flexWrap: "wrap" }}>
            <Button kind="primary" onClick={exec} disabled={busy}>{busy ? "Running…" : "Run  (Ctrl+Enter)"}</Button>
            <Select label="Row limit" value={limit} onChange={setLimit} options={["50", "200", "1000"].map((l) => ({ id: l, label: `Limit ${l}` }))} class="" />
            <Select label="History" value="" onChange={(v) => v && setSql(v)} options={[{ id: "", label: "History" }, ...hist.map((h) => ({ id: h, label: h.replace(/\s+/g, " ").slice(0, 60) }))]} />
            <span class="grow" />
            <Button small disabled={!res} onClick={() => navigator.clipboard?.writeText(csv()).then(() => toast("CSV copied"))}>Copy CSV</Button>
            <Button small disabled={!res} onClick={() => navigator.clipboard?.writeText(JSON.stringify(res!.rows, null, 2)).then(() => toast("JSON copied"))}>Copy JSON</Button>
          </div>
          {err && <Banner kind="err">{err}</Banner>}
          <div class="sql-results">
            {res ? (res.rows.length === 0 ? <Empty>The query returned no rows.</Empty> : (
              <table><thead><tr>{res.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
                <tbody>{res.rows.map((r, i) => <tr key={i}>{res.columns.map((c) => <td key={c} class={typeof r[c] === "number" ? "num" : ""}>{r[c] === null ? EM : String(r[c])}</td>)}</tr>)}</tbody></table>
            )) : <Empty>Run a query to see rows. Only SELECT and WITH are accepted.</Empty>}
          </div>
          <div class="label">{res ? `${res.count} rows · ${res.ms}ms · limit ${limit}${res.count >= Number(limit) ? " · more rows exist" : ""}` : "Ready"}</div>
        </div>
      </div>
    </Popout>
  );
}

// ---- profile, export, migration -----------------------------------------------------------------

export function ProfilePop({ pop }: { pop: Pop }) {
  const [text, setText] = useState<string | null>(null);
  const [saved, setSaved] = useState("");
  const [preview, setPreview] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [external, setExternal] = useState(false);
  useEffect(() => { api.get<{ text: string; external_change?: boolean }>("/api/profile").then((r) => { setText(r.text); setSaved(r.text); setExternal(!!r.external_change); }); }, []);
  const dirty = text !== null && text !== saved;
  const close = () => (dirty && !confirm ? setConfirm(true) : closePop(pop.id));
  return (
    <Popout title="Assistant profile" id={pop.id} width={560} height={480} onClose={close}
      foot={confirm ? <><span class="grow">Discard changes?</span><Button kind="ghost" onClick={() => setConfirm(false)}>Keep editing</Button><Button kind="danger" onClick={() => closePop(pop.id)}>Discard</Button></>
        : <><Button kind="ghost" onClick={() => setPreview(!preview)}>{preview ? "Edit" : "Preview"}</Button><span class="grow" /><Button kind="primary" disabled={!dirty && !external} onClick={async () => { await api.put("/api/profile", { text }); setSaved(text!); setExternal(false); await refresh(); toast("Profile saved"); }}>{external ? "Approve and save" : "Save"}</Button></>}>
      <PopBody style={{ flex: 1 }}>
        {external && <Banner kind="warn">This file was changed outside GridFinance. The assistant ignores it until you review and save it here.</Banner>}
        {text === null ? <Busy>Loading</Busy> : preview ? <Markdown text={text} /> : <textarea class="txt code" style={{ flex: 1, minHeight: 280 }} aria-label="Profile" value={text} onInput={(e) => setText((e.target as HTMLTextAreaElement).value)} />}
        <div class="label">The assistant reads this file before answering. Keep it short and factual.</div>
      </PopBody>
    </Popout>
  );
}

export function ExportPop({ pop }: { pop: Pop }) {
  const [res, setRes] = useState<{ files: string[]; folder: string } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api.post<{ files: string[]; folder: string }>("/api/export").then(setRes).catch((e) => setErr(errorText(e))); }, []);
  return (
    <Popout title="Export all" id={pop.id} width={560}>
      <PopBody>
        {err ? <Banner kind="err">{err}</Banner> : !res ? <Busy>Writing financial-year summaries</Busy> : <>
          <Banner kind="ok">{plural(res.files.length, "file")} written. Running this again is safe; it rewrites the same files.</Banner>
          {res.files.map((f) => <div class="row" key={f}><code class="mono grow ell">{f}</code><Button small onClick={() => navigator.clipboard?.writeText(f).then(() => toast("Copied"))}>Copy</Button></div>)}
          <div class="label">Folder: {res.folder}</div></>}
      </PopBody>
    </Popout>
  );
}

export function MigratePop({ pop }: { pop: Pop }) {
  const b = boot.value!;
  const [path, setPath] = useState("");
  const [rep, setRep] = useState<{ text: string; report: any; balanced: boolean } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [force, setForce] = useState(false);
  const [pin, setPin] = useState("");
  const call = async (dry: boolean) => {
    setBusy(true); setErr(null);
    try { const r = await api.post<any>("/api/migrate", { path: path || undefined, dry_run: dry, force, pin: dry ? undefined : pin }); setRep(r); if (!dry) { await refresh(); toast("Migration complete"); } } catch (e) { setErr(errorText(e)); setRep(null); } finally { setBusy(false); }
  };
  const problems: string[] = rep?.report?.problems ?? [];
  const mustForce = problems.some((p) => /already|existing|replace/i.test(p));
  return (
    <Popout title="Migrate from AI Finance Manager" id={pop.id} width={640} height={560}>
      <PopBody>
        <div class="sec">Reads an AI Finance Manager database and writes a GridFinance store. The source is never changed. Try a dry run first.</div>
        <div class="field"><span class="lab">Source database</span><input class="inp mono" value={path} placeholder={b.afm_found ? "Found automatically beside this app" : "Path to finance.db"} onInput={(e) => setPath((e.target as HTMLInputElement).value)} /></div>
        <div class="field"><span class="lab">Destination</span><code class="mono">{b.data_dir}</code></div>
        <div class="field"><span class="lab">PIN (required to run, not for a dry run)</span><input class="inp" type="password" value={pin} placeholder="Current PIN" onInput={(e) => setPin((e.target as HTMLInputElement).value)} /></div>
        <div class="row"><Button onClick={() => call(true)} disabled={busy}>Dry run</Button>
          <Button kind="primary" disabled={busy || !rep || !pin || (problems.length > 0 && !force)} reason={!pin ? "Enter the PIN to run the migration" : "Run a clean dry run first"} onClick={() => ask("Run the migration?", "A backup of the current store is taken first. The source database is left untouched.", "Run migration", () => call(false))}>Run migration</Button></div>
        {(mustForce || force) && <Check label="Replace existing store" checked={force} onChange={setForce} />}
        {busy && <Busy>Working</Busy>}
        {err && <Banner kind="err">{err}</Banner>}
        {rep && <><Banner kind={problems.length ? "err" : rep.balanced ? "ok" : "warn"}>{problems.length ? "This run would be refused." : rep.balanced ? "Counts and totals match." : "The totals do not match."}</Banner><pre class="mono card" style={{ whiteSpace: "pre-wrap", fontSize: 12 }}>{rep.text}</pre></>}
      </PopBody>
    </Popout>
  );
}
