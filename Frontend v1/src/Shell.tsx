import { signal } from "@preact/signals";
import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import { api } from "./api";
import { Banner, Button, Icon, IconButton, Menu, type MenuItem, Popout, PopBody, ask, Empty } from "./components/ui";
import { iconForName, type IconName } from "./icons";
import { matchIndexes, shortDate } from "./format";
import {
  layoutHistory, undoLayout, active, activeId, alerts, anchor, boot, canvases, closeKind, closePop, editing, lens, openAssistant, openPop, openRef, page, period, popouts, railHidden, refresh, run, selectCanvas, selections,
  setPeriod, setSelection, stepPeriod, toast, errorText, type Pop,
} from "./state";

export const paletteOpen = signal<false | "commands" | "search">(false);
export const renaming = signal(false);

// ---- rail -------------------------------------------------------------------------------------------

export function Rail() {
  const [menu, setMenu] = useState<{ x: number; y: number; id: string } | null>(null);
  const [dragId, setDragId] = useState<string | null>(null);
  const [over, setOver] = useState<number | null>(null);
  const list = canvases.value;
  const reorder = async (id: string, index: number) => {
    await run(() => api.post(`/api/canvases/${id}/move`, { index }));
  };
  const create = async () => {
    const c = await api.post<{ id: string }>("/api/canvases", { name: "New canvas" });
    await refresh();
    await selectCanvas(c.id);
    editing.value = true;
    renaming.value = true;
  };
  const onKey = (e: KeyboardEvent, i: number) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const next = list[Math.max(0, Math.min(list.length - 1, i + (e.key === "ArrowDown" ? 1 : -1)))];
      if (next) { selectCanvas(next.id); setTimeout(() => (document.querySelector(`[data-canvas-id="${next.id}"]`) as HTMLElement)?.focus(), 0); }
    }
  };
  return (
    <nav class={`rail ${railHidden.value ? "hidden" : ""}`} aria-label="Canvases">
      <div class="rail-list">
        {list.map((c, i) => (
          <button key={c.id} data-canvas-id={c.id} class={`rail-entry ${page.value === "canvas" && c.id === activeId.value ? "active" : ""} ${over === i && dragId !== c.id ? "drop" : ""}`}
            title={c.name} draggable onClick={() => selectCanvas(c.id)} onKeyDown={(e) => onKey(e, i)}
            onContextMenu={(e) => { e.preventDefault(); setMenu({ x: e.clientX, y: e.clientY, id: c.id }); }}
            onDragStart={() => setDragId(c.id)} onDragOver={(e) => { e.preventDefault(); setOver(i); }}
            onDrop={(e) => { e.preventDefault(); if (dragId && dragId !== c.id) reorder(dragId, i); setDragId(null); setOver(null); }} onDragEnd={() => { setDragId(null); setOver(null); }}>
            <Icon name={iconForName(c.name)} /><span class="cap ell">{c.name}</span>
          </button>
        ))}
        <button class="rail-entry" title="New canvas" aria-label="New canvas" onClick={create}><Icon name="add" /></button>
      </div>
      <div class="rail-sep" />
      {/* Spreadsheets and Pending sit under the separator; only Settings is pinned to the bottom. */}
      {([["Spreadsheets", "table", "sheets"], ["Pending", "time", "pending"]] as [string, IconName, "sheets" | "pending"][]).map(([name, icon, key]) => (
        <button key={key} class={`rail-entry ${page.value === key ? "active" : ""}`} title={name} onClick={() => (page.value = key)}><Icon name={icon} /><span class="cap ell">{name}</span></button>
      ))}
      <div class="rail-fill" />
      <button class={`rail-entry ${page.value === "settings" ? "active" : ""}`} title="Settings" onClick={() => (page.value = "settings")}><Icon name="settings" /><span class="cap">Settings</span></button>
      {menu && (
        <Menu at={menu} onClose={() => setMenu(null)} items={[
          { label: "Rename…", onClick: () => { selectCanvas(menu.id).then(() => (renaming.value = true)); } },
          { label: "Duplicate", onClick: async () => { const c = await api.post<{ id: string }>(`/api/canvases/${menu.id}/duplicate`); await refresh(); selectCanvas(c.id); } },
          { label: "Delete", disabled: list.length <= 1, reason: "You need at least one canvas", onClick: () => deleteCanvas(menu.id) },
        ]} />
      )}
    </nav>
  );
}

function deleteCanvas(id: string) {
  const c = canvases.value.find((x) => x.id === id);
  ask("Delete this canvas?", `"${c?.name}" and its layout will be deleted. Your data is not affected.`, "Delete canvas", async () => {
    await run(() => api.del(`/api/canvases/${id}`), "Canvas deleted");
    await selectCanvas(canvases.value[0]?.id ?? "");
  }, true);
}

// ---- header -----------------------------------------------------------------------------------------

export function Header() {
  const c = active.value;
  const [menu, setMenu] = useState<{ x: number; y: number; kind: "lens" | "canvas" } | null>(null);
  const [draft, setDraft] = useState(c?.name ?? "");
  useEffect(() => setDraft(c?.name ?? ""), [c?.id, c?.name]);
  const sel = Object.entries(selections.value).find(([, v]) => v.selected || v.anchor);
  const clearFilters = () => { for (const k of Object.keys(selections.value)) setSelection(k, null); };
  const isCanvas = page.value === "canvas";
  const commit = async () => {
    renaming.value = false;
    const name = draft.trim();
    if (c && name && name !== c.name) await run(() => api.put(`/api/canvases/${c.id}`, { name }));
  };
  const rect = (e: MouseEvent) => (e.currentTarget as HTMLElement).getBoundingClientRect();
  return (
    <header class="header">
      {isCanvas && renaming.value ? (
        <input class="title" ref={(el) => { if (el) { el.focus(); el.select(); } }} aria-label="Canvas name" value={draft} onFocus={(e) => (e.currentTarget as HTMLInputElement).select()} onInput={(e) => setDraft((e.target as HTMLInputElement).value)} onBlur={commit}
          onKeyDown={(e) => { if (e.key === "Enter") commit(); if (e.key === "Escape") { e.stopPropagation(); setDraft(c?.name ?? ""); renaming.value = false; } }} />
      ) : (
        <h1 class={isCanvas ? "" : "static"} title={isCanvas ? "Click to rename" : undefined} onClick={() => isCanvas && (renaming.value = true)}>{isCanvas ? c?.name : page.value === "sheets" ? "Spreadsheets" : page.value === "settings" ? "Settings" : "Pending"}</h1>
      )}
      <span class="grow" />
      {isCanvas && (
        <>
          {sel && <span class="filter-chip">Filtered: {String(sel[1].anchor ? new Date(sel[1].anchor + "T12:00:00").toLocaleDateString("en-AU", { month: "long", year: "numeric" }) : sel[1].selected)}<button aria-label="Clear filter" title="Clear filter" onClick={clearFilters}><Icon name="close" size={12} /></button></span>}
          <IconButton icon="left" label="Previous period" onClick={() => stepPeriod(-1)} />
          <button class="period-btn" title="Change period" aria-haspopup="menu" data-menu-trigger="1"
            onClick={(e) => { if (menu?.kind === "lens") { setMenu(null); return; } const r = rect(e); setMenu({ x: r.x, y: r.bottom + 4, kind: "lens" }); }}>{period.value?.label ?? ""}</button>
          <IconButton icon="right" label="Next period" onClick={() => stepPeriod(1)} />
          {editing.value && <IconButton icon="renew" label="Undo layout change (Ctrl+Z)" disabled={layoutHistory.value.undo === 0} onClick={undoLayout} />}
          <Bell />
          {editing.value && <Button kind="primary" onClick={() => (editing.value = false)}>Done</Button>}
          <IconButton icon="more" label="Canvas menu" menuTrigger
            onClick={(e) => { if (menu?.kind === "canvas") { setMenu(null); return; } const r = rect(e); setMenu({ x: r.right - 200, y: r.bottom + 4, kind: "canvas" }); }} />
        </>
      )}
      {!isCanvas && <Bell />}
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
          { label: "Add widget…", onClick: () => openPop("addwidget", {}, document.querySelector('.header [aria-label="Canvas menu"]')) },
          { label: "Rename…", onClick: () => (renaming.value = true) },
          { label: "Duplicate", onClick: async () => { const n = await api.post<{ id: string }>(`/api/canvases/${c.id}/duplicate`); await refresh(); selectCanvas(n.id); } },
          { label: "Delete", disabled: canvases.value.length <= 1, reason: "You need at least one canvas", onClick: () => deleteCanvas(c.id) },
        ]} />
      )}
    </header>
  );
}

// ---- the bell --------------------------------------------------------------------------------------

export function Bell() {
  const n = alerts.value.count;
  return (
    <button class="icon-btn bell-btn" id="bell" data-pop-trigger="1" aria-label={n ? `Notifications, ${n} need attention` : "Notifications"} title="Notifications (Ctrl+.)"
      onClick={(e) => {
        if (popouts.value.some((p) => p.kind === "notifications" && !p.closing)) { closeKind("notifications"); return; }
        for (const p of popouts.value) if (p.kind !== "notifications") closePop(p.id);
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
  { label: "Add widget", group: "Canvas", run: () => openPop("addwidget", {}, document.querySelector('.header [aria-label="Canvas menu"]')) },
  { label: "Edit layout", group: "Canvas", run: () => { page.value = "canvas"; editing.value = !editing.value; } },
  { label: "Open assistant", group: "Assistant", run: () => openAssistant() },
  { label: "Import statements", group: "Data", run: () => openPop("import", {}) },
  { label: "Find transfers", group: "Data", run: () => openPop("transfers", {}) },
  { label: "SQL console", group: "Data", run: () => openPop("sql", {}) },
  { label: "Settings", group: "App", run: () => openPop("settings", {}) },
  { label: "Go to Pending", group: "Review", run: () => (page.value = "pending") },
  { label: "Open spreadsheets", group: "Pages", run: () => (page.value = "sheets") },
  { label: "Toggle rail", group: "App", run: () => (railHidden.value = !railHidden.value) },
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
  useEffect(() => { setQ(""); setHits([]); setHl(0); setTimeout(() => inputRef.current?.focus(), 0); }, [mode]);
  useEffect(() => {
    if (mode !== "search" || q.trim().length < 2) { setHits([]); return; }
    const t = setTimeout(async () => { try { setHits((await api.get<{ rows: any[] }>(`/api/search?q=${encodeURIComponent(q)}`)).rows); setHl(0); } catch (e) { toast(errorText(e)); } }, 120);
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
      <div class="palette" role="dialog" aria-label={mode === "commands" ? "Command palette" : "Search"}>
        <div class="field-row"><Icon name="search" size={16} />
          <input ref={inputRef} autoFocus value={q} placeholder={mode === "commands" ? "Type a command" : "Search canvases, transactions and plan items"} aria-label="Palette" onInput={(e) => { setQ((e.target as HTMLInputElement).value); setHl(0); }}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") { e.preventDefault(); setHl(rows.length ? (hl + 1) % rows.length : 0); }
              if (e.key === "ArrowUp") { e.preventDefault(); setHl(rows.length ? (hl - 1 + rows.length) % rows.length : 0); }
              if (e.key === "Enter") choose(hl);
              if (e.key === "Escape") { e.stopPropagation(); close(); }
              if (e.key === "Tab") { e.preventDefault(); paletteOpen.value = mode === "commands" ? "search" : "commands"; }
            }} />
          <span class="kbd">{mode === "commands" ? "Ctrl+K" : "Ctrl+F"}</span>
        </div>
        <div class="results" role="listbox">
          {rows.length === 0 ? <div class="empty">{mode === "search" ? (q.trim().length < 2 ? (q ? "" : "Search canvases, transactions and plan items.") : `Nothing matches "${q}".`) : `No commands match "${q}".`}</div> : rows.map((r, i) => (
            <button class={`res ${i === hl ? "hl" : ""}`} key={i} role="option" aria-selected={i === hl} onMouseEnter={() => setHl(i)} onClick={() => choose(i)}>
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
      <div class="sec">{b.has_data ? "Your tiles are below. You can change what each one shows from its header." : "Tiles with nothing to show read No data. Add an account and import a statement and they fill in."}</div>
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
