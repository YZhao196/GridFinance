import { useEffect } from "preact/hooks";
import { api } from "./api";
import { AddWidget, Canvas } from "./Canvas";
import { Banner, Button, ConfirmHost, PopoutHost, ToastHost } from "./components/ui";
import { TipHost } from "./components/charts";
import { desktop, initDesktop, maximized, resizable } from "./desktop";
import { Notifications, PageHead, Palette, Rail, Teach, Topbar, paletteOpen, railCollapsed, renaming } from "./Shell";
import {
  activeId, boot, closeAll, confirmation, editing, fatal, init, loading, loadTiles, openAssistant, openPop, page, popouts, redoLayout, refresh, requestClose, selections, setSelection, toast, errorText, undoLayout,
} from "./state";
import { checkForUpdate, openUpdate, update } from "./updates";
import { ChatPop } from "./surfaces/Chat";
import { EditorPop, ListPop, PeekPop, RangePop, SuggestionsPop } from "./surfaces/Editor";
import { ImportPop, droppedFiles } from "./surfaces/Import";
import { NotesPop } from "./surfaces/Notes";
import { DocumentPop, DocumentsPage } from "./surfaces/Documents";
import { PendingPage } from "./surfaces/Pending";
import { SettingsPage } from "./surfaces/Settings";
import { SheetsPage } from "./surfaces/Sheets";
import { ExportPop, MigratePop, ProfilePop, SqlPop, TransfersPop } from "./surfaces/Tools";

const REGISTRY = {
  addwidget: AddWidget, notifications: Notifications, chat: ChatPop, import: ImportPop, editor: EditorPop, peek: PeekPop, list: ListPop,
  range: RangePop, suggestions: SuggestionsPop, notes: NotesPop, transfers: TransfersPop, sql: SqlPop, profile: ProfilePop, export: ExportPop, migrate: MigratePop,
  document: DocumentPop,
};

function useKeyboard() {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const ctrl = e.ctrlKey || e.metaKey;
      const typing = e.target instanceof Element && !!e.target.closest("input, textarea, select, [contenteditable]");
      if (ctrl && !e.shiftKey && e.key.toLowerCase() === "k") { e.preventDefault(); closeAll(() => (paletteOpen.value = "commands")); return; }
      if (ctrl && !e.shiftKey && e.key.toLowerCase() === "f") { e.preventDefault(); closeAll(() => (paletteOpen.value = "search")); return; }
      if (ctrl && !e.shiftKey && e.key.toLowerCase() === "e") { e.preventDefault(); if (page.value === "canvas") editing.value = !editing.value; return; }
      if (ctrl && e.key === ".") { e.preventDefault(); const bell = document.getElementById("bell"); bell?.focus(); bell?.click(); return; }
      if (ctrl && e.shiftKey && e.key.toLowerCase() === "c") { e.preventDefault(); openAssistant(); return; }
      if (ctrl && !typing && page.value === "canvas" && editing.value && e.key.toLowerCase() === "z") { e.preventDefault(); e.shiftKey ? redoLayout() : undoLayout(); return; }
      if (ctrl && !typing && page.value === "canvas" && editing.value && e.key.toLowerCase() === "y") { e.preventDefault(); redoLayout(); return; }
      if (ctrl && !e.shiftKey && e.key.toLowerCase() === "i") { e.preventDefault(); openPop("import", {}); return; }
      if (e.key === "Escape" && !e.defaultPrevented && !confirmation.value) {
        // Escape unwinds one layer at a time: popout, then filter, then edit mode (§7).
        if (paletteOpen.value) paletteOpen.value = false;
        else if (renaming.value) renaming.value = false;
        else if (popouts.value.length) requestClose();
        else if (Object.keys(selections.value).length) { for (const k of Object.keys(selections.value)) setSelection(k, null); }
        else if (editing.value) editing.value = false;
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
}

/** Files dropped anywhere on the window open the import popout (§11.2). */
function useDrop() {
  useEffect(() => {
    const over = (e: DragEvent) => { if (e.dataTransfer?.types.includes("Files")) e.preventDefault(); };
    const drop = (e: DragEvent) => {
      if (!e.dataTransfer?.files.length) return;
      e.preventDefault();
      droppedFiles.value = [...e.dataTransfer.files];
      openPop("import", {});
    };
    window.addEventListener("dragover", over);
    window.addEventListener("drop", drop);
    return () => { window.removeEventListener("dragover", over); window.removeEventListener("drop", drop); };
  }, []);
}

/** The watch folder: the app shell polls the inbox while it is open (§11.2). */
function useInboxPoll() {
  const minutes = boot.value?.settings.inbox_poll_minutes ?? 15;
  useEffect(() => {
    if (!boot.value) return;
    const t = setInterval(async () => {
      try {
        // The poll only reports. Importing needs a person (or the auto-import setting),
        // because the inbox can be written by a cloud-sync client.
        const r = await api.post<{ files: { status: string; text: string }[]; pending?: number; approved?: boolean }>("/api/import/scan");
        if (r.approved && r.files.length) { await refresh(); toast(`Inbox: ${r.files.length} file${r.files.length === 1 ? "" : "s"} read`); }
        else if (r.pending) { toast(`Inbox: ${r.pending} file${r.pending === 1 ? "" : "s"} waiting — open Import to approve`); }
      } catch { /* a failed background scan is retried next time; the user's import dialog reports errors */ }
    }, Math.max(1, minutes) * 60_000);
    return () => clearInterval(t);
  }, [minutes, !!boot.value]);
}

/** Edge grips, because a frameless window has no system resize border of its own. */
const EDGES = ["top", "right", "bottom", "left", "topleft", "topright", "bottomleft", "bottomright"] as const;

/** Drag an edge: the new rectangle is the old one moved by the pointer, clamped to the minimum size. */
function startResize(api: NonNullable<typeof desktop.value>, edge: string, e: MouseEvent) {
  const sx = e.screenX, sy = e.screenY;
  const dpr = window.devicePixelRatio || 1; // screenX is in CSS pixels, the window rectangle in physical ones
  let box: Awaited<ReturnType<typeof api.bounds>> | null = null;
  let busy = false;
  const move = async (ev: MouseEvent) => {
    if (busy) return;
    busy = true;
    try {
      box ??= await api.bounds();
      const dx = (ev.screenX - sx) * dpr, dy = (ev.screenY - sy) * dpr;
      let { x, y, w, h } = box;
      if (edge.includes("right")) w = Math.max(box.min_w, box.w + dx);
      if (edge.includes("bottom")) h = Math.max(box.min_h, box.h + dy);
      if (edge.includes("left")) { w = Math.max(box.min_w, box.w - dx); x = box.x + box.w - w; }
      if (edge.includes("top")) { h = Math.max(box.min_h, box.h - dy); y = box.y + box.h - h; }
      await api.resize_to(Math.round(x), Math.round(y), Math.round(w), Math.round(h));
    } finally { busy = false; }
  };
  const stop = () => { window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", stop); };
  window.addEventListener("mousemove", move);
  window.addEventListener("mouseup", stop);
}

function WindowEdges() {
  const api = desktop.value;
  if (!api || !resizable.value || maximized.value) return null;
  return (
    <div class="win-resize-layer" aria-hidden="true">
      {EDGES.map((edge) => (
        <div key={edge} class={`win-resize ${edge}`}
          onMouseDown={(e) => { e.preventDefault(); e.stopPropagation(); startResize(api, edge, e); }} />
      ))}
    </div>
  );
}

/** Feeds refresh while the window is open; an unchanged sheet answers 304 and costs nothing. */
function useFeedPoll() {
  const minutes = boot.value?.settings.feed_poll_minutes ?? 15;
  const enabled = !!(boot.value?.settings.enable_bank_sync || boot.value?.settings.sheets_enabled);
  useEffect(() => {
    if (!boot.value || !enabled) return;
    let stopped = false;
    let lastFailure = "";
    const tick = async () => {
      try {
        const r = await api.post<{ ok: boolean; imported: number; text: string; reconnect: boolean }>("/api/sync");
        if (stopped) return;
        if (r.ok) lastFailure = "";
        else if (r.text !== lastFailure) {
          lastFailure = r.text; // one toast per distinct failure, not one per tick
          toast(r.reconnect ? `Feeds: reconnect required. ${r.text}` : `Feeds: ${r.text}`, undefined, true);
        }
        if (r.imported > 0) { await refresh(); if (r.ok) toast(`Feeds: ${r.text}`); }
      } catch { /* a failed refresh is retried on the next tick */ }
    };
    const first = setTimeout(tick, 4000);
    const t = setInterval(tick, Math.max(1, minutes) * 60_000);
    return () => { stopped = true; clearTimeout(first); clearInterval(t); };
  }, [minutes, enabled, !!boot.value]);
}

/** Ask GitHub shortly after launch and hourly while the window is open. */
function useUpdateCheck() {
  const enabled = boot.value?.settings.update_checks ?? true;
  useEffect(() => {
    if (!boot.value || !enabled) return;
    const first = setTimeout(() => { void checkForUpdate(); }, 5000);
    const timer = setInterval(() => { void checkForUpdate(); }, 60 * 60 * 1000);
    return () => { clearTimeout(first); clearInterval(timer); };
  }, [enabled, !!boot.value]);
}

function UpdateBanner() {
  const info = update.value;
  const dismissed = boot.value?.settings.update_dismissed ?? "";
  if (!info?.available || !info.url || info.latest === dismissed) return null;
  const later = async () => {
    await api.patch("/api/settings", { update_dismissed: info.latest });
    await refresh();
  };
  return (
    <div class="page-banner">
      <Banner kind="warn" action={
        <div class="row">
          <Button small onClick={() => openUpdate(info)}>Download</Button>
          <Button small kind="ghost" onClick={later}>Later</Button>
        </div>
      }>
        GridFinance {info.latest} is available. You have {info.current}.
      </Banner>
    </div>
  );
}

export function App() {
  useEffect(() => { init(); }, []);
  useEffect(() => initDesktop(), []);
  useKeyboard();
  useDrop();
  useInboxPoll();
  useFeedPoll();
  useUpdateCheck();
  useEffect(() => { document.body.classList.toggle("no-anim", boot.value?.settings.animate === false); }, [boot.value?.settings.animate]);

  if (loading.value) return <div class="boot"><span class="spin" /></div>;
  if (fatal.value) return (
    <div class="boot">
      <div class="col" style={{ maxWidth: 480 }}><Banner kind="err">{fatal.value}</Banner><div><Button onClick={() => { loading.value = true; init(); }}>Try again</Button></div></div>
    </div>
  );
  const p = page.value;
  return (
    <div class={`shell ${railCollapsed.value ? "rail-collapsed" : ""}`}>
      <Rail />
      <main class="main">
        <Topbar />
        <UpdateBanner />
        <PageHead />
        {boot.value?.read_only && <div class="page-banner"><Banner kind="warn">Another window has the store open. Nothing is written from this window.</Banner></div>}
        <div class="page-body">
          {p === "canvas" && <><Teach /><Canvas key={activeId.value} /></>}
          {p === "sheets" && <SheetsPage />}
          {p === "pending" && <PendingPage />}
          {p === "documents" && <DocumentsPage />}
          {p === "settings" && <SettingsPage />}
        </div>
      </main>
      <PopoutHost registry={REGISTRY as any} />
      <Palette />
      <ConfirmHost />
      <ToastHost />
      <TipHost />
      <WindowEdges />
    </div>
  );
}
