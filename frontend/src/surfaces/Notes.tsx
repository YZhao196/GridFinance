import { useEffect, useState } from "preact/hooks";
import { api } from "../api";
import { Button, Markdown, Popout, PopBody, ask } from "../components/ui";
import { errorText, refresh, toast, type Pop } from "../state";

interface Note { id: string; title: string; body: string; order: number }
const DRAFT = "__draft";

/** The notepad: tabs, a markdown editor and a Preview toggle (§6.3). Also used in a popout. */
export function NotesEditor({ compact, focusId }: { compact?: boolean; version?: number; focusId?: string }) {
  const [notes, setNotes] = useState<Note[] | null>(null);
  const [cur, setCur] = useState<string | null>(focusId ?? null);
  const [preview, setPreview] = useState(false);
  const [renaming, setRenaming] = useState<string | null>(null);
  const [draft, setDraft] = useState("");

  const load = async (select?: string) => {
    try {
      let rows = (await api.get<{ rows: Note[] }>("/api/e/notes")).rows;
      if (!rows.length) {
        // An empty notepad is one blank tab, never a vanished tile (§8); it is only saved once edited.
        rows = [{ id: DRAFT, title: "Untitled", body: "", order: 0 }];
      }
      rows.sort((a, b) => a.order - b.order || a.title.localeCompare(b.title));
      setNotes(rows);
      setCur((c) => select ?? (c && rows.some((r) => r.id === c) ? c : rows[0].id));
    } catch (e) { toast(errorText(e)); }
  };
  useEffect(() => { load(focusId); }, []);
  if (!notes) return <div class="tile-nodata"><span class="spin" /></div>;
  const note = notes.find((n) => n.id === cur) ?? notes[0];
  const patch = async (id: string, body: Partial<Note>, reload = false) => {
    setNotes((ns) => ns!.map((n) => (n.id === id ? { ...n, ...body } : n)));
    try {
      if (id === DRAFT) { const n = await api.post<Note>("/api/e/notes", { title: "Untitled", body: "", order: 0, ...body }); await load(n.id); refresh(); return; }
      await api.put(`/api/e/notes/${id}`, body); if (reload) await load(); refresh(); } catch (e) { toast(errorText(e)); }
  };
  const add = async () => { const n = await api.post<Note>("/api/e/notes", { title: "Untitled", body: "", order: notes.length }); await load(n.id); setPreview(false); };
  const del = (n: Note) => ask("Delete this note?", `"${n.title || "Untitled"}" and its text will be deleted.`, "Delete note", async () => { if (n.id !== DRAFT) await api.del(`/api/e/notes/${n.id}`); await load(); refresh(); }, true);
  return (
    <div class="note-body" style={{ gap: 6 }}>
      <div class="tabs" role="tablist" aria-label="Notes" onKeyDown={(e) => {
        if (e.key === "ArrowRight" || e.key === "ArrowLeft") { const i = notes.findIndex((n) => n.id === note.id); const nx = notes[(i + (e.key === "ArrowRight" ? 1 : notes.length - 1)) % notes.length]; setCur(nx.id); }
      }}>
        {notes.map((n) => renaming === n.id ? (
          <input key={n.id} class="inp" autoFocus style={{ width: 120, height: 32 }} value={draft} aria-label="Note title" onInput={(e) => setDraft((e.target as HTMLInputElement).value)}
            onBlur={() => { setRenaming(null); if (draft.trim() && draft !== n.title) patch(n.id, { title: draft.trim() }); }}
            onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); if (e.key === "Escape") { e.stopPropagation(); setRenaming(null); } }} />
        ) : (
          <button key={n.id} role="tab" aria-selected={n.id === note.id} class={`tab ${n.id === note.id ? "on" : ""}`} onClick={() => setCur(n.id)}
            onDblClick={() => { setRenaming(n.id); setDraft(n.title); }} onContextMenu={(e) => { e.preventDefault(); del(n); }} title="Double-click to rename, right-click to delete">{n.title || "Untitled"}</button>
        ))}
        <button class="tab" aria-label="New note" title="New note" onClick={add}>+</button>
      </div>
      <div class="row"><Button small kind="ghost" onClick={() => setPreview(!preview)} aria-pressed={preview}>{preview ? "Edit" : "Preview"}</Button><span class="grow" /><Button small kind="ghost" onClick={() => del(note)}>Delete note</Button></div>
      {preview ? <div class="scroll-y" style={{ flex: 1 }}><Markdown text={note.body || "_Empty note._"} /></div>
        : <textarea key={note.id} aria-label="Note text" defaultValue={note.body} placeholder="Write in markdown" onBlur={(e) => { const v = (e.target as HTMLTextAreaElement).value; if (v !== note.body) patch(note.id, { body: v }); }} />}
    </div>
  );
}

export function NotesPop({ pop }: { pop: Pop }) {
  return (
    <Popout title="Notepad" id={pop.id} width={620} height={520}>
      <PopBody style={{ flex: 1 }}><NotesEditor focusId={pop.props?.id} /></PopBody>
    </Popout>
  );
}
