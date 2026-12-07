import { useEffect } from "preact/hooks";
import { api } from "./api";
import { AddWidget, Canvas } from "./Canvas";
import { Banner, Button, ConfirmHost, PopoutHost, ToastHost } from "./components/ui";
import { TipHost } from "./components/charts";
import { desktop, initDesktop, maximized, resizable } from "./desktop";
import { Notifications, PageHead, Palette, Rail, Teach, Topbar, paletteOpen, railCollapsed, renaming } from "./Shell";
import {
  activeId, boot, closePop, editing, fatal, init, loading, loadTiles, openAssistant, openPop, page, popouts, redoLayout, refresh, selections, setSelection, toast, errorText, undoLayout,
} from "./state";
import { ChatPop } from "./surfaces/Chat";
import { EditorPop, ListPop, PeekPop, RangePop, SuggestionsPop } from "./surfaces/Editor";
import { ImportPop, droppedFiles } from "./surfaces/Import";
import { NotesPop } from "./surfaces/Notes";
import { PendingPage } from "./surfaces/Pending";
import { SettingsPage } from "./surfaces/Settings";
import { SheetsPage } from "./surfaces/Sheets";
import { ExportPop, MigratePop, ProfilePop, SqlPop, TransfersPop } from "./surfaces/Tools";

const REGISTRY = {
  addwidget: AddWidget, notifications: Notifications, chat: ChatPop, import: ImportPop, editor: EditorPop, peek: PeekPop, list: ListPop,
  range: RangePop, suggestions: SuggestionsPop, notes: NotesPop, transfers: TransfersPop, sql: SqlPop, profile: ProfilePop, export: ExportPop, migrate: MigratePop,
};

function useKeyboard() {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const ctrl = e.ctrlKey || e.metaKey;
      const typing = e.target instanceof Element && !!e.target.closest("input, textarea, select, [contenteditable]");
      if (ctrl && !e.shiftKey && e.key.toLowerCase() === "k") { e.preventDefault(); popouts.value = []; paletteOpen.value = "commands"; return; }
      if (ctrl && !e.shiftKey && e.key.toLowerCase() === "f") { e.preventDefault(); popouts.value = []; paletteOpen.value = "search"; return; }
      if (ctrl && !e.shiftKey && e.key.toLowerCase() === "e") { e.preventDefault(); if (page.value === "canvas") editing.value = !editing.value; return; }
      if (ctrl && e.key === ".") { e.preventDefault(); const bell = document.getElementById("bell"); bell?.focus(); bell?.click(); return; }
      if (ctrl && e.shiftKey && e.key.toLowerCase() === "c") { e.preventDefault(); openAssistant(); return; }
      if (ctrl && !typing && page.value === "canvas" && editing.value && e.key.toLowerCase() === "z") { e.preventDefault(); e.shiftKey ? redoLayout() : undoLayout(); return; }
      if (ctrl && !typing && page.value === "canvas" && editing.value && e.key.toLowerCase() === "y") { e.preventDefault(); redoLayout(); return; }
      if (ctrl && !e.shiftKey && e.key.toLowerCase() === "i") { e.preventDefault(); openPop("import", {}); return; }
      if (e.key === "Escape" && !e.defaultPrevented) {
        // Escape unwinds one layer at a time: popout, then filter, then edit mode (§7).
        if (paletteOpen.value) paletteOpen.value = false;
        else if (renaming.value) renaming.value = false;
        else if (popouts.value.length) closePop();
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
        const r = await api.post<{ files: { status: string; text: string }[] }>("/api/import/scan");
        if (r.files.length) { await refresh(); toast(`Inbox: ${r.files.length} file${r.files.length === 1 ? "" : "s"} read`); }
      } catch { /* a failed background scan is retried next time; the user's import dialog reports errors */ }
    }, Math.max(1, minutes) * 60_000);
    return () => clearInterval(t);
  }, [minutes, !!boot.value]);
}

/** Edge grips, because a frameless window has no system resize border of its own. */
const EDGES = ["top", "right", "bottom", "left", "topleft", "topright", "bottomleft", "bottomright"] as const;

function WindowEdges() {
  const api = desktop.value;
  if (!api || !resizable.value || maximized.value) return null;
  return (
    <div class="win-resize-layer" aria-hidden="true">
      {EDGES.map((edge) => (
        <div key={edge} class={`win-resize ${edge}`}
          onMouseDown={(e) => { e.preventDefault(); e.stopPropagation(); api.begin_resize(edge); }} />
      ))}
    </div>
  );
}

export function App() {
  useEffect(() => { init(); }, []);
  useEffect(() => initDesktop(), []);
  useKeyboard();
  useDrop();
  useInboxPoll();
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
        <PageHead />
        {boot.value?.read_only && <div class="page-banner"><Banner kind="warn">Another window has the store open. Nothing is written from this window.</Banner></div>}
        <div class="page-body">
          {p === "canvas" && <><Teach /><Canvas key={activeId.value} /></>}
          {p === "sheets" && <SheetsPage />}
          {p === "pending" && <PendingPage />}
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
