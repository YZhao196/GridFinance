import { signal } from "@preact/signals";
import { useEffect, useRef, useState } from "preact/hooks";
import { api } from "./api";
import { Button, Icon, IconButton, Menu, Popout, PopBody, ask, Empty } from "./components/ui";
import { desktop, maximized } from "./desktop";
import { iconForName, type IconName } from "./icons";
import { matchIndexes, shortDate } from "./format";
import {
  layoutHistory, undoLayout, active, activeId, alerts, anchor, boot, canvases, closeAll, closeKind, editing, lens, openAssistant, openPop, openRef, page, period, popouts, refresh, requestClose, run, selectCanvas, selections,
  setPeriod, setSelection, stepPeriod, toast, errorText, type Pop,
} from "./state";

export const paletteOpen = signal<false | "commands" | "search">(false);
export const renaming = signal(false);
export const railCollapsed = signal(false);

const PAGES: [string, string, string][] = [
  ["canvas", "Dashboard", "01"],
  ["sheets", "Spreadsheets", "02"],
  ["pending", "Pending", "03"],
  ["documents", "Documents", "04"],
  ["settings", "Settings", "05"],
];
const pageLabel = (p: string) => PAGES.find(([id]) => id === p)?.[1] ?? "Dashboard";
const PAGE_ICON: Record<string, IconName> = { canvas: "dashboard", sheets: "table", pending: "time", documents: "document", settings: "settings" };
/** The rail lists pages that are not canvases; canvases have their own section, and Settings sits in the foot. */
const RAIL_PAGES = PAGES.filter(([id]) => id !== "canvas" && id !== "settings");

function deleteCanvas(id: string) {
  const c = canvases.value.find((x) => x.id === id);
  ask("Delete this canvas?", `"${c?.name}" and its layout will be deleted. Your data is not affected.`, "Delete canvas", async () => {
    await run(() => api.del(`/api/canvases/${id}`), "Canvas deleted");
    await selectCanvas(canvases.value[0]?.id ?? "");
  }, true);
}

const createCanvas = async () => {
  const made = await api.post<{ id: string }>("/api/canvases", { name: "New canvas" });
  await refresh();
  await selectCanvas(made.id);
  editing.value = true;
  renaming.value = true;
};

const go = (p: typeof page.value) => { page.value = p; };

// ---- the rail ---------------------------------------------------------------------------------------

export function Rail() {
  return (
    <aside class="rail" aria-label="Workspace">
      <div class="rail-head">
        <span class="brand-mark" aria-hidden="true">◇</span>
        <span class="brand-name">GridFinance</span>
        <button class="icon-btn rail-toggle" aria-label={railCollapsed.value ? "Expand sidebar" : "Collapse sidebar"} aria-pressed={railCollapsed.value}
          onClick={() => (railCollapsed.value = !railCollapsed.value)}>
          <Icon name={railCollapsed.value ? "right" : "left"} size={16} />
        </button>
      </div>
      <div class="rail-label">Canvases</div>
      <nav class="rail-nav" aria-label="Canvases">
        {canvases.value.map((c) => (
          <button key={c.id} class="rail-item" title={c.name} aria-label={c.name}
            aria-current={page.value === "canvas" && c.id === activeId.value ? "page" : undefined}
            onClick={() => selectCanvas(c.id)}>
            <Icon name={iconForName(c.name)} size={16} /><span class="ell">{c.name}</span>
            <span class="count">{c.widgets.length}</span>
          </button>
        ))}
        <button class="rail-item rail-add" title="Add canvas" aria-label="Add canvas" onClick={createCanvas}>
          <Icon name="add" size={16} /><span>Add canvas</span>
        </button>
      </nav>
      <div class="rail-label">Workspace</div>
      <nav class="rail-nav" aria-label="Pages">
        {RAIL_PAGES.map(([id, label]) => (
          <button key={id} class="rail-item" aria-current={page.value === id ? "page" : undefined} title={label} aria-label={label} onClick={() => go(id as any)}>
            <Icon name={PAGE_ICON[id]} size={16} /><span>{label}</span>
            {id === "pending" && alerts.value.reviews > 0 && <span class="count">{alerts.value.reviews}</span>}
          </button>
        ))}
      </nav>
      <div class="rail-foot">
        <button class="rail-item" aria-current={page.value === "settings" ? "page" : undefined} title="Settings" aria-label="Settings" onClick={() => go("settings")}>
          <Icon name="settings" size={16} /><span>Settings</span>
        </button>
      </div>
    </aside>
  );
}

// ---- the topbar -------------------------------------------------------------------------------------

const onChrome = (target: EventTarget | null) =>
  target instanceof Element && !!target.closest("button, a, input, textarea, select, [role='button'], [data-no-drag]");

export function Topbar() {
  const c = active.value;
  const api = desktop.value;
  const drag = (e: MouseEvent) => {
    if (!api || onChrome(e.target)) return;
    e.preventDefault();
    const sx = e.screenX, sy = e.screenY;
    let anchor: { x: number; y: number } | null = null;
    let origin = { x: 0, y: 0 };
    let busy = false;
    const move = async (ev: MouseEvent) => {
      if (busy) return;
      if (!anchor) {
        // A click that never moves must not restore a maximised window: only a
        // deliberate drag does, so double-click-to-restore still works.
        if (Math.abs(ev.screenX - sx) < 3 && Math.abs(ev.screenY - sy) < 3) return;
        busy = true;
        if (maximized.value) maximized.value = await api.toggle_maximize();
        origin = await api.position();
        anchor = { x: sx, y: sy };
        busy = false;
      }
      const dpr = window.devicePixelRatio || 1; // position() is physical pixels, screenX is CSS pixels
      api.move_to(Math.round(origin.x + (ev.screenX - anchor.x) * dpr), Math.round(origin.y + (ev.screenY - anchor.y) * dpr));
    };
    const stop = () => { window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", stop); };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", stop);
  };
  const enlarge = async () => { if (api) maximized.value = await api.toggle_maximize(); };
  return (
    <header class={`topbar${api ? " has-window-controls" : ""}`} onMouseDown={drag}
      onDblClick={(e) => { if (!onChrome(e.target)) enlarge(); }}>
      <div class="crumbs">
        <span>GridFinance</span><i>/</i>
        <b title={page.value === "canvas" ? c?.name : undefined}>{page.value === "canvas" ? c?.name ?? "Dashboard" : pageLabel(page.value)}</b>
      </div>
      <div class="topbar-spacer" />
      <button class="search-trigger" aria-label="Search (Ctrl+F)" onClick={() => { closeAll(() => (paletteOpen.value = "search")); }}>
        <Icon name="search" size={16} /><span>Search or jump to</span><kbd>Ctrl+F</kbd>
      </button>
      <IconButton icon="chat" label="Assistant (Ctrl+Shift+C)" onClick={() => openAssistant()} />
      <Bell />
      {api && <WindowControls />}
    </header>
  );
}

/** The custom titlebar buttons: frameless windows have no system ones. */
function WindowControls() {
  const api = desktop.value!;
  return (
    <div class="win-controls" data-no-drag>
      <button class="win-btn" aria-label="Minimise" title="Minimise" onClick={() => api.minimize()}>
        <Icon name="minimize" size={12} />
      </button>
      <button class="win-btn" aria-label={maximized.value ? "Restore" : "Maximise"} title={maximized.value ? "Restore" : "Maximise"}
        onClick={async () => { maximized.value = await api.toggle_maximize(); }}>
        <Icon name={maximized.value ? "restore" : "maximize"} size={12} />
      </button>
      <button class="win-btn win-close" aria-label="Close" title="Close" onClick={() => api.close()}>
        <Icon name="close" size={12} />
      </button>
    </div>
  );
}

// ---- the view head ----------------------------------------------------------------------------------

export function PageHead() {
  const c = active.value;
  const isCanvas = page.value === "canvas";
  const [menu, setMenu] = useState<{ x: number; y: number; kind: "lens" | "canvas" } | null>(null);
  const [draft, setDraft] = useState(c?.name ?? "");
  useEffect(() => setDraft(c?.name ?? ""), [c?.id, c?.name]);
  const sel = Object.entries(selections.value).find(([, v]) => v.selected || v.anchor);
  const clearFilters = () => { for (const k of Object.keys(selections.value)) setSelection(k, null); };
  const title = isCanvas ? c?.name ?? "Dashboard" : pageLabel(page.value);
  const crumb = isCanvas ? "Canvas" : `${PAGES.find(([id]) => id === page.value)?.[2] ?? "01"} / ${title}`;
  const meta = isCanvas
    ? `${period.value?.label ?? ""} · ${c?.widgets.length ?? 0} tile${(c?.widgets.length ?? 0) === 1 ? "" : "s"}`
    : page.value === "sheets" ? "Every transaction, filterable and exportable" : page.value === "pending" ? "Questions the assistant could not answer alone" : page.value === "documents" ? "Papers worth keeping, and what expires when" : "Accounts, assistant, data and security";
  const commit = async () => {
    renaming.value = false;
    const name = draft.trim();
    if (c && name && name !== c.name) await run(() => api.put(`/api/canvases/${c.id}`, { name }));
  };
  const rect = (e: MouseEvent) => (e.currentTarget as HTMLElement).getBoundingClientRect();
  return (
    <div class="view-head app-view-head">
      <div class="view-head-text">
        <span class="view-kicker">{crumb}</span>
        {isCanvas && renaming.value ? (
          <input class="view-title-input" ref={(el) => { if (el) { el.focus(); el.select(); } }} aria-label="Canvas name" value={draft}
            onFocus={(e) => (e.currentTarget as HTMLInputElement).select()} onInput={(e) => setDraft((e.target as HTMLInputElement).value)} onBlur={commit}
            onKeyDown={(e) => { if (e.key === "Enter") commit(); if (e.key === "Escape") { e.stopPropagation(); setDraft(c?.name ?? ""); renaming.value = false; } }} />
        ) : (
          <h1 class="view-title" title={isCanvas ? "Click to rename" : undefined} onClick={() => isCanvas && (renaming.value = true)}>{title}</h1>
        )}
        <span class="view-lede">{meta}</span>
      </div>
      {isCanvas && (
        <div class="view-actions">
          {sel && <span class="tag filter-chip">Filtered: {String(sel[1].anchor ? new Date(sel[1].anchor + "T12:00:00").toLocaleDateString("en-AU", { month: "long", year: "numeric" }) : sel[1].selected)}<button aria-label="Clear filter" title="Clear filter" onClick={clearFilters}><Icon name="close" size={12} /></button></span>}
          <div class="seg period-group" role="group" aria-label="Period">
            <button class="icon-btn" aria-label="Previous period" title="Previous period" onClick={() => stepPeriod(-1)}><Icon name="left" size={16} /></button>
            <button class="period-btn" title="Change period" aria-haspopup="menu" data-menu-trigger="1"
              onClick={(e) => { if (menu?.kind === "lens") { setMenu(null); return; } const r = rect(e); setMenu({ x: r.left, y: r.bottom + 8, kind: "lens" }); }}>{period.value?.label ?? ""}</button>
            <button class="icon-btn" aria-label="Next period" title="Next period" onClick={() => stepPeriod(1)}><Icon name="right" size={16} /></button>
          </div>
          <span class="grow" />
          {editing.value && <IconButton icon="renew" label="Undo layout change (Ctrl+Z)" disabled={layoutHistory.value.undo === 0} onClick={undoLayout} />}
          <Button kind="ghost" small onClick={() => (editing.value = !editing.value)}>{editing.value ? "Done" : "Edit layout"}</Button>
          <Button onClick={() => openRef({ kind: "new_item" })}><Icon name="add" size={16} />Add bill</Button>
          <Button class="solid" onClick={(e) => openPop("addwidget", {}, e.currentTarget as HTMLElement)}><Icon name="add" size={16} />Add widget</Button>
          <IconButton icon="more" label="Canvas menu" menuTrigger
            onClick={(e) => { if (menu?.kind === "canvas") { setMenu(null); return; } const r = rect(e); setMenu({ x: r.right - 220, y: r.bottom + 8, kind: "canvas" }); }} />
        </div>
      )}
      {menu?.kind === "lens" && (
        <Menu at={menu} onClose={() => setMenu(null)} items={[
          ...(["week", "month", "quarter", "year"] as const).map((l) => ({ label: `${l[0].toUpperCase()}${l.slice(1)}${lens.value === l ? "  ✓" : ""}`, onClick: () => setPeriod(l, anchor.value) })),
          { label: "", divider: true },
          { label: "Today", onClick: () => setPeriod(lens.value, null) },
        ]} />
      )}
      {menu?.kind === "canvas" && c && (
        <Menu at={menu} onClose={() => setMenu(null)} items={[
          { label: editing.value ? "Done editing" : "Edit layout", hint: "Ctrl+E", onClick: () => (editing.value = !editing.value) },
          { label: "Add bill…", onClick: () => openRef({ kind: "new_item" }) },
          { label: "Add widget…", onClick: () => openPop("addwidget", {}, document.querySelector('.view-actions [aria-label="Canvas menu"]')) },
          { label: "Rename…", onClick: () => (renaming.value = true) },
          { label: "Duplicate", onClick: async () => { const n = await api.post<{ id: string }>(`/api/canvases/${c.id}/duplicate`); await refresh(); selectCanvas(n.id); } },
          { label: "Delete", disabled: canvases.value.length <= 1, reason: "You need at least one canvas", onClick: () => deleteCanvas(c.id) },
        ]} />
      )}
    </div>
  );
}

// ---- the bell ---------------------------------------------------------------------------------------

export function Bell() {
  const n = alerts.value.count;
  return (
    <button class="icon-btn bell-btn" id="bell" data-pop-trigger="1" aria-label={n ? `Notifications, ${n} need attention` : "Notifications"} title="Notifications (Ctrl+.)"
      onClick={(e) => {
        if (popouts.value.some((p) => p.kind === "notifications" && !p.closing)) { closeKind("notifications"); return; }
        for (const p of popouts.value) if (p.kind !== "notifications") requestClose(p.id);
        openPop("notifications", {}, e.currentTarget as HTMLElement);
      }}>
      <Icon name="bell" size={16} />{n > 0 && <span class="badge">{n > 9 ? "9+" : n}</span>}
    </button>
  );
}

export function Notifications({ pop }: { pop: Pop }) {
  const rows = alerts.value.rows;
  return (
    <Popout title="Notifications" id={pop.id} side="anchor" anchor={pop.anchor} width={380}
      foot={<Button kind="ghost" onClick={() => { closeKind("notifications"); page.value = "pending"; }}>Go to Pending</Button>}>
      <PopBody style={{ gap: 0, padding: "8px 0" }}>
        {rows.length === 0 ? <Empty>Nothing needs attention.</Empty> : rows.map((r, i) => (
          <button class="list-row" key={i} style={{ padding: "8px 20px" }} onClick={() => { closeKind("notifications"); openRef(r.reference); }}>
            <span class="ell">{r.label}</span><span /><span class="sub">{r.detail}</span>
          </button>
        ))}
      </PopBody>
    </Popout>
  );
}

// ---- the palette (§2.3) -----------------------------------------------------------------------------

interface Cmd { label: string; group: string; run: () => void }
export const commands = (): Cmd[] => [
  { label: "Add bill", group: "Plan", run: () => openRef({ kind: "new_item" }) },
  { label: "Add widget", group: "Canvas", run: () => openPop("addwidget", {}, document.querySelector('.view-actions [aria-label="Canvas menu"]')) },
  { label: "Edit layout", group: "Canvas", run: () => { page.value = "canvas"; editing.value = !editing.value; } },
  { label: "Open assistant", group: "Assistant", run: () => openAssistant() },
  { label: "Import statements", group: "Data", run: () => openPop("import", {}) },
  { label: "Find transfers", group: "Data", run: () => openPop("transfers", {}) },
  { label: "SQL console", group: "Data", run: () => openPop("sql", {}) },
  { label: "Settings", group: "App", run: () => openPop("settings", {}) },
  { label: "Go to Pending", group: "Review", run: () => (page.value = "pending") },
  { label: "Open spreadsheets", group: "Pages", run: () => (page.value = "sheets") },
  { label: "Open documents", group: "Pages", run: () => (page.value = "documents") },
  { label: "Show welcome", group: "App", run: () => run(() => api.patch("/api/settings", { onboarded: false })) },
  { label: "Export all", group: "Data", run: () => openPop("export", {}) },
  { label: "Edit assistant profile", group: "Assistant", run: () => openPop("profile", {}) },
  { label: "Migrate from AI Finance Manager", group: "Data", run: () => openPop("migrate", {}) },
  ...canvases.value.map((c) => ({ label: `Go to ${c.name}`, group: "Canvas", run: () => selectCanvas(c.id) })),
  ...(["week", "month", "quarter", "year"] as const).map((l) => ({ label: `View by ${l}`, group: "Period", run: () => setPeriod(l, anchor.value) })),
];

/** Right-hand group on a search row, in the mockup's wording. */
const SEARCH_GROUP: Record<string, string> = { item: "Plan item", transaction: "Transaction", account: "Account", person: "Person", goal: "Goal", consumable: "Consumable", rule: "Rule", canvas: "Canvas", category: "Category", note: "Note", tile: "Tile" };
const searchGroup = (h: { kind: string; subtitle?: string }) => {
  if (h.kind === "transaction" && h.subtitle) {
    const [when] = h.subtitle.split(" · ");
    return `Transaction · ${shortDate(when)}`;
  }
  return `${SEARCH_GROUP[h.kind] ?? h.kind}${h.subtitle ? " · " + h.subtitle : ""}`;
};

export function Palette() {
  const mode = paletteOpen.value;
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<{ kind: string; id: string; title: string; subtitle: string; target: any }[]>([]);
  const [hl, setHl] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const close = () => (paletteOpen.value = false);
  const prior = useRef<HTMLElement | null>(null);
  useEffect(() => {
    setQ(""); setHits([]); setHl(0); setTimeout(() => inputRef.current?.focus(), 0);
    if (mode) prior.current ??= document.activeElement as HTMLElement | null;
    else if (prior.current) { if (prior.current.isConnected) prior.current.focus?.({ preventScroll: true }); prior.current = null; }
  }, [mode]);
  useEffect(() => {
    if (mode !== "search" || q.trim().length < 2) { setHits([]); return; }
    const t = setTimeout(async () => { try { setHits((await api.get<{ rows: any[] }>(`/api/search?q=${encodeURIComponent(q)}`)).rows); setHl(0); } catch (e) { toast(errorText(e), undefined, true); } }, 120);
    return () => clearTimeout(t);
  }, [q, mode]);
  if (!mode) return null;
  const all = commands();
  const cmdRows = all.map((c) => ({ c, idx: matchIndexes(c.label, q) })).filter((x) => x.idx !== null);
  const rows: { label: string; group: string; idx: number[]; go: () => void }[] = (mode === "commands"
    ? cmdRows.map(({ c, idx }) => ({ label: c.label, group: c.group, idx: idx!, go: c.run }))
    : hits.map((h) => ({ label: h.title, group: searchGroup(h), idx: matchIndexes(h.title, q) ?? [], go: () => (h.kind === "canvas" ? selectCanvas(h.id) : openRef({ ...(h.target ?? {}), kind: h.kind === "item" ? "item" : h.kind, id: h.id })) }))
  ).slice(0, 12);
  const choose = (i: number) => { const r = rows[i]; if (r) { close(); r.go(); } };
  return (
    <>
      <div class="scrim" style={{ background: "transparent", zIndex: 84 }} onMouseDown={close} />
      <div class="palette" role="dialog" aria-modal="true" aria-label={mode === "commands" ? "Command palette" : "Search"}>
        <div class="field-row"><Icon name="search" size={16} />
          <input ref={inputRef} autoFocus value={q} placeholder={mode === "commands" ? "Type a command" : "Search canvases, transactions and plan items"} aria-label="Palette" role="combobox" aria-expanded="true" aria-controls="palette-results" aria-activedescendant={rows[hl] ? `palette-opt-${hl}` : undefined} onInput={(e) => { setQ((e.target as HTMLInputElement).value); setHl(0); }}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") { e.preventDefault(); setHl(rows.length ? (hl + 1) % rows.length : 0); }
              if (e.key === "ArrowUp") { e.preventDefault(); setHl(rows.length ? (hl - 1 + rows.length) % rows.length : 0); }
              if (e.key === "Enter") choose(hl);
              if (e.key === "Escape") { e.stopPropagation(); close(); }
              if (e.key === "Tab") { e.preventDefault(); paletteOpen.value = mode === "commands" ? "search" : "commands"; }
            }} />
          <span class="kbd">{mode === "commands" ? "Ctrl+K" : "Ctrl+F"}</span>
        </div>
        <div class="results" role="listbox" id="palette-results" aria-label="Results">
          {rows.length === 0 ? <div class="empty">{mode === "search" ? (q.trim().length < 2 ? (q ? "Type at least 2 characters." : "Search canvases, transactions and plan items.") : `Nothing matches "${q}".`) : `No commands match "${q}".`}</div> : rows.map((r, i) => (
            <button class={`res ${i === hl ? "hl" : ""}`} key={i} id={`palette-opt-${i}`} title={r.label} role="option" aria-selected={i === hl} onMouseEnter={() => setHl(i)} onClick={() => choose(i)}>
              <span class="grow ell">{[...r.label].map((ch, k) => (r.idx.includes(k) ? <mark key={k}>{ch}</mark> : ch))}</span><span class="grp">{r.group}</span>
            </button>
          ))}
        </div>
      </div>
    </>
  );
}

// ---- first run (§8, §11.9) -----------------------------------------------------------------------
export function Teach() {
  const b = boot.value!;
  if (b.settings.onboarded) return null;
  return (
    <div class="teach" role="region" aria-label="Getting started">
      <div style={{ fontWeight: 600 }}>{b.has_data ? "Welcome back to GridFinance" : "Welcome to GridFinance"}</div>
      <div class="sec">{b.has_data ? "Your tiles are below. You can change what each one shows from its header." : "Empty tiles say what they are missing. Add an account and import a statement and they fill in."}</div>
      <div class="acts">
        <Button onClick={() => openPop("settings", { section: "Accounts" })}>Add an account</Button>
        <Button onClick={() => openPop("import", {})}>Import a statement</Button>
        <Button onClick={() => openPop("settings", { section: "Feeds" })}>Connect a feed</Button>
        <Button onClick={() => openPop("chat", {})}>Ask the assistant</Button>
        {b.afm_found && <Button onClick={() => openPop("migrate", {})}>Migrate from AI Finance Manager</Button>}
        <span class="grow" />
        <Button kind="ghost" onClick={() => run(() => api.patch("/api/settings", { onboarded: true }))}>Dismiss</Button>
      </div>
    </div>
  );
}
