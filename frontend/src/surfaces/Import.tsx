// Import and inbox (§11.2): drop zone, queue, results, history.
import { signal } from "@preact/signals";
import { useEffect, useRef, useState } from "preact/hooks";
import { api } from "../api";
import { Banner, Busy, Button, Chip, DataGrid, Empty, IconButton, Popout, PopBody, Select } from "../components/ui";
import { longDate, plural, when } from "../format";
import { boot, errorText, refresh, toast, type Pop } from "../state";

export const droppedFiles = signal<File[]>([]);
const ACCEPT = ".csv,.txt,.ofx,.qfx,.xml,.pdf";
const OK = /\.(csv|txt|ofx|qfx|xml|pdf)$/i;

interface QItem { file: File; account: string; status: "waiting" | "importing" | "imported" | "failed"; text?: string; warnings?: string[] }
const size = (n: number) => (n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);

const toBase64 = (file: File) => new Promise<string>((resolve, reject) => {
  const r = new FileReader();
  r.onload = () => resolve(String(r.result).split(",")[1] ?? "");
  r.onerror = () => reject(new Error(`${file.name} could not be read`));
  r.readAsDataURL(file);
});

export function ImportPop({ pop }: { pop: Pop }) {
  const [tab, setTab] = useState<"import" | "history">(pop.props?.tab ?? "import");
  const [queue, setQueue] = useState<QItem[]>([]);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [summary, setSummary] = useState<{ lines: string[]; failed: number } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [scan, setScan] = useState<{ at: string; text: string[]; inbox: string } | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const accounts = boot.value?.accounts ?? [];

  const add = (files: File[]) => {
    const good = files.filter((f) => OK.test(f.name));
    if (good.length < files.length) setErr(`${files.length - good.length} file${files.length - good.length === 1 ? " was" : "s were"} skipped. GridFinance reads .csv, .txt, .ofx, .qfx, .xml and .pdf.`);
    else setErr(null);
    setQueue((q) => [...q, ...good.map((file) => ({ file, account: "", status: "waiting" as const }))]);
    setSummary(null);
  };
  useEffect(() => { if (droppedFiles.value.length) { add(droppedFiles.value); droppedFiles.value = []; } }, [droppedFiles.value]);
  useEffect(() => {
    const h = (e: KeyboardEvent) => { if (e.ctrlKey && e.key.toLowerCase() === "o") { e.preventDefault(); input.current?.click(); } };
    window.addEventListener("keydown", h); return () => window.removeEventListener("keydown", h);
  }, []);

  const run = async () => {
    setBusy(true); setErr(null);
    // Track rows by index: a re-render makes new objects, so identity cannot be matched later.
    const idx = queue.map((q, i) => (q.status === "waiting" || q.status === "failed" ? i : -1)).filter((i) => i >= 0);
    const todo = idx.map((i) => queue[i]);
    setQueue((q) => q.map((x, i) => (idx.includes(i) ? { ...x, status: "importing" } : x)));
    try {
      const files = [];
      for (const q of todo) files.push({ name: q.file.name, data: await toBase64(q.file), account: q.account || null });
      const res = await api.post<{ files: { filename: string; status: string; error: string; text: string; warnings: string[]; summary: any }[] }>("/api/import", { files });
      setQueue((q) => q.map((x, qi) => { const i = idx.indexOf(qi); if (i < 0) return x; const r = res.files[i]; return { ...x, status: r.status === "error" ? "failed" : "imported", text: r.status === "error" ? r.error : r.text, warnings: r.warnings }; }));
      const failed = res.files.filter((r) => r.status === "error").length;
      setSummary({ lines: res.files.map((r) => r.text), failed });
      await refresh();
      if (failed < res.files.length) toast(plural(res.files.length - failed, "file") + " imported");
    } catch (e) {
      setErr(errorText(e)); setQueue((q) => q.map((x) => (x.status === "importing" ? { ...x, status: "failed", text: errorText(e) } : x)));
    } finally { setBusy(false); }
  };
  const doScan = async () => {
    setBusy(true);
    try { const r = await api.post<{ files: { text: string }[]; at: string; inbox: string }>("/api/import/scan", { approve: true }); setScan({ at: r.at, text: r.files.map((f) => f.text), inbox: r.inbox }); await refresh(); } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };
  const waiting = queue.filter((q) => q.status === "waiting" || q.status === "failed").length;
  return (
    <Popout title="Import statements" id={pop.id} width={720} height={560}>
      <div class="tabs" role="tablist" style={{ padding: "0 12px" }}>
        {(["import", "history"] as const).map((t) => <button key={t} role="tab" aria-selected={tab === t} class={`tab ${tab === t ? "on" : ""}`} onClick={() => setTab(t)}>{t === "import" ? "Import" : "History"}</button>)}
      </div>
      {tab === "history" ? <History focus={pop.props?.id} /> : (
        <>
          <PopBody>
            <div class={`dropzone ${over ? "over" : ""}`} tabIndex={0} role="button" aria-label="Drop statements here, or choose files"
              onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={(e) => { e.preventDefault(); setOver(false); add([...(e.dataTransfer?.files ?? [])]); }}
              onClick={() => input.current?.click()} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && input.current?.click()}>
              <b>Drop a statement here, or choose files.</b>
              <span class="label">Reads CSV, OFX, QFX, CAMT.053 XML and PDF statements. The original file is kept.</span>
              <input ref={input} type="file" multiple accept={ACCEPT} style={{ display: "none" }} onChange={(e) => { add([...((e.target as HTMLInputElement).files ?? [])]); (e.target as HTMLInputElement).value = ""; }} />
            </div>
            {err && <Banner kind="err">{err}</Banner>}
            {queue.map((q, i) => (
              <div class="card" key={i} style={{ flexDirection: "row", alignItems: "center", gap: 12, minHeight: 56, flexShrink: 0 }}>
                <div class="grow"><div class="ell" title={q.file.name}>{q.file.name}</div><div class="label">{size(q.file.size)}{q.text ? ` · ${q.text}` : ""}</div>{q.warnings?.map((w) => <div class="label warn" key={w}>{w}</div>)}</div>
                <Select label={`Account for ${q.file.name}`} class="" value={q.account} onChange={(v) => setQueue((x) => x.map((y, k) => (k === i ? { ...y, account: v } : y)))} options={[{ id: "", label: "Auto-detect" }, ...accounts.map((a) => ({ id: a.id, label: a.name }))]} />
                <span style={{ width: 110 }}>{q.status === "waiting" ? <Chip>Waiting</Chip> : q.status === "importing" ? <Busy>Importing</Busy> : q.status === "imported" ? <Chip kind="pos">Imported</Chip> : <Chip kind="neg">Failed</Chip>}</span>
                <IconButton icon="close" label={`Remove ${q.file.name}`} onClick={() => setQueue((x) => x.filter((_, k) => k !== i))} disabled={q.status === "importing"} />
              </div>
            ))}
            {summary && <Banner kind={summary.failed ? "err" : "ok"}><b>{summary.failed ? `${summary.failed} of ${summary.lines.length} failed. Fix the account or the file, then import again.` : "Imported."}</b>{summary.lines.map((s, i) => <div key={i}>{s}</div>)}<button class="link-btn" onClick={() => setTab("history")}>Open import history</button></Banner>}
            <div class="card"><b>Watch folder</b><div class="label">Statements saved to the inbox folder are read when you scan it.</div>
              <div class="row"><code class="mono ell grow" title={scan?.inbox ?? `${boot.value?.data_dir}\\statements\\inbox`}>{scan?.inbox ?? `${boot.value?.data_dir}\\statements\\inbox`}</code><Button small onClick={() => navigator.clipboard?.writeText(scan?.inbox ?? `${boot.value?.data_dir}\\statements\\inbox`).then(() => toast("Copied"))}>Copy</Button><Button small onClick={doScan} disabled={busy}>Scan now</Button></div>
              <div class="label">Checked every {boot.value?.settings.inbox_poll_minutes} minutes while the app is open. {scan ? `Last scan ${when(scan.at)}: ${scan.text.length ? scan.text.join("; ") : "nothing waiting"}.` : ""}</div></div>
          </PopBody>
          <div class="pop-foot"><span class="grow label">Ctrl+O adds files</span><Button kind="primary" disabled={!waiting || busy} reason="Add a file first" onClick={run}>{busy ? "Importing…" : `Import ${plural(waiting, "file")}`}</Button></div>
        </>
      )}
    </Popout>
  );
}

function History({ focus }: { focus?: string }) {
  const [rows, setRows] = useState<any[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState<any | null>(null);
  useEffect(() => { api.get<{ rows: any[] }>("/api/e/imports").then((r) => { const rs = r.rows.sort((a, b) => String(b.imported_at).localeCompare(String(a.imported_at))); setRows(rs); if (focus) setOpen(rs.find((x) => x.id === focus) ?? null); }); }, []);
  const shown = (rows ?? []).filter((r) => !failed || r.status === "error");
  const accName = (id: string) => boot.value?.accounts.find((a) => a.id === id)?.name ?? "";
  if (open) {
    return (
      <PopBody>
        <div><button class="link-btn" onClick={() => setOpen(null)}>Back to history</button></div>
        <div class="card"><b>{open.filename}</b><div class="label">{when(open.imported_at)} · {open.source_type || "unknown type"} · {accName(open.account) || "no account"}</div>
          <div class="stat-strip"><div class="stat"><span class="v">{open.rows_total}</span><span class="l">Read</span></div><div class="stat"><span class="v">{open.rows_new}</span><span class="l">New</span></div><div class="stat"><span class="v">{open.rows_duplicate}</span><span class="l">Duplicates</span></div><div class="stat"><span class="v">{open.rows_skipped}</span><span class="l">Skipped</span></div></div>
          {open.span_start && <div class="label">Covers {longDate(open.span_start)} to {longDate(open.span_end)}</div>}
          {open.error ? <Banner kind="err">{open.error}</Banner> : <Chip kind="pos">{open.status}</Chip>}</div>
      </PopBody>
    );
  }
  return (
    <PopBody>
      <div class="row">{[["All", false], ["Failed", true]].map(([l, f]) => <button key={String(l)} class={`chip ${failed === f ? "ai" : ""}`} style={{ border: 0, cursor: "pointer", height: 24 }} onClick={() => setFailed(f as boolean)}>{l}</button>)}</div>
      {rows === null ? <Busy>Loading</Busy> : <DataGrid tight rows={shown} onRow={setOpen} empty={failed ? "No failed imports." : "No imports yet."} cols={[
        { key: "imported_at", label: "Date", width: "110px", render: (r: any) => when(r.imported_at) },
        { key: "filename", label: "File" },
        { key: "source_type", label: "Type", width: "70px" },
        { key: "account", label: "Account", width: "110px", render: (r: any) => accName(r.account) },
        { key: "rows_new", label: "New", width: "54px", money: true },
        { key: "rows_duplicate", label: "Dupes", width: "60px", money: true },
        { key: "status", label: "Status", width: "80px", render: (r: any) => r.status === "error" ? <Chip kind="neg">Failed</Chip> : <Chip kind="pos">OK</Chip> },
      ]} />}
    </PopBody>
  );
}
