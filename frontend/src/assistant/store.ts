// One conversation, shared by the tile and the drawer, so they cannot disagree and a run
// survives the drawer closing.
import { signal } from "@preact/signals";
import { api } from "../api";
import { readBase64 } from "../files";
import { boot, errorText, refresh, toast } from "../state";
import { noteTitle, type ChatMsg } from "./parts";

export interface Overview {
  net_worth: number; spent: number; spent_before: number;
  due: { count: number; total: number }; overdue: { count: number; total: number };
  uncategorised: number; accounts: number; transactions: number; since: string | null;
  local: boolean; profile: boolean;
}
export interface Change { id: string; tool: string; label: string; at: string | null; call_id: string }
/** A file going with a message: a new one from this computer, or one the app already has. */
export interface Attach { name: string; size: number; id?: string; file?: File }
/** Files handed to the drawer from elsewhere, such as the Documents page. */
export const incoming = signal<Attach[]>([]);
const ASK_ABOUT = "Please look at the attached file.";

export const msgs = signal<ChatMsg[]>([]);
export const total = signal(0);
export const busy = signal(false);
export const stopping = signal(false);
/** ``saved`` is the id the question was stored under, when the server got that far. */
export const failed = signal<{ error: string; text: string; context?: string; att: Attach[]; saved?: string } | null>(null);
export const overview = signal<Overview | null>(null);
export const changes = signal<Change[]>([]);

type History = { total: number; messages: ChatMsg[] };
let limit = 60;
let running: AbortController | null = null;

const history = () => api.get<History>(`/api/chat?limit=${limit}`);
const show = (h: History) => { msgs.value = h.messages; total.value = h.total; };
const report = (e: unknown) => toast(errorText(e), undefined, true);

export async function load() {
  if (running) return; // the run in progress owns the transcript
  try { const h = await history(); if (!running) show(h); } catch (e) { report(e); }
}
export function loadEarlier() { limit += 60; return load(); }

export async function loadSide() {
  try {
    const [o, c] = await Promise.all([api.get<Overview>("/api/ai/overview"), api.get<{ changes: Change[] }>("/api/ai/changes")]);
    overview.value = o; changes.value = c.changes;
  } catch { /* the chat works without the figures */ }
}

export async function send(text: string, context?: string, att: Attach[] = []) {
  const message = text.trim() || (att.length ? ASK_ABOUT : "");
  if (!message || busy.value) return;
  const before = total.value;
  const ctrl = new AbortController();
  running = ctrl; busy.value = true; failed.value = null;
  const shown = att.map((a) => ({ id: a.id ?? "", name: a.name, size: a.size, kept: false, available: false }));
  msgs.value = [...msgs.value.filter((m) => m.id !== SENDING), { id: SENDING, role: "user", content: message, thinking: "", tool_calls: [], files: shown }];
  // Each step is saved as it finishes, so reading the history shows the work as it happens.
  const poll = setInterval(async () => {
    try { const h = await history(); if (running === ctrl && h.total > before) show(h); } catch { /* the send reports failures */ }
  }, 900);
  try {
    const files = await Promise.all(att.filter((a) => !a.id).map(async (a) => ({ name: a.name, data: await readBase64(a.file!) })));
    const file_ids = att.flatMap((a) => (a.id ? [a.id] : []));
    const h = await api.post<History>("/api/chat", { message, context, files, file_ids }, ctrl.signal);
    if (running === ctrl) show(h);
  } catch (e) {
    clearInterval(poll);
    const h = await history().catch(() => null);
    if (h && running === ctrl) show(h);
    const saved = h && h.total > before ? [...h.messages].reverse().find((m) => m.role === "user")?.id : undefined;
    if (!ctrl.signal.aborted) failed.value = { error: errorText(e), text: message, context, att, saved };
  } finally {
    clearInterval(poll);
    if (running === ctrl) { running = null; busy.value = false; stopping.value = false; }
    await refresh().catch(() => {});
    loadSide();
  }
}

export async function stop() {
  const ctrl = running;
  if (!ctrl || stopping.value) return;
  stopping.value = true;
  // The server winds the run up and answers the send, so its transcript is the real one.
  try { await api.post("/api/chat/stop"); }
  catch (e) { report(e); ctrl.abort(); }
}

/** A question the server never received exists only on screen. */
const SENDING = "sending";
const dropUnsent = () => { msgs.value = msgs.value.filter((m) => m.id !== SENDING); };

/** Drop a message and everything after it. */
export async function truncate(from: string): Promise<boolean> {
  if (from === SENDING) { dropUnsent(); return true; }
  try { show(await api.post<History>("/api/chat/truncate", { from })); return true; }
  catch (e) { report(e); return false; }
}

export async function remove(ids: string[]) {
  if (ids.includes(SENDING)) { dropUnsent(); failed.value = null; return; }
  try { for (const id of ids) show(await api.del<History>(`/api/chat/${id}`)); }
  catch (e) { report(e); await load(); }
}

export async function retryFailed() {
  const f = failed.value;
  if (!f) return;
  // A stored question is still in the transcript; sending it again would double it. It is
  // found by id: every message with only files reads the same.
  let att = f.att;
  const asked = msgs.value.find((m) => m.id === f.saved);
  if (asked) {
    // The server kept its files too: send those rather than upload them again.
    const files = (asked.files ?? []).filter((x) => x.available);
    if (files.length) att = files.map(({ id, name, size }) => ({ id, name, size }));
    if (!(await truncate(asked.id))) return;
  }
  await send(f.text, f.context, att);
}

export async function newChat() {
  try { await api.del("/api/chat"); msgs.value = []; total.value = 0; failed.value = null; toast("New chat"); }
  catch (e) { report(e); }
}

export async function undoChange(id: string) {
  try { await api.post("/api/proposals/undo", { id }); toast("Change undone"); }
  catch (e) { report(e); }
  await refresh().catch(() => {});
  await loadSide();
}

export async function decide(ids: string[], verb: "approve" | "reject") {
  let done = 0, undoId: string | undefined, problem = "";
  for (const id of ids) {
    try { undoId = (await api.post<{ undo_id?: string }>(`/api/proposals/${id}/${verb}`)).undo_id; done++; }
    catch (e) { problem = errorText(e); }
  }
  await refresh().catch(() => {});
  await loadSide();
  if (problem) toast(`${done} of ${ids.length} done. ${problem}`, undefined, true);
  else if (verb === "reject") toast(done === 1 ? "Change dismissed" : `${done} changes dismissed`);
  else if (done === 1) { const id = undoId; toast("Change applied", id ? () => undoChange(id) : undefined); }
  else toast(`${done} changes applied. Undo them under Changes.`);
}

export async function saveToNotes(text: string) {
  try {
    const order = boot.value ? (await api.get<{ rows: unknown[] }>("/api/e/notes")).rows.length : 0;
    await api.post("/api/e/notes", { title: noteTitle(text), body: text, order });
    toast("Saved to Notepad");
    await refresh();
  } catch (e) { report(e); }
}
