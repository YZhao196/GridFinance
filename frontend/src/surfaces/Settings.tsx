// Settings (§11.3): 200px section list, scrolling pane, changes apply immediately.
import { useEffect, useState } from "preact/hooks";
import { api } from "../api";
import { Banner, Busy, Button, Chip, CommitInput, Field, ModeSeg, Popout, Select, Toggle, ask } from "../components/ui";
import { longDate, money, when } from "../format";
import { boot, errorText, openPop, refresh, run, settingsSection, toast } from "../state";
import { checkForUpdate, checking, openUpdate, update, updateError } from "../updates";

const SECTIONS = ["General", "Accounts", "Feeds", "Assistant", "Categorisation", "Data", "Devices", "Integrations", "Security", "About"] as const;
const patch = (body: Record<string, any>, msg = "Saved") => run(() => api.patch("/api/settings", body), msg);
const copy = (t: string) => navigator.clipboard?.writeText(t).then(() => toast("Copied"));
const Cmd = ({ c }: { c: string }) => <div class="row"><code class="mono grow ell">{c}</code><Button small onClick={() => copy(c)}>Copy</Button></div>;

export function SettingsPage() {
  const sec = settingsSection.value;
  const setSec = (s: string) => (settingsSection.value = s);
  return (
    <div class="page">
      <div class="settings page-settings">
        <nav aria-label="Settings sections">{SECTIONS.map((s) => <button key={s} class={sec === s ? "on" : ""} onClick={() => setSec(s)} aria-current={sec === s ? "page" : undefined}>{s}</button>)}</nav>
        <div class="pane">
          {sec === "General" && <General />}{sec === "Accounts" && <Accounts />}{sec === "Feeds" && <Feeds />}{sec === "Assistant" && <Assistant />}
          {sec === "Categorisation" && <Categorisation />}{sec === "Data" && <Data />}{sec === "Devices" && <Devices />}{sec === "Integrations" && <Integrations />}{sec === "Security" && <Security />}{sec === "About" && <About />}
        </div>
      </div>
    </div>
  );
}

function General() {
  const b = boot.value!, s = b.settings;
  const Row = ({ title, children, help }: { title: string; children: any; help?: string }) => (
    <div class="col" style={{ gap: 6 }}>
      <div class="row"><span class="cell-item" style={{ fontSize: 13 }}>{title}</span></div>
      {children}
      {help && <span class="label">{help}</span>}
    </div>
  );
  return (
    <>
      <h3>General</h3>
      <div class="sec" style={{ fontSize: 12, marginTop: -8 }}>Applies immediately. Every change is saved to the store.</div>
      <Row title="Currency" help={b.has_data ? "Locked because accounts and transactions already exist. Every amount is stored in this currency." : "Choose before you add accounts."}>
        <Select label="Currency" value={s.currency} onChange={(v) => patch({ currency: v })} options={["AUD", "USD", "GBP", "EUR", "NZD", "CAD", "JPY"].map((c) => ({ id: c, label: c }))} class={b.has_data ? "locked" : ""} disabled={b.has_data} />
      </Row>
      <Row title="Default lens" help="The period every canvas opens on. The header switcher changes it for this session.">
        <div class="seg light wide" role="group" aria-label="Default period" style={{ alignSelf: "flex-start" }}>
          {["week", "month", "quarter", "year"].map((l) => <button key={l} class={s.lens === l ? "on" : ""} onClick={() => patch({ lens: l })}>{l[0].toUpperCase() + l.slice(1)}</button>)}
        </div>
      </Row>
      <div class="col" style={{ gap: 4 }}>
        <div class="row"><span class="cell-item" style={{ fontSize: 13 }}>Animations</span><span class="grow" /><Toggle label="" ariaLabel="Animations" checked={s.animate} onChange={(v) => { document.body.classList.toggle("no-anim", !v); patch({ animate: v }); }} /></div>
        <span class="label">Tile moves, number changes and popouts. Turned off automatically when your system asks for reduced motion.</span>
      </div>
      {b.read_only && <Banner kind="warn">Another window has the store open. This one is read-only for now; nothing is written.</Banner>}
      <div style={{ borderTop: "1px solid var(--border-tile)", paddingTop: 16 }}><h3>Notes</h3></div>
      <div class="card" style={{ background: "transparent" }}>{b.notes.length === 0 ? <span class="sec" style={{ fontSize: 12 }}>No notes. Anything the store had to repair on load is listed here with its date.</span> : b.notes.map((n, i) => <div key={i}>{n}</div>)}</div>
    </>
  );
}

function Accounts() {
  const accounts = boot.value!.accounts;
  const [edit, setEdit] = useState<any | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const save = async () => {
    setErr(null);
    try { edit.id ? await api.put(`/api/e/accounts/${edit.id}`, edit) : await api.post("/api/e/accounts", { ...edit, currency: boot.value!.settings.currency }); await refresh(); toast("Saved"); setEdit(null); } catch (e) { setErr(errorText(e)); }
  };
  const remove = (a: any) => ask("Delete this account?", `"${a.name}" will be deleted. An account that still has transactions cannot be deleted.`, "Delete account", async () => { try { await api.del(`/api/e/accounts/${a.id}`); await refresh(); toast("Account deleted"); } catch (e) { toast(errorText(e), undefined, true); } }, true);
  return (
    <>
      <div class="row"><h3 class="grow">Accounts</h3><Button onClick={() => setEdit({ name: "", kind: "transaction", balance: 0 })}>Add account</Button></div>
      {accounts.length === 0 && !edit && <div class="muted">No accounts yet. Add one, then import a statement into it.</div>}
      {accounts.map((a) => {
        const managed = !!a.provider;
        const provider = a.provider === "redbark" ? "Redbark" : a.provider;
        return (
          <div class={`card ${managed ? "is-managed" : ""}`} key={a.id} style={{ flexDirection: "row", alignItems: "center" }}>
            <div class="grow"><b>{a.name}</b> <span class="label">{a.kind} · {a.currency}{a.masked ? ` · ${a.masked}` : ""}</span><div class="mono">{money(a.balance)} <span class="label">{a.balance_as_of ? `as of ${longDate(a.balance_as_of)}` : ""}</span></div></div>
            {managed
              ? <span class="tag">Managed by {provider}</span>
              : <><Button small aria-label={`Edit ${a.name}`} onClick={() => setEdit(a)}>Edit</Button><Button small kind="ghost" aria-label={`Delete ${a.name}`} onClick={() => remove(a)}>Delete</Button></>}
          </div>
        );
      })}
      {edit && (
        <div class="card">
          <b>{edit.id ? "Edit account" : "New account"}</b>
          {err && <Banner kind="err">{err}</Banner>}
          <Field label="Name"><input class="inp" autoFocus value={edit.name} onInput={(e) => setEdit({ ...edit, name: (e.target as HTMLInputElement).value })} /></Field>
          <div class="row"><Field label="Kind" class="grow"><Select label="Kind" value={edit.kind} onChange={(v) => setEdit({ ...edit, kind: v })} options={["transaction", "savings", "credit", "investment", "other"].map((k) => ({ id: k, label: k[0].toUpperCase() + k.slice(1) }))} /></Field>
            <Field label="Balance" class="grow"><input class="inp mono" type="number" step="0.01" value={edit.balance} onInput={(e) => setEdit({ ...edit, balance: Number((e.target as HTMLInputElement).value) })} /></Field></div>
          <div class="row"><Button kind="primary" disabled={!edit.name.trim()} onClick={save}>Save</Button><Button kind="ghost" onClick={() => setEdit(null)}>Cancel</Button></div>
        </div>
      )}
    </>
  );
}

function Secret({ name, label }: { name: string; label: string }) {
  const present = boot.value!.secrets[name];
  const [val, setVal] = useState("");
  const [replacing, setReplacing] = useState(false);
  return (
    <Field label={label} help="Stored encrypted. The value is never shown again.">
      {present && !replacing ? <div class="row"><span class="mono grow">••••••••••••</span><Button small onClick={() => setReplacing(true)}>Replace</Button>
        <Button small kind="ghost" onClick={() => ask("Remove this key?", "The credential is deleted from this computer.", "Remove", async () => { await api.del(`/api/secrets/${name}`); await refresh(); toast("Key removed"); }, true)}>Remove</Button></div>
        : <div class="row"><input class="inp mono grow" type="password" autoComplete="off" value={val} placeholder="Paste a key" onInput={(e) => setVal((e.target as HTMLInputElement).value)} />
          <Button small kind="primary" disabled={!val} onClick={async () => { await api.put(`/api/secrets/${name}`, { value: val }); setVal(""); setReplacing(false); await refresh(); toast("Key saved"); }}>Save</Button></div>}
    </Field>
  );
}

function Feeds() {
  const s = boot.value!.settings;
  const [res, setRes] = useState<{ ok: boolean; text: string; reconnect: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const on = s.enable_bank_sync || s.sheets_enabled;
  const sync = async () => {
    setBusy(true);
    try { setRes(await api.post("/api/sync")); await refresh(); }
    catch (e) { setRes({ ok: false, text: errorText(e), reconnect: false }); }
    finally { setBusy(false); }
  };
  return (
    <>
      <h3>Feeds</h3>
      <div class="sec">Redbark reads your bank accounts and brings transactions in. It never moves money. Redbark is a separate third-party CDR data intermediary; its own privacy policy and consent terms apply.</div>
      <Toggle label="Enable bank sync" checked={s.enable_bank_sync} onChange={(v) => patch({ enable_bank_sync: v, feed_provider: v ? "redbark" : s.feed_provider })} />
      <Secret name="feed_redbark" label="Redbark API key" />
      <Toggle label="Include pending transactions" checked={s.feed_include_pending} onChange={(v) => patch({ feed_include_pending: v })} />

      <div style={{ borderTop: "1px solid var(--border-tile)", paddingTop: 16 }}><h3>Google Sheets</h3></div>
      <div class="sec">Redbark's Saver plan can write transactions to a Google Sheet instead of the API. In Redbark add a Google Sheets destination with the <b>Transactions only</b> layout, share the sheet as <b>Anyone with the link (Viewer)</b>, then paste the link here. The app refreshes it while it is open.</div>
      <Banner kind="warn">A link-shared sheet can be read by anyone who has the link. Use a dedicated transactions-only sheet, do not post the link, and stop sharing it when you stop using this feed.</Banner>
      <Toggle label="Sync from a Google Sheet" checked={s.sheets_enabled} onChange={(v) => patch({ sheets_enabled: v })} />
      <Field label="Sheet link" help="Needs Date, Amount and Account columns; Redbark's Transactions only layout has them. Only https://docs.google.com links are accepted.">
        <CommitInput class="mono" value={s.sheets_url} placeholder="https://docs.google.com/spreadsheets/d/…/edit#gid=0"
          onCommit={(v) => patch({ sheets_url: v.trim() })} />
      </Field>

      <Field label="Refresh every (minutes)" help="Both feeds refresh on this interval while the app is open. An unchanged sheet imports nothing.">
        <CommitInput type="number" value={String(s.feed_poll_minutes)} onCommit={(v) => patch({ feed_poll_minutes: Number(v) || 15 })} />
      </Field>
      <div class="row"><Button disabled={busy || !on} reason="Turn on a feed first" onClick={sync}>{busy ? <Busy>Refreshing</Busy> : "Refresh now"}</Button></div>
      {s.feed_last_sync && <div class="label">Last refreshed: {s.feed_last_sync.replace("T", " ")}</div>}
      {res && (res.reconnect ? <Banner kind="err">Reconnect required. {res.text}</Banner> : <Banner kind={res.ok ? "ok" : "err"}>{res.text}</Banner>)}
    </>
  );
}

const PROVIDERS: [string, string][] = [
  ["anthropic", "Anthropic"],
  ["openai", "OpenAI"],
  ["deepseek", "DeepSeek"],
  ["openrouter", "OpenRouter"],
  ["custom", "Custom (OpenAI-compatible)"],
  ["ollama", "Ollama (local)"],
];
const providerLabel = (id: string) => PROVIDERS.find(([v]) => v === id)?.[1] ?? id;
function Assistant() {
  const b = boot.value!, s = b.settings;
  const [models, setModels] = useState<string[]>([]);
  const [test, setTest] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const local = s.ai_provider === "ollama";
  const custom = s.ai_provider === "custom";
  const listModels = async () => { try { setModels((await api.get<{ models: string[] }>("/api/ai/models")).models); } catch (e) { toast(errorText(e), undefined, true); } };
  return (
    <>
      <h3>Assistant</h3>
      <div class="card"><b>What leaves this computer</b><div class="label">With an external provider, requests include account names and balances, recent income and spending, categories, merchants and any ledger rows the assistant reads. Ollama runs locally. The provider's own privacy terms apply. AI output can be wrong: this is a budgeting tool, not financial advice.</div></div>
      <Banner kind={b.ai.configured ? "ok" : "warn"}>{b.ai.configured ? `Ready: ${b.ai.provider}, ${b.ai.model}.` : b.ai.reason}</Banner>
      <Field label="Provider"><Select label="Provider" value={s.ai_provider} onChange={(v) => patch({ ai_provider: v })} options={[{ id: "", label: "Choose a provider" }, ...PROVIDERS.map(([id, label]) => ({ id, label }))]} /></Field>
      <Field label="Model" help={local ? "List models reads them from your Ollama server." : s.ai_provider ? "List models reads them from the provider with your saved key." : undefined}>
        <div class="row"><div class="grow"><CommitInput value={s.ai_model} placeholder="Model name" onCommit={(v) => patch({ ai_model: v })} /></div>{s.ai_provider && <Button small onClick={listModels}>List models</Button>}</div>
        {models.length > 0 && <div class="row" style={{ flexWrap: "wrap" }}>{models.map((m) => <button key={m} class="chip" style={{ border: 0, cursor: "pointer" }} onClick={() => patch({ ai_model: m })}>{m}</button>)}</div>}
      </Field>
      <Field label="Reasoning effort"><Select label="Effort" value={s.ai_effort} onChange={(v) => patch({ ai_effort: v })} options={[{ id: "", label: "Default" }, ...["low", "medium", "high"].map((e) => ({ id: e, label: e }))]} /></Field>
      <Field label="Base URL" help={custom ? "Required: the OpenAI-compatible endpoint, e.g. https://api.groq.com/openai/v1." : local ? "With or without /v1." : "Leave empty for the provider's own address; set it for a gateway or proxy."}><CommitInput value={s.ai_base_url} onCommit={(v) => patch({ ai_base_url: v })} /></Field>
      {!local && s.ai_provider && <Secret name={`llm_${s.ai_provider}`} label={`${providerLabel(s.ai_provider)} API key`} />}
      <div class="row"><Button disabled={busy || !s.ai_provider} onClick={async () => { setBusy(true); try { setTest(await api.post("/api/ai/test", {})); } catch (e) { setTest({ ok: false, text: errorText(e) }); } finally { setBusy(false); } }}>{busy ? <Busy>Testing</Busy> : "Test key"}</Button>{test && <span class={test.ok ? "pos" : "neg"}>{test.ok ? `Works: ${test.text}` : `Failed: ${test.text}`}</span>}</div>
      <Field label="What the assistant may change" help="Read-only never edits. Ask first shows each change for you to approve. Auto applies changes and audits them."><ModeSeg /></Field>
      <Field label={`Review threshold: ${Math.round(s.review_threshold * 100)}%`} help="Suggestions below this confidence go to Pending.">
        <input type="range" min="0" max="100" step="1" value={Math.round(s.review_threshold * 100)} aria-label="Review threshold" onChange={(e) => patch({ review_threshold: Number((e.target as HTMLInputElement).value) / 100 })} />
      </Field>
      <Toggle label="Allow full SQL queries" checked={s.ai_sql} onChange={(v) => patch({ ai_sql: v })} />
      <div class="label">Off by default for external providers: without it the assistant can read tiles and search, but cannot run an unrestricted SELECT across the whole ledger. Ollama and loopback endpoints can always use it.</div>
      <div><Button onClick={() => openPop("profile", {})}>Edit profile</Button></div>
    </>
  );
}

function Categorisation() {
  const [res, setRes] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  return (
    <>
      <h3>Categorisation</h3>
      <div class="sec">Rules run first, then what you chose before, then the assistant. Anything it cannot settle goes to Pending.</div>
      <div class="row"><Button disabled={busy || !boot.value!.ai.configured} reason={boot.value!.ai.reason ?? undefined} onClick={async () => { setBusy(true); try { const r: any = await api.post("/api/classify"); await refresh(); setRes({ ok: true, text: `${r.rules} by rules, ${r.memory} from memory, ${r.ai} by the assistant, ${r.queued} queued for you.` }); } catch (e) { setRes({ ok: false, text: errorText(e) }); } finally { setBusy(false); } }}>{busy ? <Busy>Classifying</Busy> : "Classify pending now"}</Button><Button onClick={() => openPop("transfers", {})}>Find transfers</Button></div>
      {res && <Banner kind={res.ok ? "ok" : "err"}>{res.text}</Banner>}
      <div class="card"><b>Transfers</b><div class="label">Money moving between your own accounts is not spending or income. Finding transfers shows each pair first; nothing is filed until you confirm.</div></div>
      <div class="row"><button class="link-btn" onClick={() => openPop("peek", { hook: "rules_overview", title: "Categorisation rules" })}>View rules</button></div>
    </>
  );
}

function Data() {
  const b = boot.value!;
  const [revs, setRevs] = useState<any[] | null>(null);
  const load = () => api.get<{ rows: any[] }>("/api/revisions").then((r) => setRevs(r.rows));
  useEffect(() => { load(); }, []);
  const [scan, setScan] = useState<string | null>(null);
  return (
    <>
      <h3>Data</h3>
      <div class="card"><b>Statement inbox</b><Cmd c={`${b.data_dir}\\statements\\inbox`} /><div class="label">Checked every {b.settings.inbox_poll_minutes} minutes.</div>
        <div class="row"><Button small onClick={async () => { try { const r: any = await api.post("/api/import/scan", { approve: true }); await refresh(); setScan(r.files.length ? r.files.map((f: any) => f.text).join("; ") : "Nothing waiting in the inbox."); } catch (e) { setScan(errorText(e)); } }}>Scan now</Button><Button small onClick={() => openPop("import", { tab: "history" })}>Import history</Button></div>{scan && <div class="label">{scan}</div>}</div>
      <Toggle label="Import new inbox files automatically" checked={b.settings.inbox_auto_import} onChange={(v) => patch({ inbox_auto_import: v })} />
      <div class="label">Off by default. The inbox can be written by a cloud-sync or backup client, so a file appearing there is not the same as you asking for it.</div>
      <div class="row" style={{ flexWrap: "wrap" }}><Button onClick={() => openPop("export", {})}>Export all</Button><Button onClick={async () => { try { const r = await api.post<{ file: string }>("/api/export-json"); toast(`Exported to ${r.file}`); } catch (e) { toast(errorText(e), undefined, true); } }}>Export JSON</Button><Button onClick={() => openPop("sql", {})}>Open SQL console</Button><Button onClick={() => openPop("migrate", {})}>Migrate from AFM</Button></div>
      <div class="row"><h3 class="grow">Backups and revisions</h3><Button small onClick={async () => { try { const r = await api.post<{ rows: any[] }>("/api/revisions", { reason: "manual" }); setRevs(r.rows); toast("Revision saved"); } catch (e) { toast(errorText(e), undefined, true); } }}>Take a revision</Button></div>
      {revs === null ? <Busy>Loading</Busy> : revs.length === 0 ? <div class="muted">No revisions yet. One is taken before risky changes.</div> : revs.slice(0, 12).map((r) => (
        <div class="card" key={r.name} style={{ flexDirection: "row", alignItems: "center" }}><div class="grow"><b>{when(r.when)}</b> <Chip>{r.reason}</Chip><div class="label">{Math.round(r.size / 1024)} KB</div></div>
          <Button small onClick={() => ask("Restore this revision?", `The store goes back to ${when(r.when)}. The present state is kept as a revision first, so this can be undone.`, "Restore", async () => { try { await api.post("/api/revisions/restore", { name: r.name }); await refresh(); toast("Restored"); load(); } catch (e) { toast(errorText(e), undefined, true); } })}>Restore</Button></div>
      ))}
    </>
  );
}

function Devices() {
  const l = boot.value!.layout;
  const ts = l.tailscale;
  const [key, setKey] = useState<string | null>(null);
  const [paste, setPaste] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<string | null>(null);
  const setLayout = (body: Record<string, any>, msg = "Saved") => run(() => api.post("/api/layout", body), msg);
  const sync = async (host?: string) => {
    setBusy(true);
    try { const r = await api.post<{ text: string }>("/api/layout/sync", host ? { host } : {}); setResult(r.text); await refresh(); }
    catch (e) { setResult(errorText(e)); }
    finally { setBusy(false); }
  };
  return (
    <>
      <h3>Devices</h3>
      <div class="sec">Sync canvas layouts — tile positions, sizes and per-tile settings — between your own devices over Tailscale. The ledger, statements, AI keys and credentials stay on this computer; only the layout crosses the tailnet.</div>
      <div class="card">
        <b>Tailscale</b>
        {!ts.installed
          ? <Banner kind="warn">Tailscale is not installed. Install it from tailscale.com/download and sign in on every device you want to sync.</Banner>
          : !ts.running
            ? <Banner kind="warn">{ts.error || "Tailscale is installed but not connected. Open it and sign in."}</Banner>
            : <div class="label">Connected as {ts.name} · {ts.ip}</div>}
      </div>
      <Toggle label="Sync layouts on this tailnet" checked={l.enabled} onChange={(v) => setLayout({ enabled: v }, v ? "Layout sync is on" : "Layout sync is off")} />
      {l.enabled && l.address && <div class="label">Listening on {l.address}. Every device uses the same port and sync key.</div>}
      {l.error && <Banner kind="err">{l.error}</Banner>}
      <Field label="Port" help="The same port on every device. The default is 8767."><CommitInput type="number" value={String(l.port)} onCommit={(v) => setLayout({ port: Number(v) || l.port })} /></Field>
      <Field label="Listen address" help="Leave empty to use this device's Tailscale address. Only a Tailscale address or loopback is accepted, so the listener cannot reach a home network or the internet."><CommitInput value={l.host} placeholder={ts.ip || "100.x.y.z"} onCommit={(v) => setLayout({ host: v.trim() })} /></Field>
      <Field label="Device name" help="How this device appears on the others."><CommitInput value={l.device.name} onCommit={(v) => setLayout({ device_name: v.trim() })} /></Field>

      <div style={{ borderTop: "1px solid var(--border-tile)", paddingTop: 16 }}><h3>Pairing</h3></div>
      <div class="sec">Turn sync on here, copy this device's key, then paste it on the other device. Both devices must hold the same key; rotating it unpairs every device until you paste the new key.</div>
      {l.key_present
        ? <div class="row"><Button small onClick={async () => { try { setKey(key ? null : (await api.get<{ key: string }>("/api/layout/key")).key); } catch (e) { toast(errorText(e), undefined, true); } }}>{key ? "Hide key" : "Show key"}</Button>
          <Button small kind="ghost" onClick={() => ask("Rotate the sync key?", "Every other device must be paired with the new key before it can sync again.", "Rotate key", async () => { try { const r = await api.post<{ key: string }>("/api/layout/key/rotate"); setKey(r.key); await refresh(); toast("Key rotated"); } catch (e) { toast(errorText(e), undefined, true); } }, true)}>Rotate key</Button></div>
        : <div class="row"><Button small onClick={async () => { try { setKey((await api.get<{ key: string }>("/api/layout/key")).key); await refresh(); } catch (e) { toast(errorText(e), undefined, true); } }}>Generate key</Button></div>}
      {key && <Cmd c={key} />}
      <Field label="Use another device's key" help="Paste the key shown on the first device. It is stored encrypted like every other credential.">
        <div class="row"><input class="inp mono grow" type="password" autoComplete="off" value={paste} placeholder="Paste a key" onInput={(e) => setPaste((e.target as HTMLInputElement).value)} />
          <Button small disabled={!paste.trim()} onClick={async () => { setPaste(""); await setLayout({ key: paste.trim(), enabled: true }, "Paired"); }}>Pair</Button></div>
      </Field>

      <div style={{ borderTop: "1px solid var(--border-tile)", paddingTop: 16 }}><h3>Devices on this tailnet</h3></div>
      {ts.peers.length === 0
        ? <div class="muted">No other Tailscale devices are visible. Start Tailscale on the other device and refresh.</div>
        : ts.peers.map((p) => (
          <div class="card" key={p.id} style={{ flexDirection: "row", alignItems: "center" }}>
            <div class="grow"><b>{p.name}</b> <span class="label">{p.os} · {p.ip} · {p.online ? "online" : "offline"}</span></div>
            <Button small disabled={!l.enabled || !p.online || busy} onClick={() => sync(p.ip)}>Sync</Button>
          </div>
        ))}
      <div class="row"><Button disabled={!l.enabled || busy} reason="Turn on layout sync first" onClick={() => sync()}>{busy ? <Busy>Syncing</Busy> : "Sync with every device"}</Button></div>
      <div class="label">The newer edit wins per canvas; a canvas deleted on one device stays deleted. Canvas order is local to each device.</div>
      {result && <Banner>{result}</Banner>}
      {l.last && <div class="label">Last sync: {l.last.replace("T", " ")}</div>}
    </>
  );
}

function Integrations() {
  return (
    <>
      <h3>Integrations</h3>
      <div class="card"><b>Bank-feed API</b><div class="label">Loopback only, read-only, PIN-gated.</div><Cmd c="python -m finance_tool.httpapi" /><div class="label">Serves on http://127.0.0.1:8000. The app does not start or supervise it.</div></div>
      <div class="card"><b>Assistant bridge</b><div class="label">Lets another assistant read the ledger or ask the finance assistant. Requires the PIN and always honours the write switch.</div><Cmd c="python -m finance_tool.assistant_api" /><div class="label">Serves on http://127.0.0.1:8765.</div></div>
      <div class="card"><b>MCP server</b><div class="label">stdio. <code>ask_finance_assistant</code> delegates to the finance assistant.</div><Cmd c="python -m finance_tool.mcp_server" /></div>
    </>
  );
}

function Security() {
  const secrets = boot.value!.secrets;
  const names: Record<string, string> = { llm_anthropic: "Anthropic key", llm_openai: "OpenAI key", llm_deepseek: "DeepSeek key", llm_openrouter: "OpenRouter key", feed_redbark: "Redbark key", layout_sync: "Layout sync key", app_pin_hash: "PIN" };
  const [cur, setCur] = useState(""), [pin, setPin] = useState(""), [again, setAgain] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const hasPin = secrets.app_pin_hash;
  const valid = /^\d{8,32}$/.test(pin) && pin === again;
  const setPinNow = async (remove = false) => {
    setErr(null);
    try { await api.post("/api/pin", { pin: remove ? "" : pin, current: cur }); setCur(""); setPin(""); setAgain(""); await refresh(); toast(remove ? "PIN removed" : "PIN saved"); } catch (e) { setErr(errorText(e)); }
  };
  return (
    <>
      <h3>Security</h3>
      <div class="card"><b>Credentials on this computer</b>{Object.entries(secrets).filter(([, v]) => v).map(([k]) => <div key={k}>{names[k] ?? k}</div>)}{!Object.values(secrets).some(Boolean) && <div class="muted">None stored.</div>}</div>
      <Button kind="danger" disabled={!Object.entries(secrets).some(([k, v]) => v && k !== "app_pin_hash")} onClick={() => ask("Clear all secrets?", "Every stored API key is deleted from this computer. Your PIN is kept.", "Clear secrets", async () => { await api.del("/api/secrets"); await refresh(); toast("Secrets cleared"); }, true)}>Clear all secrets</Button>
      <h3>{hasPin ? "Change PIN" : "Set a PIN"}</h3>
      <div class="sec">The PIN protects the assistant bridge and bank-feed API. It is salted and hashed with PBKDF2 and never shown. Five wrong attempts lock the bridges for five minutes. On Windows, API keys and the PIN hash are encrypted with your Windows account (DPAPI).</div>
      {boot.value!.secrets_broken.length > 0 && <Banner kind="err">Some stored credentials could not be decrypted on this Windows account. Re-enter them below or in Assistant / Feeds.</Banner>}
      {boot.value!.secrets_plain.length > 0 && <Banner kind="warn">Some credentials were stored with the non-Windows development fallback and are not encrypted. Re-enter them on Windows or remove them.</Banner>}
      {err && <Banner kind="err">{err}</Banner>}
      {hasPin && <Field label="Current PIN"><input class="inp" type="password" inputMode="numeric" value={cur} onInput={(e) => setCur((e.target as HTMLInputElement).value)} /></Field>}
      <div class="row"><Field label="New PIN" class="grow" help="8 to 32 digits"><input class="inp" type="password" inputMode="numeric" value={pin} onInput={(e) => setPin((e.target as HTMLInputElement).value)} /></Field>
        <Field label="Repeat PIN" class="grow" error={again && pin !== again ? "The PINs do not match." : null}><input class="inp" type="password" inputMode="numeric" value={again} onInput={(e) => setAgain((e.target as HTMLInputElement).value)} /></Field></div>
      <div class="row"><Button kind="primary" disabled={!valid} reason="Enter the same 8 to 32 digits twice" onClick={() => setPinNow()}>{hasPin ? "Change PIN" : "Set PIN"}</Button>
        {hasPin && <Button kind="ghost" onClick={() => ask("Remove the PIN?", "The assistant bridge will refuse to start without a PIN.", "Remove PIN", () => setPinNow(true), true)}>Remove PIN</Button>}</div>
    </>
  );
}

function About() {
  const b = boot.value!, s = b.settings;
  return (
    <>
      <h3>About</h3>
      <div class="card"><div><b>GridFinance</b> {b.app_version}</div><div class="label">A local-first budgeting app. The ledger, statements and exports are stored on this computer. When you configure an external AI provider, Redbark or Google Sheets, the data needed for those requests leaves this computer — see PRIVACY.md.</div></div>
      {b.data_warning && <Banner kind="warn">{b.data_warning}</Banner>}
      {b.secrets_broken.length > 0 && <Banner kind="err">Some stored credentials could not be decrypted on this Windows account. Re-enter them in Assistant, Feeds or Security.</Banner>}
      {b.secrets_plain.length > 0 && <Banner kind="warn">Some credentials use the non-Windows development fallback and are not encrypted. Re-enter them on Windows or remove them.</Banner>}
      <div class="card">
        <b>Updates</b>
        <div class="label">Checks api.github.com for the latest published release. No personal data is sent, and the app never downloads or installs anything itself.</div>
        <div class="row">
          <Toggle label="Check for updates automatically" checked={s.update_checks} onChange={(v) => patch({ update_checks: v })} />
          <span class="grow" />
          <Button small disabled={checking.value} onClick={async () => {
            const info = await checkForUpdate();
            if (info?.available) toast(`Version ${info.latest} is available`);
            else if (info?.reason) toast(info.reason);
            else if (info) toast("You are up to date");
          }}>{checking.value ? <Busy>Checking</Busy> : "Check now"}</Button>
        </div>
        {update.value?.available && update.value.latest !== s.update_dismissed && (
          <div class="row"><span class="grow">Version {update.value.latest} is available.</span>
            <Button small onClick={() => openUpdate(update.value!)}>Download</Button></div>
        )}
        {updateError.value && <div class="label">{updateError.value}</div>}
      </div>
      <div class="card"><b>Not financial advice</b><div class="label">GridFinance is a budgeting tool, not a financial adviser. Figures, forecasts and AI output may be wrong; verify before acting. Nothing here is a recommendation to buy, sell or borrow.</div></div>
      <div class="card"><b>Data directory</b><Cmd c={b.data_dir} /></div>
      <div class="card"><b>Privacy and legal</b><div class="label">PRIVACY.md, TERMS.md and THIRD_PARTY_NOTICES.md are installed beside the app. The notices list the open-source components and their licences.</div></div>
      <div class="card"><b>Documents</b><div class="label">README.md, CHANGELOG.md, BACKEND.md, FRONTEND.md, ASSISTANT_API.md and design-doc.md sit beside the app.</div></div>
    </>
  );
}
