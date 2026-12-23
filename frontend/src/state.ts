import { signal, computed, batch } from "@preact/signals";
import { api, ApiError, type Bootstrap, type Canvas, type Period, type Placed, type Ref, type TileResult } from "./api";
import { setCurrency } from "./format";

export const boot = signal<Bootstrap | null>(null);
export const canvases = signal<Canvas[]>([]);
export const activeId = signal<string>("");
export const lens = signal("month");
export const anchor = signal<string | null>(null);
export const period = signal<Period | null>(null);
export const tileData = signal<Record<string, TileResult>>({});
export const loading = signal(true);
export const fatal = signal<string | null>(null);
export const editing = signal(false);
export const page = signal<"canvas" | "sheets" | "pending" | "documents" | "settings">("canvas");
export const settingsSection = signal("General");
export const alerts = signal<{ count: number; reviews: number; rows: any[] }>({ count: 0, reviews: 0, rows: [] });
export const sheetFilter = signal<Record<string, string>>({});
/** Selections made by clicking one tile to filter another. Session-only (§10). */
export const selections = signal<Record<string, Record<string, any>>>({});

export interface Pop {
  id: number;
  kind: string;
  props: any;
  closing?: boolean;
  anchor?: { x: number; y: number; w: number; h: number; el?: Element | null };
  /** The control that opened it; pressing it again closes the popout. */
  trigger?: Element | null;
}
export const popouts = signal<Pop[]>([]);
export interface Toast { id: number; text: string; undo?: () => void | Promise<void>; error?: boolean }
export const toasts = signal<Toast[]>([]);
export const confirmation = signal<{ title: string; body: string; action: string; danger?: boolean; run: () => void | Promise<void> } | null>(null);

export const active = computed(() => canvases.value.find((c) => c.id === activeId.value) ?? canvases.value[0] ?? null);

let popId = 0;
// The control a press landed on, so a row or button can toggle the popout it opened.
let lastTrigger: Element | null = null;
if (typeof document !== "undefined") {
  const remember = (e: Event) => {
    const t = e.target as Element | null;
    lastTrigger = t?.closest?.("[data-pop-trigger], button, [role='row'], a") ?? t;
  };
  document.addEventListener("pointerdown", remember, true);
  document.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") remember(e); }, true);
}
const triggerFor = (el?: Element | null) => {
  const active = typeof document !== "undefined" ? document.activeElement : null;
  const focused = active && active !== document.body && active !== document.documentElement ? active : null;
  return (el ?? (lastTrigger?.isConnected ? lastTrigger : null) ?? focused) as Element | null;
};

export function openPop(kind: string, props: any = {}, anchorEl?: Element | null) {
  if (kind === "settings") { settingsSection.value = props?.section ?? settingsSection.value; page.value = "settings"; editing.value = false; return; }
  const trigger = triggerFor(anchorEl);
  // The trigger toggles: a second press closes the popout it already opened.
  const open = popouts.value.find((p) => !p.closing && p.kind === kind && trigger && p.trigger === trigger);
  if (open) { requestClose(open.id); return; }
  const rect = anchorEl?.getBoundingClientRect();
  const anchor = rect ? { x: rect.x, y: rect.y, w: rect.width, h: rect.height, el: anchorEl ?? null } : undefined;
  // A kind opens once: asking again brings it to the front with the new props.
  guardDiscard(popouts.value.filter((p) => p.kind === kind), () => {
    popouts.value = [...popouts.value.filter((p) => p.kind !== kind), { id: ++popId, kind, props, anchor, trigger }];
  });
}
/** Close with the mockup's 110ms fade-out; the popout leaves after it has finished. */
const dismiss = (targets: Pop[]) => {
  if (!targets.length) return;
  const ids = new Set(targets.map((p) => p.id));
  popouts.value = popouts.value.map((p) => (ids.has(p.id) ? { ...p, closing: true } : p));
  setTimeout(() => (popouts.value = popouts.value.filter((p) => !ids.has(p.id))), 110);
};
export const closePop = (id?: number) => {
  const target = id === undefined ? popouts.value[popouts.value.length - 1] : popouts.value.find((p) => p.id === id);
  if (target && !target.closing) dismiss([target]);
};

// A popout is dirty while anything inside it renders `data-dirty`.
const isDirty = (p: Pop) => !p.closing && !!globalThis.document?.querySelector(`[data-pop="${p.id}"] [data-dirty]`);
/** Run `then` now, or only after "Discard changes?" when a target holds unsaved edits. */
export function guardDiscard(targets: Pop[], then: () => void): void {
  if (!targets.some(isDirty)) return then();
  confirmation.value = { title: "Discard changes?", body: "What you typed has not been saved.", action: "Discard", danger: true, run: then };
}
/** A person dismissing a popout (Escape, outside press, X, Cancel). `closePop` is for code that has already saved. */
export function requestClose(id?: number) {
  const target = id === undefined ? popouts.value[popouts.value.length - 1] : popouts.value.find((p) => p.id === id);
  if (target && !target.closing) guardDiscard([target], () => dismiss([target]));
}
export function closeAll(then?: () => void) {
  guardDiscard(popouts.value, () => { popouts.value = []; then?.(); });
}
export const closeKind = (kind: string) => dismiss(popouts.value.filter((p) => p.kind === kind && !p.closing));

/** A completed, reversible action may carry Undo; it stays up longer so it can be used. */
export function toast(text: string, undo?: () => void | Promise<void>, error = false) {
  const id = ++popId;
  toasts.value = [...toasts.value, { id, text, undo, error }];
  timers.set(id, { left: undo ? 9000 : Math.min(10000, Math.max(2800, text.length * 60)), since: 0 });
  resumeToast(id);
}
const timers = new Map<number, { left: number; since: number; handle?: ReturnType<typeof setTimeout> }>();
export function dismissToast(id: number) {
  clearTimeout(timers.get(id)?.handle);
  timers.delete(id);
  toasts.value = toasts.value.filter((t) => t.id !== id);
}
export function pauseToast(id: number) {
  const t = timers.get(id);
  if (!t?.handle) return;
  clearTimeout(t.handle);
  t.handle = undefined;
  t.left -= Date.now() - t.since;
}
export function resumeToast(id: number) {
  const t = timers.get(id);
  if (!t || t.handle) return;
  t.since = Date.now();
  t.handle = setTimeout(() => dismissToast(id), t.left);
}

export const errorText = (e: unknown) => (e instanceof ApiError ? e.message : e instanceof Error ? e.message : String(e));

// ---------------------------------------------------------------------------

let seq = 0;

/** Ask for every tile on the canvas in one request, and the bell's count. */
export async function loadTiles() {
  const canvas = active.value;
  if (!canvas) return;
  const mine = ++seq;
  const sel = selections.value;
  const requests = canvas.widgets.map((w) => ({ key: w.widget, hook: w.widget, config: { ...w.config, ...(sel[w.widget] ?? {}) } }));
  requests.push({ key: "__alerts", hook: "alerts", config: {} });
  try {
    const res = await api.post<{ period: Period; tiles: Record<string, TileResult> }>("/api/tiles", {
      lens: lens.value,
      anchor: anchor.value,
      tiles: requests,
    });
    if (mine !== seq) return; // a newer request owns the screen
    batch(() => {
      period.value = res.period;
      const bell = res.tiles["__alerts"]?.data;
      alerts.value = { count: bell?.value ?? 0, reviews: bell?.extra?.reviews ?? 0, rows: bell?.rows ?? [] };
      const { __alerts, ...rest } = res.tiles;
      tileData.value = rest;
    });
  } catch (e) {
    if (mine === seq) toast(errorText(e), undefined, true);
  }
}

export async function init() {
  try {
    const b = await api.get<Bootstrap>("/api/bootstrap");
    applyBoot(b);
    await loadTiles();
    fatal.value = null;
  } catch (e) {
    fatal.value = errorText(e);
  } finally {
    loading.value = false;
  }
}

function applyBoot(b: Bootstrap) {
  batch(() => {
    boot.value = b;
    setCurrency(b.settings.currency);
    canvases.value = b.canvases;
    if (!activeId.value || !b.canvases.some((c) => c.id === activeId.value)) activeId.value = b.settings.canvas_active || b.canvases[0]?.id || "";
    lens.value = b.settings.lens || "month";
    anchor.value = b.settings.anchor ?? null;
  });
}

/** After any write: re-read the store's view of the world, then the tiles. */
export async function refresh() {
  const b = await api.get<Bootstrap>("/api/bootstrap");
  applyBoot(b);
  await loadTiles();
}

export async function run<T>(fn: () => Promise<T>, okMessage?: string): Promise<T | undefined> {
  try {
    const out = await fn();
    await refresh();
    if (okMessage) toast(okMessage);
    return out;
  } catch (e) {
    toast(errorText(e), undefined, true);
    return undefined;
  }
}

// ---- period -----------------------------------------------------------------

export async function setPeriod(newLens: string, newAnchor: string | null) {
  lens.value = newLens;
  anchor.value = newAnchor;
  selections.value = {};
  await loadTiles();
  api.patch("/api/settings", { lens: newLens, anchor: newAnchor }).catch(() => {});
}
export async function stepPeriod(steps: number) {
  const p = await api.get<{ anchor: string }>(`/api/period?lens=${lens.value}&anchor=${anchor.value ?? boot.value?.today ?? ""}&step=${steps}`);
  await setPeriod(lens.value, p.anchor);
}

// ---- canvases ---------------------------------------------------------------

export async function selectCanvas(id: string): Promise<void> {
  // Ask before the reset below throws away something typed.
  if (popouts.value.some(isDirty)) return closeAll(() => void selectCanvas(id));
  undoStack.length = 0; redoStack.length = 0; syncHistory();
  batch(() => {
    activeId.value = id;
    page.value = "canvas";
    editing.value = false;
    selections.value = {};
    tileData.value = {};
    popouts.value = [];
  });
  await loadTiles();
  api.patch("/api/settings", { canvas_active: id }).catch(() => {});
}

/**
 * Ctrl+Shift+C opens the assistant where the mockup puts it: on the canvas that
 * holds the chat tile, with the composer focused. A store with no chat tile falls
 * back to the chat popout so the command always does something.
 */
export async function openAssistant() {
  const c = canvases.value.find((x) => x.widgets.some((w) => w.widget === "ai_chat"));
  if (!c) { openPop("chat", {}); return; }
  await selectCanvas(c.id);
  setTimeout(() => {
    const tile = document.querySelector('[data-tile="ai_chat"]');
    (tile ?? document.querySelector("[data-chat-input]"))?.scrollIntoView({ block: "center", behavior: "smooth" });
    // A store with no provider has a disabled composer; scrolling still takes you there.
    (tile?.querySelector("[data-chat-input]") as HTMLInputElement | null)?.focus();
  }, 80);
}

// Layout undo/redo (§7): per canvas, in memory, cleared when the canvas changes.
const undoStack: Placed[][] = [];
const redoStack: Placed[][] = [];
const clone = (w: Placed[]): Placed[] => JSON.parse(JSON.stringify(w));
export const layoutHistory = signal({ undo: 0, redo: 0 });
const syncHistory = () => (layoutHistory.value = { undo: undoStack.length, redo: redoStack.length });

export async function undoLayout() {
  const c = active.value, prev = undoStack.pop();
  if (!c || !prev) return;
  redoStack.push(clone(c.widgets));
  syncHistory();
  await saveLayout(prev, false);
  await loadTiles();
}
export async function redoLayout() {
  const c = active.value, next = redoStack.pop();
  if (!c || !next) return;
  undoStack.push(clone(c.widgets));
  syncHistory();
  await saveLayout(next, false);
  await loadTiles();
}

export async function saveLayout(widgets: Placed[], record = true) {
  const c = active.value;
  if (!c) return;
  if (record) { undoStack.push(clone(c.widgets)); if (undoStack.length > 50) undoStack.shift(); redoStack.length = 0; syncHistory(); }
  canvases.value = canvases.value.map((x) => (x.id === c.id ? { ...x, widgets } : x));
  try {
    await api.put(`/api/canvases/${c.id}`, { widgets });
  } catch (e) {
    toast(errorText(e), undefined, true);
    await refresh();
  }
}

/** A tile's own config (account, period, view, text): persisted with the placed tile. */
export async function setTileConfig(hook: string, patch: Record<string, any>) {
  const c = active.value;
  if (!c) return;
  const widgets = c.widgets.map((w) => {
    if (w.widget !== hook) return w;
    const config = { ...w.config };
    for (const [k, v] of Object.entries(patch)) {
      if (v === null || v === undefined || v === "") delete config[k];
      else config[k] = v;
    }
    return { ...w, config };
  });
  await saveLayout(widgets);
  await loadTiles();
}

export function setSelection(hook: string, patch: Record<string, any> | null) {
  const next = { ...selections.value };
  if (patch === null) delete next[hook];
  else next[hook] = { ...(next[hook] ?? {}), ...patch };
  selections.value = next;
  loadTiles();
}

// ---- references (§6.5): one surface per kind --------------------------------

export function openRef(ref: Ref | undefined, from?: { hook?: string }) {
  if (!ref || !ref.kind) return;
  switch (ref.kind) {
    case "month":
    case "period":
      if (ref.date) setPeriod(lens.value === "week" || lens.value === "year" ? "month" : lens.value, String(ref.date));
      return;
    case "merchant":
      sheetFilter.value = { merchant: String(ref.merchant ?? ref.id ?? "") };
      page.value = "sheets";
      return;
    case "slice":
      if (from?.hook) setSelection(from.hook, { selected: ref.label ?? ref.id });
      return;
    case "chat":
      openPop("chat", { prompt: ref.prompt });
      return;
    case "note":
      openPop("notes", { id: ref.id });
      return;
    case "import":
      openPop("import", { tab: "history", id: ref.id });
      return;
    case "document":
      page.value = "documents";
      editing.value = false;
      return;
    default:
      openPop("editor", { ref });
  }
}

export function askAssistant(prompt: string, context?: string) {
  openPop("chat", { prompt, context, autosend: true });
}
