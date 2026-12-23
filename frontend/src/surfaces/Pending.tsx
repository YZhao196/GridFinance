// The Pending page (§11.4): a 360px queue and an item editor beside it.
import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import { api } from "../api";
import { Banner, Busy, Button, CategoryPicker, Chip, Check, Empty, Field, ask } from "../components/ui";
import { longDate, money, pct, signClass } from "../format";
import { alerts, boot, confirmation, errorText, openPop, popouts, refresh, toast } from "../state";

interface Item {
  id: string; question: string; reason: string; options: string[]; suggested_category: string; suggested_confidence: number | null;
  transaction: { id: string; date: string; amount: number; description: string; merchant: string | null; account: string } | null; account_name: string;
}
const REASONS: Record<string, string> = { low_confidence: "AI is unsure", no_ai: "No AI", ai_error: "AI error", unknown: "No suggestion" };
const FILTERS = [["all", "All"], ["low_confidence", "AI unsure"], ["ai_error", "AI error"], ["no_ai", "No AI"], ["unknown", "No suggestion"]] as const;

/** The editor for one open question. Used by the page and by the `review` reference popout. */
export function ReviewEditor({ id, row, compact, onDone }: { id: string; row?: Item; compact?: boolean; onDone: (resolved: boolean) => void }) {
  const [item, setItem] = useState<Item | null>(row ?? null);
  const [cat, setCat] = useState("");
  const [note, setNote] = useState("");
  const [rule, setRule] = useState(false);
  const [applyHistory, setApplyHistory] = useState(true);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [ai, setAi] = useState<{ category: string; confidence: number; reason: string } | null>(null);
  const [aiBusy, setAiBusy] = useState(false);
  useEffect(() => {
    setErr(null); setNote(""); setRule(false); setAi(null);
    const init = (it: Item) => { setItem(it); setCat(it.suggested_category || ""); };
    if (row) init(row);
    else api.get<{ rows: Item[] }>("/api/review").then((x) => { const f = x.rows.find((r) => r.id === id); f ? init(f) : setErr("That question was already answered."); }).catch((e) => setErr(errorText(e)));
  }, [id, row?.id]);
  if (err && !item) return <Banner kind="err">{err}</Banner>;
  if (!item) return <Busy>Loading</Busy>;
  const t = item.transaction;
  const pattern = t?.merchant || t?.description || "";
  const act = async (kind: "assign" | "skip", makeRule = false) => {
    setBusy(true); setErr(null);
    try {
      if (kind === "skip") await api.post(`/api/review/${item.id}/skip`);
      else await api.post(`/api/review/${item.id}/resolve`, { category: cat, answer: note, make_rule: makeRule });
      // Let the row finish its 120ms exit before the store refresh removes it.
      toast(kind === "skip" ? "Skipped" : makeRule ? `Assigned ${cat} and made a rule` : `Assigned ${cat}`);
      onDone(true);
      setTimeout(() => refresh(), 160);
    } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };
  const askAi = async () => {
    if (!note.trim() || aiBusy || !boot.value?.ai.configured) return;
    setAiBusy(true); setErr(null);
    try {
      const r = await api.post<{ category: string; confidence: number; reason: string }>(`/api/review/${item.id}/suggest`, { note });
      setAi(r);
      if (r.category) setCat(r.category);
    } catch (e) { setErr(errorText(e)); } finally { setAiBusy(false); }
  };
  const suggestion = item.suggested_category;
  return (
    <div class="col" style={{ gap: 14 }}>
      {t && (
        <div class="col" style={{ gap: 4 }}>
          <div class="row"><h2 class="grow ell" style={{ margin: 0, fontSize: 18, fontWeight: 600 }} title={t.merchant || t.description || undefined}>{t.merchant || t.description || "Transaction"}</h2><span class={`mono ${signClass(t.amount)}`} style={{ fontSize: 18 }}>{money(t.amount)}</span></div>
          <div class="label">{longDate(t.date)} · {item.account_name || "Unknown account"}{t.merchant && t.description !== t.merchant ? ` · ${t.description}` : ""}</div>
          <div class="row" style={{ gap: 8, marginTop: 4 }}><Chip kind={item.reason === "ai_error" ? "neg" : item.reason === "low_confidence" ? "ai" : "warn"}>{REASONS[item.reason] ?? item.reason}</Chip><span class="label">{item.question}</span></div>
        </div>
      )}
      {err && <Banner kind="err">{err}</Banner>}
      {suggestion && (
        <button class="ai-suggest" onClick={() => setCat(suggestion)}>
          <span class="label">AI suggests</span>
          <span class="row" style={{ gap: 8 }}><b style={{ fontSize: 14 }}>{suggestion}</b>{item.suggested_confidence != null && <span class="label">· {Math.round(item.suggested_confidence * 100)}% confident</span>}</span>
        </button>
      )}
      <div class="col" style={{ gap: 8 }}>
        <span class="label">Category</span>
        <div class="cat-chips" role="listbox" aria-label="Categories">
          {[...new Set([suggestion, ...(item.options ?? []), ...(boot.value?.categories.options ?? [])].filter(Boolean))].slice(0, 14).map((o) => <button key={o} role="option" aria-selected={o === cat} class={o === cat ? "on" : ""} onClick={() => setCat(o)}>{o}</button>)}
        </div>
        <select class="sel" style={{ maxWidth: 260 }} aria-label="Other category" value="" onChange={(e) => (e.target as HTMLSelectElement).value && setCat((e.target as HTMLSelectElement).value)}>
          <option value="">Other category…</option>
          {(boot.value?.categories.options ?? []).map((o) => <option key={o} value={o}>{o}</option>)}
        </select>
      </div>
      <Field label="Describe it for the assistant"><textarea class="txt" rows={3} data-dirty={!!note.trim() || undefined} value={note} placeholder="e.g. this was when I ate out with mates"
        onInput={(e) => setNote((e.target as HTMLTextAreaElement).value)}
        onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); askAi(); } }} /></Field>
      <div class="row" style={{ gap: 10, flexWrap: "wrap", alignItems: "center" }}>
        <Button small onClick={askAi} disabled={!note.trim() || aiBusy || !boot.value?.ai.configured}
          reason={!boot.value?.ai.configured ? "Set up a provider in Settings" : "Describe the transaction first"}>
          {aiBusy ? "Asking…" : "Ask the assistant"}
        </Button>
        {ai && (
          <button class="link-btn ai-result" onClick={() => setCat(ai.category)}>
            From your description: <b>{ai.category}</b> · {pct(ai.confidence)}{ai.reason ? ` · ${ai.reason}` : ""}
          </button>
        )}
      </div>
      {rule && (
        <div class="card">
          <b>Make a rule</b>
          <div class="mono">{pattern.toUpperCase()} → {cat || "choose a category"}</div>
          <Check label="Apply to history" checked={applyHistory} onChange={setApplyHistory} />
          <span class="label">The rule also re-categorises earlier uncategorised transactions that match.</span>
        </div>
      )}
      <div class="row">
        <Button kind="primary" disabled={!cat || busy} reason="Choose a category first" onClick={() => act("assign", rule)}>{rule ? "File and make rule" : cat ? `File as ${cat}` : "File"}</Button>
        <Button kind="ghost" class="outlined" onClick={() => setRule(!rule)} aria-pressed={rule}>{rule ? "No rule" : "Make a rule"}</Button>
        <button class="link-btn" disabled={busy} onClick={() => act("skip")}>Skip</button>
      </div>
      {!compact && <div class="label"><span class="kbd">A</span> accept suggestion · <span class="kbd">S</span> skip · <span class="kbd">R</span> make a rule · <span class="kbd">J</span>/<span class="kbd">K</span> move</div>}
    </div>
  );
}

export function PendingPage() {
  const [rows, setRows] = useState<Item[] | null>(null);
  const [filter, setFilter] = useState<string>("all");
  const [q, setQ] = useState("");
  const [sel, setSel] = useState<string | null>(null);
  const [leaving, setLeaving] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const load = async (keep?: string) => {
    try {
      const x = await api.get<{ rows: Item[] }>("/api/review");
      setRows(x.rows);
      setSel((s) => (keep ?? s) && x.rows.some((r) => r.id === (keep ?? s)) ? (keep ?? s) : x.rows[0]?.id ?? null);
    } catch (e) { setErr(errorText(e)); }
  };
  useEffect(() => { load(); }, [boot.value?.version]);
  const shown = useMemo(() => (rows ?? []).filter((r) => (filter === "all" || r.reason === filter) && (!q || `${r.transaction?.merchant ?? ""} ${r.transaction?.description ?? ""}`.toLowerCase().includes(q.toLowerCase()))), [rows, filter, q]);
  const selected = shown.find((r) => r.id === sel) ?? shown[0] ?? null;
  const withSuggestion = (rows ?? []).filter((r) => r.suggested_category);
  const done = async () => {
    // Resolving removes the row with the 120ms ease and selects the next (§11.4).
    const idx = shown.findIndex((r) => r.id === selected?.id);
    const next = shown[idx + 1] ?? shown[idx - 1];
    setLeaving(selected?.id ?? null);
    setTimeout(async () => { setLeaving(null); await load(next?.id); }, 120);
  };
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (el.closest("input, textarea, select, [role=dialog], [role=alertdialog]") || e.ctrlKey || e.metaKey || confirmation.value || popouts.value.length) return;
      const i = shown.findIndex((r) => r.id === selected?.id);
      if (e.key === "j") setSel(shown[Math.min(shown.length - 1, i + 1)]?.id ?? null);
      if (e.key === "k") setSel(shown[Math.max(0, i - 1)]?.id ?? null);
      if (!selected) return;
      if (e.key === "a" && selected.suggested_category) { api.post(`/api/review/${selected.id}/resolve`, { category: selected.suggested_category }).then(() => { toast(`Assigned ${selected.suggested_category}`); done(); setTimeout(() => refresh(), 160); }).catch((x) => toast(errorText(x), undefined, true)); }
      if (e.key === "s") { api.post(`/api/review/${selected.id}/skip`).then(() => { toast("Skipped"); done(); setTimeout(() => refresh(), 160); }).catch((x) => toast(errorText(x), undefined, true)); }
      if (e.key === "r") (document.querySelector(".editor-pane button[aria-pressed]") as HTMLElement)?.click();
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [shown, selected?.id]);
  const acceptAll = () => ask("Accept all suggestions?", `${withSuggestion.length} transaction${withSuggestion.length === 1 ? "" : "s"} will take the category the assistant suggested. Rows without a suggestion stay in the queue.`, `Accept ${withSuggestion.length}`, async () => {
    try { const r = await api.post<{ accepted: number }>("/api/review/accept-all"); await refresh(); toast(`${r.accepted} accepted`); load(); } catch (e) { setErr(errorText(e)); }
  });
  return (
    <div class="page">
      <div class="toolbar pending-toolbar">
        <b>{rows ? `${rows.length} to review` : "Loading"}</b>
        {FILTERS.map(([id, label]) => <button key={id} class={`pill ${filter === id ? "on" : ""}`} onClick={() => setFilter(id)} aria-pressed={filter === id}>{label}</button>)}
        <span class="grow" />
        <input ref={searchRef} class="inp" placeholder="Search by merchant" aria-label="Search by merchant" value={q} onInput={(e) => setQ((e.target as HTMLInputElement).value)} />
        <Button disabled={withSuggestion.length === 0} reason="No row has a suggestion" onClick={acceptAll}>Accept all suggestions</Button>
      </div>
      {err && <div style={{ padding: "8px var(--page-pad)" }}><Banner kind="err">{err}</Banner></div>}
      <div class="panes">
        <div class="queue" role="listbox" aria-label="Review queue">
          {rows === null ? <div style={{ padding: 16 }}><Busy>Loading</Busy></div> : rows.length === 0 ? <Empty>Nothing to assign. New ambiguous transactions appear here.</Empty> : shown.length === 0 ? <Empty>No items match this filter.</Empty> : shown.map((r) => (
            <button key={r.id} role="option" aria-selected={r.id === selected?.id} class={`q-row ${r.id === selected?.id ? "sel" : ""} ${leaving === r.id ? "leaving" : ""}`} onClick={() => setSel(r.id)}>
              <span class="ell">{r.transaction?.merchant || r.transaction?.description || "Transaction"}</span><span class={`mono ${signClass(r.transaction?.amount)}`}>{money(r.transaction?.amount)}</span>
              <span class="label">{longDate(r.transaction?.date)}</span><span class="label right ell">{r.account_name}</span>
              <span class="label ell" style={{ gridColumn: "1 / -1", color: r.suggested_category ? undefined : "var(--dim)" }}>
                {r.suggested_category ? `${r.suggested_category}${r.suggested_confidence != null ? ` · ${Math.round(r.suggested_confidence * 100)}%` : ""}` : (REASONS[r.reason] ?? r.reason)}
              </span>
            </button>
          ))}
        </div>
        <div class="editor-pane" key={selected?.id ?? "none"}>
          {selected ? <ReviewEditor key={selected.id} id={selected.id} row={selected} onDone={done} /> : rows && rows.length === 0 ? <Empty>Nothing to assign. New ambiguous transactions appear here.</Empty> : null}
        </div>
      </div>
    </div>
  );
}
