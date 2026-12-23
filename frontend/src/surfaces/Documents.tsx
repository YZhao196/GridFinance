// The Documents page: the papers worth keeping, and what expires when.
import { useEffect, useRef, useState } from "preact/hooks";
import { api } from "../api";
import { incoming } from "../assistant/store";
import { Banner, Busy, Button, Empty, Field, PopBody, Popout, ask } from "../components/ui";
import { ACCEPT, CATEGORIES, readBase64, refusal, sizeText, type DocFile } from "../files";
import { longDate, plural } from "../format";
import { boot, closePop, errorText, openPop, refresh, requestClose, toast, type Pop } from "../state";
import "./documents.css";

export const openFile = (id: string) => api.post(`/api/files/${id}/open`).catch((e) => toast(errorText(e), undefined, true));

const lapse = (d: DocFile) =>
  d.days_left === null ? "" : d.days_left < 0 ? "Expired" : d.days_left === 0 ? "Expires today" : d.days_left <= 30 ? `Expires in ${plural(d.days_left, "day")}` : "";

export function DocumentsPage() {
  const [files, setFiles] = useState<DocFile[] | null>(null);
  const [error, setError] = useState("");
  const [q, setQ] = useState("");
  const [category, setCategory] = useState("");
  const [bin, setBin] = useState(false);
  const [adding, setAdding] = useState(false);
  const [over, setOver] = useState(false);
  const pick = useRef<HTMLInputElement>(null);
  const load = () => api.get<{ files: DocFile[] }>("/api/files").then((r) => { setFiles(r.files); setError(""); }).catch((e) => setError(errorText(e)));
  useEffect(() => { load(); }, [boot.value?.version]);

  const changed = async () => { await refresh().catch(() => {}); await load(); };
  const patch = async (d: DocFile, body: object) => {
    try { await api.patch(`/api/files/${d.id}`, body); } catch (e) { toast(errorText(e), undefined, true); }
    await changed();
  };
  const add = async (list: File[]) => {
    const problem = refusal(list);
    if (problem) { toast(problem, undefined, true); return; }
    setAdding(true);
    const added: (DocFile & { duplicate: boolean })[] = [];
    try {
      for (const f of list) added.push(await api.post("/api/files", { name: f.name, data: await readBase64(f) }));
    } catch (e) { toast(errorText(e), undefined, true); }
    setAdding(false);
    await changed();
    if (added.length === 1 && added[0].duplicate) toast("That file is already in Documents");
    else if (added.length === 1) openPop("document", { file: added[0] }); // name and date it while it is in mind
    else if (added.length) toast(`${added.length} documents added`);
  };
  const remove = async (d: DocFile) => {
    await patch(d, { deleted: true });
    toast("Moved to the bin for 30 days", () => patch(d, { deleted: false }));
  };
  const destroy = (d: DocFile) => ask("Delete this file for good?", `"${d.name}" cannot be recovered afterwards.`, "Delete for good", async () => {
    try { await api.del(`/api/files/${d.id}`); } catch (e) { toast(errorText(e), undefined, true); }
    await changed();
  }, true);
  const askAbout = (d: DocFile) => {
    incoming.value = [{ id: d.id, name: d.name, size: d.size }];
    openPop("chat", {});
  };

  const all = files ?? [];
  const binned = all.filter((d) => d.deleted_at);
  const live = all.filter((d) => !d.deleted_at);
  const needle = q.trim().toLowerCase();
  const shown = (bin ? binned : live).filter((d) => (!category || d.category === category) && `${d.name} ${d.note}`.toLowerCase().includes(needle));
  const soon = live.filter((d) => lapse(d) && d.days_left! >= -30); // as Notifications counts it

  return (
    <div class={`page docs ${over ? "over" : ""}`}
      onDragOver={(e) => { if (e.dataTransfer?.types.includes("Files")) { e.preventDefault(); e.stopPropagation(); setOver(true); } }}
      onDragLeave={(e) => { if (!(e.currentTarget as Node).contains(e.relatedTarget as Node)) setOver(false); }}
      onDrop={(e) => { if (!e.dataTransfer?.files.length) return; e.preventDefault(); e.stopPropagation(); setOver(false); add([...e.dataTransfer.files]); }}>
      <div class="toolbar docs-toolbar">
        <input class="inp" placeholder="Search names and notes" aria-label="Search documents" value={q} onInput={(e) => setQ((e.target as HTMLInputElement).value)} />
        <select class="sel" aria-label="Category" value={category} onChange={(e) => setCategory((e.target as HTMLSelectElement).value)}>
          <option value="">All categories</option>
          {CATEGORIES.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
        {(bin || binned.length > 0) && <button class={`pill ${bin ? "on" : ""}`} aria-pressed={bin} onClick={() => setBin(!bin)}>Bin ({binned.length})</button>}
        <span class="grow" />
        <Button small kind="primary" disabled={adding} onClick={() => pick.current?.click()}>{adding ? "Adding…" : "Add files"}</Button>
        <input ref={pick} type="file" multiple hidden accept={ACCEPT} onChange={(e) => { const el = e.target as HTMLInputElement; add([...(el.files ?? [])]); el.value = ""; }} />
      </div>
      <div class="docs-body">
        {boot.value?.data_warning && <Banner kind="warn">{boot.value.data_warning} Documents you add here are stored there too.</Banner>}
        {error && <Banner kind="err" action={<Button small onClick={load}>Retry</Button>}>{error}</Banner>}
        {!bin && soon.length > 0 && <Banner kind="warn">{plural(soon.length, "document")} expired or expiring within 30 days.</Banner>}
        {files === null && !error && <Busy>Loading documents</Busy>}
        {files !== null && shown.length === 0 && (
          <Empty>{bin ? "The bin is empty." : live.length ? "No document matches." : "Keep tax papers, insurance, receipts and warranties here. Add files, or drop them on this page."}</Empty>
        )}
        {shown.map((d) => (
          <div class="doc-row" key={d.id}>
            <div class="doc-main">
              {d.available
                ? <button class="doc-name" title="Open" onClick={() => openFile(d.id)}>{d.name}</button>
                : <span class="doc-name gone">{d.name}</span>}
              <small>{[d.category, d.doc_date && `dated ${longDate(d.doc_date)}`, d.expires && `expires ${longDate(d.expires)}`, sizeText(d.size), !d.available && "file missing from the data folder"].filter(Boolean).join(" · ")}</small>
              {d.note && <small>{d.note}</small>}
            </div>
            {lapse(d) && <span class={`doc-lapse ${d.days_left! < 0 ? "neg" : "warn"}`}>{lapse(d)}</span>}
            <div class="doc-acts">
              {bin ? (
                <>
                  <Button small onClick={() => patch(d, { deleted: false })}>Restore</Button>
                  <Button small kind="ghost" onClick={() => destroy(d)}>Delete for good</Button>
                </>
              ) : (
                <>
                  <Button small kind="ghost" disabled={!d.available} onClick={() => askAbout(d)}>Ask AI</Button>
                  <Button small kind="ghost" onClick={() => openPop("document", { file: d })}>Edit</Button>
                  <Button small kind="ghost" onClick={() => remove(d)}>Delete</Button>
                </>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

/** Name, category and dates of one document; also how a chat attachment is kept. */
export function DocumentPop({ pop }: { pop: Pop }) {
  const file: Partial<DocFile> & { id: string; name: string } = pop.props.file;
  const keep = !!pop.props.keep;
  const start = { name: file.name, category: file.category || "Other", date: file.doc_date ?? "", expires: file.expires ?? "", note: file.note ?? "" };
  const [form, setForm] = useState(start);
  const [busy, setBusy] = useState(false);
  const set = (key: keyof typeof start) => (e: Event) => setForm((f) => ({ ...f, [key]: (e.target as HTMLInputElement).value }));
  const dirty = JSON.stringify(form) !== JSON.stringify(start) || undefined;
  const save = async () => {
    setBusy(true);
    try {
      await api.patch(`/api/files/${file.id}`, { ...form, ...(keep ? { kept: true } : {}) });
      toast(keep ? "Kept in Documents" : "Saved");
      closePop(pop.id); // saved, so nothing to ask about
      await refresh();
    } catch (e) { toast(errorText(e), undefined, true); setBusy(false); }
  };
  return (
    <Popout title={keep ? "Keep in Documents" : "Edit document"} id={pop.id} width={440}
      foot={<><Button kind="primary" disabled={busy || !form.name.trim()} onClick={save}>{keep ? "Keep" : "Save"}</Button><Button kind="ghost" onClick={() => requestClose(pop.id)}>Cancel</Button></>}>
      <PopBody style={{ gap: 12 }}>
        <Field label="Name"><input class="inp" value={form.name} data-dirty={dirty} onInput={set("name")} /></Field>
        <Field label="Category"><select class="sel" value={form.category} data-dirty={dirty} onChange={set("category")}>{CATEGORIES.map((c) => <option key={c} value={c}>{c}</option>)}</select></Field>
        <Field label="Date on the document"><input class="inp" type="date" value={form.date} data-dirty={dirty} onInput={set("date")} /></Field>
        <Field label="Expires or renews" help="You are reminded 30 days before."><input class="inp" type="date" value={form.expires} data-dirty={dirty} onInput={set("expires")} /></Field>
        <Field label="Note"><textarea class="txt" rows={3} value={form.note} data-dirty={dirty} onInput={set("note")} /></Field>
      </PopBody>
    </Popout>
  );
}
