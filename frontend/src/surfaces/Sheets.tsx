// Spreadsheets: every transaction, sortable, filterable, editable in place (§5).
import { useEffect, useRef, useState } from "preact/hooks";
import { api, qs, type Txn } from "../api";
import { Banner, Button, Chip, Empty, Icon, Select, ask } from "../components/ui";
import { EM, longDate, money, shortDate, signClass, plural } from "../format";
import { boot, errorText, openPop, openRef, refresh, sheetFilter, toast } from "../state";
import { buildXlsx } from "../xlsx";

const STEP = 120;
const PAGE = 1000; // the most rows the server returns for one request
interface Res { total: number; sum: number; rows: Txn[] }

export function SheetsPage() {
  const [q, setQ] = useState("");
  const [account, setAccount] = useState("");
  const [type, setType] = useState("all");
  const [cat, setCategory] = useState("");
  const [review, setReview] = useState(false);
  const [transfers, setTransfers] = useState(false);
  const [sort, setSort] = useState<{ key: string; dir: "asc" | "desc" }>({ key: "date", dir: "desc" });
  const [limit, setLimit] = useState(STEP);
  const [res, setRes] = useState<Res | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [editing, setEditing] = useState<string | null>(null);
  const [bulk, setBulk] = useState("");
  const [winW, setWinW] = useState(typeof window === "undefined" ? 1440 : window.innerWidth);
  useEffect(() => {
    const h = () => setWinW(window.innerWidth);
    window.addEventListener("resize", h);
    return () => window.removeEventListener("resize", h);
  }, []);
  const f = sheetFilter.value;
  const version = boot.value?.version;
  const wrap = useRef<HTMLDivElement>(null);

  /** Up to `want` rows of the current filter, paged by offset because the server caps one request. */
  const fetchRows = async (want: number): Promise<Res> => {
    const page = (offset: number, size: number) => api.get<Res>(`/api/transactions${qs({ q, account, type: type === "all" ? "" : type, uncategorised: cat === "uncat", review, include_transfers: transfers, sort: sort.key, dir: sort.dir, offset, limit: size, merchant: f.merchant, category: cat === "uncat" ? "" : cat || f.category, start: f.start, end: f.end })}`);
    const first = await page(0, Math.min(want, PAGE));
    const rows = [...first.rows];
    while (rows.length < Math.min(want, first.total)) {
      const next = await page(rows.length, Math.min(want - rows.length, PAGE));
      if (!next.rows.length) break;
      rows.push(...next.rows);
    }
    return { ...first, rows };
  };
  useEffect(() => { setLimit(STEP); }, [q, account, type, cat, review, transfers, sort.key, sort.dir, f.merchant, f.category, f.start, f.end]);
  useEffect(() => { if (f.type) setType(String(f.type)); }, [f.type]);
  useEffect(() => {
    let live = true;
    const t = setTimeout(() => {
      fetchRows(limit)
        .then((r) => live && (setRes(r), setErr(null))).catch((e) => live && setErr(errorText(e)));
    }, 120);
    return () => { live = false; clearTimeout(t); };
  }, [q, account, type, cat, review, transfers, sort.key, sort.dir, limit, f.merchant, f.category, f.start, f.end, version]);

  /** The mockup's Export to Excel: a real .xlsx of the rows the filters select. */
  const exportCsv = async () => {
    try {
      const all = await fetchRows(Infinity);
      if (!all.rows.length) { toast("No rows to export"); return; }
      const blob = buildXlsx("Transactions",
        [["Date", "date"], ["Description", "text"], ["Merchant", "text"], ["Account", "text"], ["Category", "text"], ["Amount", "money"]],
        all.rows.map((t) => [t.date ?? "", t.description ?? "", t.merchant ?? "", accName(t.account), t.category || "Uncategorised", Math.round((t.amount ?? 0) * 100) / 100]),
        [12, 40, 26, 18, 22, 14]);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a"); a.href = url; a.download = `gridfinance-transactions-${boot.value?.today ?? "export"}.xlsx`;
      document.body.appendChild(a); a.click();
      setTimeout(() => { URL.revokeObjectURL(url); a.remove(); }, 500);
      toast(all.rows.length < all.total ? `Exported ${all.rows.length} of ${all.total} rows to Excel` : `Exported ${plural(all.rows.length, "row")} to Excel`);
    } catch (e) { toast(errorText(e), undefined, true); }
  };
  const sortBy = (key: string) => setSort((s) => (s.key === key ? { key, dir: s.dir === "asc" ? "desc" : "asc" } : { key, dir: key === "date" || key === "amount" ? "desc" : "asc" }));
  const accName = (id: string) => boot.value?.accounts.find((a) => a.id === id)?.name ?? EM;
  const toggle = (id: string) => setPicked((p) => { const n = new Set(p); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const rows = res?.rows ?? [];
  // Grid edits can be undone and redone (§7): each entry is a set of {id, from, to} category changes.
  type Change = { id: string; from: string; to: string };
  const undo = useRef<Change[][]>([]);
  const redo = useRef<Change[][]>([]);
  const apply = async (changes: Change[], dir: "from" | "to") => {
    // One row is a plain edit; several are one batch (one snapshot, all or nothing).
    if (changes.length === 1) await api.put(`/api/e/transactions/${changes[0].id}`, { category: changes[0][dir] });
    else await api.post("/api/transactions/category", { changes: changes.map((c) => ({ id: c.id, category: c[dir] })) });
    await refresh();
  };
  const commit = async (changes: Change[], message = "Saved") => {
    try { await apply(changes, "to"); undo.current.push(changes); redo.current = []; toast(message); } catch (e) { toast(errorText(e), undefined, true); }
  };
  const step = async (from: Change[][], to: Change[][], dir: "from" | "to", label: string) => {
    const changes = from.pop();
    if (!changes) return;
    try { await apply(changes, dir); to.push(changes); toast(label); } catch (e) { toast(errorText(e), undefined, true); }
  };
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || (e.target as HTMLElement).closest("input, textarea, select")) return;
      const k = e.key.toLowerCase();
      if (k === "z" && !e.shiftKey) { e.preventDefault(); step(undo.current, redo.current, "from", "Undone"); }
      if ((k === "z" && e.shiftKey) || k === "y") { e.preventDefault(); step(redo.current, undo.current, "to", "Redone"); }
    };
    window.addEventListener("keydown", h); return () => window.removeEventListener("keydown", h);
  }, []);
  const setCat = async (t: Txn, category: string) => {
    setEditing(null);
    if ((t.category ?? "") === category) return;
    await commit([{ id: t.id, from: t.category ?? "", to: category }]);
  };
  const removeSelected = () => {
    const ids = [...picked];
    if (!ids.length) return;
    ask(`Delete ${ids.length} transaction${ids.length === 1 ? "" : "s"}?`, rows.filter((r) => picked.has(r.id)).slice(0, 3).map((r) => r.description).join(", ") + (ids.length > 3 ? ` and ${ids.length - 3} more` : "") + ". This cannot be undone, but the store keeps a revision first.", "Delete", async () => {
      try { await api.post("/api/transactions/delete", { ids }); setPicked(new Set()); await refresh(); toast(`${ids.length} deleted`); } catch (e) { toast(errorText(e), undefined, true); }
    }, true);
  };
  useEffect(() => {
    const h = (e: KeyboardEvent) => { if ((e.key === "Delete") && !(e.target as HTMLElement).closest("input, select, textarea") && picked.size) removeSelected(); };
    window.addEventListener("keydown", h); return () => window.removeEventListener("keydown", h);
  }, [picked, rows]);
  // Keep the table readable as the window narrows: drop the least important columns first.
  const showAccount = winW >= 1100;
  const showCategory = winW >= 800;
  const heads: [string, string, string][] = [
    ["date", "Date", "86px"], ["description", "Description", ""],
    ...(showAccount ? [["account", "Account", "130px"] as [string, string, string]] : []),
    ...(showCategory ? [["category", "Category", "180px"] as [string, string, string]] : []),
    ["amount", "Amount", "110px"],
  ];
  const template = `36px ${heads.map(([, , w]) => w || "minmax(0, 1fr)").join(" ")}`;
  // "Uncategorised" is the toolbar's own option and the cell editor's blank, not a category to pick.
  const cats = (boot.value?.categories.names ?? []).filter((c) => c !== "Uncategorised");
  return (
    <div class="page">
      <div class="toolbar sheets-toolbar" style={{ flexWrap: "wrap" }}>
        <span class="search-wrap"><Icon name="search" size={16} /><input class="inp" placeholder="Search descriptions and merchants" aria-label="Search transactions" value={q} onInput={(e) => setQ((e.target as HTMLInputElement).value)} /></span>
        <Select label="Account" value={account} onChange={setAccount} options={[{ id: "", label: "All accounts" }, ...(boot.value?.accounts ?? []).map((a) => ({ id: a.id, label: a.name }))]} />
        <Select label="Type" value={type} onChange={setType} options={[{ id: "all", label: "All money" }, { id: "in", label: "Money in" }, { id: "out", label: "Money out" }]} />
        <Select label="Category" value={cat} onChange={(v) => { setCategory(v); if (v) sheetFilter.value = {}; }} options={[{ id: "", label: "All categories" }, { id: "uncat", label: "Uncategorised" }, ...cats.map((c) => ({ id: c, label: c }))]} />
        <label class="check"><input type="checkbox" checked={review} onChange={(e) => setReview((e.target as HTMLInputElement).checked)} />Needs review</label>
        <label class="check"><input type="checkbox" checked={transfers} onChange={(e) => setTransfers((e.target as HTMLInputElement).checked)} />Transfers</label>
        {type !== "all" && <span class="filter-chip">{type === "in" ? "Money in" : "Money out"}<button aria-label="Clear type filter" onClick={() => setType("all")}><Icon name="close" size={12} /></button></span>}
        {cat && <span class="filter-chip">{cat === "uncat" ? "Uncategorised" : cat}<button aria-label="Clear category filter" onClick={() => setCategory("")}><Icon name="close" size={12} /></button></span>}
        {(f.merchant || (f.category && !cat)) && <span class="filter-chip">{f.merchant ? `Merchant: ${f.merchant}` : `Category: ${f.category}`}<button aria-label="Clear filter" onClick={() => (sheetFilter.value = {})}><Icon name="close" size={12} /></button></span>}
        {f.start && <span class="filter-chip">{f.start === f.end ? longDate(f.start) : `${shortDate(f.start)} – ${shortDate(f.end ?? f.start)}`}<button aria-label="Clear date filter" onClick={() => { const next = { ...sheetFilter.value }; delete next.start; delete next.end; sheetFilter.value = next; }}><Icon name="close" size={12} /></button></span>}
      </div>
      <div class="toolbar sheets-actions">
        <span class="grow" />
        {res && <span class="mono label" style={{ color: "var(--text-meta)" }}>{plural(res.total, "transaction")} · net {money(res.sum, { sign: true })}</span>}
        <Button onClick={() => openPop("import", {})}>Import</Button>
        <Button kind="primary" onClick={exportCsv}><Icon name="download" size={16} />Export to Excel</Button>
      </div>
      {picked.size > 0 && (
        <div class="toolbar" style={{ background: "var(--bg-soft)" }}>
          <b>{picked.size} selected</b>
          <Select label="Set category" value={bulk} onChange={setBulk} options={[{ id: "", label: "Set category…" }, ...cats.map((c) => ({ id: c, label: c }))]} />
          <Button disabled={!bulk} reason="Choose a category first" onClick={async () => { const changes = rows.filter((r) => picked.has(r.id) && (r.category ?? "") !== bulk).map((r) => ({ id: r.id, from: r.category ?? "", to: bulk })); setPicked(new Set()); if (changes.length) await commit(changes, `${changes.length} saved. Ctrl+Z undoes this.`); }}>Apply</Button>
          <Button kind="danger" onClick={removeSelected}>Delete</Button>
          <Button kind="ghost" onClick={() => setPicked(new Set())}>Clear</Button>
        </div>
      )}
      {err && <div style={{ padding: "8px var(--pad-window)" }}><Banner kind="err">{err}</Banner></div>}
      <div class="sheets-body">
        <div class="grid sheet-box" style={{ flex: 1, minHeight: 0 }} role="table" ref={wrap}>
          <div class="grid-head" style={{ gridTemplateColumns: template }} role="row">
            <span><input type="checkbox" aria-label="Select all on this page" checked={rows.length > 0 && rows.every((r) => picked.has(r.id))} onChange={(e) => setPicked((e.target as HTMLInputElement).checked ? new Set(rows.map((r) => r.id)) : new Set())} /></span>
            {heads.map(([k, label]) => (
              <button class={`h ${k === "amount" ? "money" : ""}`} key={k} onClick={() => sortBy(k)} aria-sort={sort.key === k ? (sort.dir === "asc" ? "ascending" : "descending") : "none"}>{label}{sort.key === k && <Icon name={sort.dir === "asc" ? "up" : "down"} size={12} />}</button>
            ))}
          </div>
          <div class="scroll-y" style={{ flex: 1 }}>
            {res === null ? null : rows.length === 0 ? <Empty>{q || account || type !== "all" || cat || review || f.merchant || f.category || f.start ? "No transactions match these filters." : "No transactions yet. Import a statement or connect a feed."}</Empty> : rows.map((t) => (
              <div key={t.id} class={`grid-row click ${picked.has(t.id) ? "selected" : ""}`} role="row" style={{ gridTemplateColumns: template }} tabIndex={0}
                onClick={(e) => { if ((e.target as HTMLElement).closest("input, select, button")) return; openRef({ kind: "transaction", id: t.id }); }} onKeyDown={(e) => { if (e.key === "Enter" && e.target === e.currentTarget) openRef({ kind: "transaction", id: t.id }); }}>
                <span><input type="checkbox" aria-label={`Select ${t.description}`} checked={picked.has(t.id)} onChange={() => toggle(t.id)} /></span>
                <span class="mono" style={{ fontSize: 12, color: "var(--text-meta)" }}>{longDate(t.date)}</span>
                <span class="ell" title={t.description}>{t.merchant || t.description}{t.merchant && t.merchant !== t.description ? <span class="muted"> · {t.description}</span> : null}</span>
                {showAccount && <span class="ell sec">{accName(t.account)}</span>}
                {showCategory && <span class="row" onDblClick={() => setEditing(t.id)} title="Double-click to change">
                  {editing === t.id ? (
                    <select class="cell-edit" autoFocus value={t.category ?? ""} aria-label="Category" onChange={(e) => setCat(t, (e.target as HTMLSelectElement).value)} onBlur={() => setEditing(null)} onKeyDown={(e) => e.key === "Escape" && (e.stopPropagation(), setEditing(null))}>
                      <option value="">Uncategorised</option>{cats.map((c) => <option key={c} value={c}>{c}</option>)}
                    </select>
                  ) : <><span class="ell">{t.category ?? <span class="muted">Uncategorised</span>}</span>{t.needs_review && <Chip kind="warn">review</Chip>}</>}
                </span>}
                <span class={`money ${signClass(t.amount)}`} title={money(t.amount)}>{money(t.amount)}</span>
              </div>
            ))}
          </div>
        </div>
        {res && <div class="row" style={{ paddingTop: 8 }}>
          <span class="label">{res.total === 0 ? "0 transactions" : `1–${rows.length} of ${res.total}`} · net <span class={`mono ${signClass(res.sum)}`}>{money(res.sum, { sign: true })}</span></span><span class="grow" />
          {res.total > rows.length && <Button small onClick={() => setLimit(limit + STEP)}>Show {Math.min(STEP, res.total - rows.length)} more</Button>}
        </div>}
      </div>
    </div>
  );
}
