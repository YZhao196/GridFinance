import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import type { ComponentChildren, JSX } from "preact";
import { ICONS, type IconName } from "../icons";
import { renderMarkdown } from "../markdown";
import { api } from "../api";
import { boot, confirmation, dismissToast, errorText, pauseToast, popouts, refresh, requestClose, resumeToast, run, toast, toasts, type Pop, type Toast } from "../state";
import { EM } from "../format";
import { slideIn } from "../motion";

export const Icon = ({ name, size = 20 }: { name: IconName; size?: 12 | 16 | 20 }) => (
  <span class={`ico ${size === 16 ? "s16" : size === 12 ? "s12" : ""}`} style={{ "--icon": `url(${ICONS[name]})` } as JSX.CSSProperties} aria-hidden="true" />
);

export const IconButton = ({ icon, label, onClick, disabled, size = 16, active, menuTrigger }: { icon: IconName; label: string; onClick?: (e: MouseEvent) => void; disabled?: boolean; size?: 12 | 16 | 20; active?: boolean; menuTrigger?: boolean }) => (
  <button class="icon-btn" aria-label={label} title={label} onClick={onClick as any} disabled={disabled} aria-pressed={active} data-menu-trigger={menuTrigger ? "1" : undefined}>
    <Icon name={icon} size={size} />
  </button>
);

export const Button = ({ kind = "secondary", small, children, reason, ...rest }: { kind?: "primary" | "secondary" | "ghost" | "danger"; small?: boolean; reason?: string } & JSX.ButtonHTMLAttributes<HTMLButtonElement>) => (
  <button {...(rest as any)} class={`btn ${kind === "secondary" ? "" : kind} ${small ? "small" : ""} ${rest.class ?? ""}`} title={rest.disabled && reason ? reason : (rest.title as string)}>
    {children}
  </button>
);

export const Chip = ({ kind = "", children }: { kind?: "" | "warn" | "neg" | "pos" | "ai"; children: ComponentChildren }) => <span class={`chip ${kind}`}>{children}</span>;

export const Empty = ({ children }: { children: ComponentChildren }) => <div class="empty">{children}</div>;
export const Busy = ({ children }: { children: ComponentChildren }) => (
  <span class="row"><span class="spin" aria-hidden="true" />{children}</span>
);
export const Banner = ({ kind = "", children, action }: { kind?: "" | "err" | "warn" | "ok"; children: ComponentChildren; action?: ComponentChildren }) => (
  <div class={`banner ${kind}`} role={kind === "err" ? "alert" : "status"}><div class="grow">{children}</div>{action}</div>
);

export const Field = ({ label, help, error, children, class: cls }: { label: string; help?: ComponentChildren; error?: string | null; children: ComponentChildren; class?: string }) => (
  <label class={`field ${cls ?? ""}`}>
    <span class="lab">{label}</span>
    {children}
    {error ? <span class="err" role="alert">{error}</span> : help ? <span class="help">{help}</span> : null}
  </label>
);

export const Toggle = ({ checked, onChange, label, ariaLabel }: { checked: boolean; onChange: (v: boolean) => void; label: string; ariaLabel?: string }) => (
  <label class="check">
    <span class="toggle"><input type="checkbox" checked={checked} aria-label={ariaLabel} onChange={(e) => onChange((e.target as HTMLInputElement).checked)} /><i /></span>
    <span>{label}</span>
  </label>
);

export const Check = ({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label: string }) => (
  <label class="check"><input type="checkbox" checked={checked} onChange={(e) => onChange((e.target as HTMLInputElement).checked)} />{label}</label>
);

export const Markdown = ({ text }: { text: string }) => <div class="md" dangerouslySetInnerHTML={{ __html: renderMarkdown(text) }} />;

/** A text input that commits on blur and Enter, reverts on Escape. */
export function CommitInput({ value, onCommit, type = "text", class: cls, placeholder, ariaLabel, autoFocus }: { value: string; onCommit: (v: string) => void; type?: string; class?: string; placeholder?: string; ariaLabel?: string; autoFocus?: boolean }) {
  const [draft, setDraft] = useState(value);
  useEffect(() => setDraft(value), [value]);
  return (
    <input
      class={`inp ${cls ?? ""}`}
      type={type}
      value={draft}
      placeholder={placeholder}
      aria-label={ariaLabel}
      autoFocus={autoFocus}
      onInput={(e) => setDraft((e.target as HTMLInputElement).value)}
      onBlur={() => draft !== value && onCommit(draft)}
      onKeyDown={(e) => {
        if (e.key === "Enter") (e.target as HTMLInputElement).blur();
        if (e.key === "Escape") { e.stopPropagation(); setDraft(value); }
      }}
    />
  );
}

// ---- popouts ----------------------------------------------------------------

export interface PopoutProps {
  title: string;
  id?: number;
  kind?: string;
  width?: number;
  height?: number;
  side?: "right" | "center" | "anchor";
  anchor?: Pop["anchor"];
  actions?: ComponentChildren;
  foot?: ComponentChildren;
  children: ComponentChildren;
}

/** An anchored, non-blocking panel: the canvas stays visible, focus moves in, Escape closes (§27). */
export function Popout({ title, id, width = 560, height, side = "center", anchor, actions, foot, children }: PopoutProps) {
  const ref = useRef<HTMLDivElement>(null);
  const [, reanchor] = useState(0);
  // An anchored popout must follow a window resize rather than keep stale coordinates.
  useEffect(() => {
    const h = () => reanchor((n) => n + 1);
    window.addEventListener("resize", h);
    return () => window.removeEventListener("resize", h);
  }, []);
  useEffect(() => {
    const el = ref.current;
    const prior = document.activeElement as HTMLElement | null;
    const first = el?.querySelector<HTMLElement>("[autofocus], input:not([type=checkbox]):not([disabled]), textarea:not([disabled]), select:not([disabled]), button:not(.icon-btn):not([disabled])") ?? el;
    first?.focus({ preventScroll: true });
    return () => prior?.focus?.({ preventScroll: true });
  }, []);
  const style: JSX.CSSProperties = { width: `${width}px` };
  if (height) style.height = `${height}px`;
  // Follow the trigger even after a reflow: the stored rect is only a fallback.
  const live = anchor?.el?.isConnected ? anchor.el.getBoundingClientRect() : null;
  const ax = live?.x ?? anchor?.x ?? 0, ay = live?.y ?? anchor?.y ?? 0;
  const aw = live?.width ?? anchor?.w ?? 0, ah = live?.height ?? anchor?.h ?? 0;
  if (side === "right") Object.assign(style, { right: "24px", top: "24px", bottom: "24px", maxHeight: "none" });
  else if (side === "anchor" && anchor) {
    const left = Math.max(16, Math.min(window.innerWidth - width - 16, ax + aw - width));
    // Leave at least ~260px below the top and cap the height to what is left, or a tall list runs off the window.
    const top = Math.max(16, Math.min(window.innerHeight - 280, ay + ah + 8));
    Object.assign(style, { left: `${left}px`, top: `${top}px`, maxHeight: `${window.innerHeight - top - 16}px` });
  } else Object.assign(style, { left: "50%", top: "50%", transform: "translate(-50%, -50%)" });
  const closing = id !== undefined && popouts.value.some((p) => p.id === id && p.closing);
  return (
    <div class={`pop ${closing ? "closing" : ""}`} role="dialog" aria-label={title} ref={ref} style={style} tabIndex={-1} data-pop={id}>
      <div class="pop-head">
        <h2>{title}</h2>
        {actions}
        <IconButton icon="close" label="Close" onClick={() => id !== undefined && requestClose(id)} />
      </div>
      {children}
      {foot ? <div class="pop-foot">{foot}</div> : null}
    </div>
  );
}
export const PopBody = ({ children, style }: { children: ComponentChildren; style?: JSX.CSSProperties }) => <div class="pop-body" style={style}>{children}</div>;

// ---- a menu anchored to a point ----------------------------------------------

export interface MenuItem { label: string; onClick?: () => void; disabled?: boolean; reason?: string; divider?: boolean; hint?: string }
export function Menu({ items, at, onClose }: { items: MenuItem[]; at: { x: number; y: number }; onClose: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  const [hl, setHl] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const place = () => {
      const r = el.getBoundingClientRect();
      el.style.left = `${Math.max(8, Math.min(at.x, window.innerWidth - r.width - 8))}px`;
      el.style.top = `${Math.max(8, Math.min(at.y, window.innerHeight - r.height - 8))}px`;
    };
    place();
    const prior = document.activeElement as HTMLElement | null;
    el.querySelector<HTMLElement>("button:not([disabled])")?.focus();
    window.addEventListener("resize", place);
    return () => { window.removeEventListener("resize", place); if (prior?.isConnected) prior.focus?.({ preventScroll: true }); };
  }, []);
  useEffect(() => {
    // A trigger is not "outside": it owns the toggle, so its click can close what it opened.
    const away = (e: MouseEvent) => {
      const target = e.target as Element | null;
      if (ref.current?.contains(target as Node)) return;
      if (target?.closest?.("[data-menu-trigger]")) return;
      onClose();
    };
    const t = setTimeout(() => document.addEventListener("mousedown", away), 0);
    return () => { clearTimeout(t); document.removeEventListener("mousedown", away); };
  }, []);
  const enabled = items.map((it, i) => (it.disabled || it.divider ? -1 : i)).filter((i) => i >= 0);
  return (
    <div class="menu" ref={ref} role="menu" style={{ left: at.x, top: at.y }}
      onKeyDown={(e) => {
        if (e.key === "Escape") { e.stopPropagation(); onClose(); }
        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
          e.preventDefault();
          const at2 = enabled.indexOf(hl);
          const next = enabled[(at2 + (e.key === "ArrowDown" ? 1 : -1) + enabled.length) % enabled.length];
          setHl(next);
          ref.current?.querySelector<HTMLElement>(`[data-i="${next}"]`)?.focus();
        }
      }}>
      {items.map((it, i) => it.divider ? <hr key={i} /> : (
        <button key={i} data-i={i} role="menuitem" disabled={it.disabled} title={it.disabled ? it.reason : undefined} class={i === hl ? "hl" : ""}
          onClick={() => { onClose(); it.onClick?.(); }}>
          <span>{it.label}</span>{it.hint ? <span class="hint">{it.hint}</span> : it.disabled && it.reason ? <span class="hint">{it.reason}</span> : null}
        </button>
      ))}
    </div>
  );
}

// ---- host for popouts' registry, dialogs, toasts -------------------------------

export const ConfirmHost = () => (confirmation.value ? <ConfirmDialog c={confirmation.value} /> : null);

function ConfirmDialog({ c }: { c: NonNullable<typeof confirmation.value> }) {
  const ref = useRef<HTMLDivElement>(null);
  const close = () => (confirmation.value = null);
  useEffect(() => {
    const prior = document.activeElement as HTMLElement | null;
    // Escape works wherever focus is, and Tab stays inside the dialog.
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.preventDefault(); close(); }
      if (e.key !== "Tab") return;
      const f = ref.current?.querySelectorAll<HTMLElement>("button:not([disabled])");
      if (!f?.length) return;
      const first = f[0], last = f[f.length - 1];
      if (!ref.current!.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
      else if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    window.addEventListener("keydown", key);
    ref.current?.querySelector<HTMLElement>("button")?.focus();  // autoFocus is ignored while the opener holds focus
    return () => { window.removeEventListener("keydown", key); if (prior?.isConnected) prior.focus?.({ preventScroll: true }); };
  }, []);
  return (
    <div class="scrim" onMouseDown={(e) => e.target === e.currentTarget && close()}>
      <div class="dialog" role="alertdialog" aria-modal="true" aria-label={c.title} aria-describedby="confirm-body" ref={ref}>
        <h2>{c.title}</h2>
        <div class="sec" id="confirm-body">{c.body}</div>
        <div class="pop-foot" style={{ padding: 0, border: 0, marginTop: 8 }}>
          <Button kind="ghost" onClick={close} autoFocus>Cancel</Button>
          <Button kind={c.danger ? "danger" : "primary"} onClick={async () => { close(); await c.run(); }}>{c.action}</Button>
        </div>
      </div>
    </div>
  );
}

function ToastItem({ t }: { t: Toast }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { slideIn(ref.current); }, []);
  // Hover or focus holds the toast; it resumes only once both have left.
  return (
    <div class="toast row" ref={ref} role={t.error ? "alert" : "status"}
      onMouseEnter={() => pauseToast(t.id)} onMouseLeave={() => { if (!ref.current?.contains(document.activeElement)) resumeToast(t.id); }}
      onFocusIn={() => pauseToast(t.id)} onFocusOut={(e) => { if (!ref.current?.contains(e.relatedTarget as Node | null) && !ref.current?.matches(":hover")) resumeToast(t.id); }}>
      <span>{t.text}</span>
      {t.undo ? <button class="link-btn" style={{ fontWeight: 600 }} onClick={async () => { dismissToast(t.id); await t.undo!(); }}>Undo</button> : null}
      <IconButton icon="close" size={12} label="Dismiss" onClick={() => dismissToast(t.id)} />
    </div>
  );
}

// No aria-live here: each toast carries its own role, and both would announce it twice.
export const ToastHost = () => (
  <div class="toasts">{toasts.value.map((t) => <ToastItem key={t.id} t={t} />)}</div>
);

export function PopoutHost({ registry }: { registry: Record<string, (p: { pop: Pop }) => JSX.Element | null> }) {
  // The mockup dismisses an open popout on a press outside it.
  useEffect(() => {
    const away = (e: MouseEvent) => {
      if (!popouts.value.length) return;
      const t = e.target as Element | null;
      // A trigger owns its toggle, so its press must not dismiss the popout it opened.
      const onTrigger = !!t && popouts.value.some((p) => !p.closing && p.trigger?.contains(t));
      if (onTrigger || t?.closest(".pop, .menu, .palette, .dialog, .scrim, .toasts, [data-pop-trigger]")) return;
      const top = popouts.value.filter((p) => !p.closing).pop();
      if (top) requestClose(top.id);
    };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, []);
  return <div class="pop-layer">{popouts.value.map((p) => { const R = registry[p.kind]; return R ? <R key={p.id} pop={p} /> : null; })}</div>;
}

export const ask = (title: string, body: string, action: string, run: () => void | Promise<void>, danger = false) =>
  (confirmation.value = { title, body, action, danger, run });

// ---- the data grid (§5) --------------------------------------------------------

export interface Col<T> {
  key: string;
  label: string;
  width?: string; // omit for the one stretch column
  money?: boolean;
  sortable?: boolean;
  render?: (row: T) => ComponentChildren;
}
export function DataGrid<T>({ cols, rows, onRow, tight, sort, onSort, more, rowKey, selected, empty }: {
  cols: Col<T>[]; rows: T[]; onRow?: (r: T) => void; tight?: boolean;
  sort?: { key: string; dir: "asc" | "desc" } | null; onSort?: (key: string) => void;
  more?: number; rowKey?: (r: T) => string; selected?: (r: T) => boolean; empty?: string;
}) {
  const template = cols.map((c) => c.width ?? "minmax(0, 1fr)").join(" ");
  const ref = useRef<HTMLDivElement>(null);
  const sig = `${rows.length}:${JSON.stringify(rows[0] ?? null)}:${JSON.stringify(rows[rows.length - 1] ?? null)}`;
  useEffect(() => {
    const el = ref.current;
    if (!el?.animate || document.body.classList.contains("no-anim")) return;
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
    el.animate([{ opacity: 0, transform: "translateY(4px)" }, { opacity: 1, transform: "none" }], { duration: 400, easing: "cubic-bezier(0,0,0.38,0.9)" });
  }, [sig]);
  if (!rows.length && empty) return <Empty>{empty}</Empty>;
  return (
    <div ref={ref} class={`grid ${tight ? "tight" : ""}`} role="table">
      <div class="grid-head" role="row" style={{ gridTemplateColumns: template }}>
        {cols.map((c) => c.sortable && onSort ? (
          <button class={`h ${c.money ? "money" : ""}`} key={c.key} role="columnheader" onClick={() => onSort(c.key)} aria-sort={sort?.key === c.key ? (sort.dir === "asc" ? "ascending" : "descending") : "none"}>
            {c.label}{sort?.key === c.key ? <Icon name={sort.dir === "asc" ? "up" : "down"} size={12} /> : null}
          </button>
        ) : <span class={`h ${c.money ? "money" : ""}`} key={c.key} role="columnheader">{c.label}</span>)}
      </div>
      {rows.map((r, i) => (
        <div class={`grid-row ${onRow ? "click" : ""} ${selected?.(r) ? "selected" : ""}`} role="row" key={rowKey ? rowKey(r) : i}
          style={{ gridTemplateColumns: template }} tabIndex={onRow ? 0 : undefined}
          onClick={() => onRow?.(r)}
          onKeyDown={(e) => { if (onRow && (e.key === "Enter" || e.key === " ") && e.target === e.currentTarget) { e.preventDefault(); onRow(r); } }}>
          {cols.map((c) => (
            <span class={`${c.money ? "money row" : "ell"}`} key={c.key} role="cell" title={c.render ? undefined : String((r as any)[c.key] ?? EM)}>
              {c.render ? c.render(r) : String((r as any)[c.key] ?? EM)}
            </span>
          ))}
        </div>
      ))}
      {more && more > 0 ? <div class="grid-more">+{more} more</div> : null}
    </div>
  );
}

/** A select over {id,label} pairs. */
export function Select({ value, options, onChange, label, class: cls, disabled }: { value: string; options: { id: string; label: string }[]; onChange: (v: string) => void; label: string; class?: string; disabled?: boolean }) {
  return (
    <select class={`sel ${cls ?? ""}`} aria-label={label} disabled={disabled} value={value} onChange={(e) => onChange((e.target as HTMLSelectElement).value)}>
      {options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
    </select>
  );
}

/** Searchable category picker: type to filter, click to choose. */
export function CategoryPicker({ options, value, onChange }: { options: string[]; value: string; onChange: (v: string) => void }) {
  const [q, setQ] = useState("");
  const list = options.filter((o) => o.toLowerCase().includes(q.toLowerCase()));
  return (
    <div class="col" style={{ gap: 6 }}>
      <input class="inp" placeholder="Search categories" aria-label="Search categories" value={q} onInput={(e) => setQ((e.target as HTMLInputElement).value)} />
      <div class="cat-pick" role="listbox" aria-label="Categories">
        {list.length ? list.map((o) => <button key={o} role="option" aria-selected={o === value} class={o === value ? "on" : ""} onClick={() => onChange(o)}>{o}</button>) : <div class="empty">No categories match "{q}".</div>}
      </div>
    </div>
  );
}

/** Read-only / Ask first / Auto: how much the assistant may change on its own. */
export const AI_MODES = [
  { id: "ro", label: "Read-only", writes: false, confirm: false, said: "Read-only: edits only preview" },
  { id: "ask", label: "Ask first", writes: true, confirm: true, said: "Ask first: edits wait for Apply" },
  { id: "auto", label: "Auto", writes: true, confirm: false, said: "Auto-apply: edits apply straight away, with Undo" },
] as const;
export const aiMode = () => (!boot.value?.ai.writes ? "ro" : boot.value.ai.confirm ? "ask" : "auto");
export const setAiMode = (m: (typeof AI_MODES)[number]) => run(() => api.patch("/api/settings", { ai_writes: m.writes, ai_confirm: m.confirm }), m.said);

export function ModeSeg() {
  const mode = aiMode();
  return (
    <div class="seg" role="group" aria-label="What the assistant may change">
      {AI_MODES.map((m) => <button key={m.id} class={mode === m.id ? "on" : ""} onClick={() => setAiMode(m)}>{m.label}</button>)}
    </div>
  );
}

/** Changes the assistant proposed under Ask first, waiting for a decision. */
export function Proposals() {
  const list = boot.value?.ai.proposals ?? [];
  if (!list.length) return null;
  const decide = async (id: string, verb: "approve" | "reject") => {
    try {
      const r = await api.post<{ undo_id?: string }>(`/api/proposals/${id}/${verb}`);
      await refresh();
      if (verb === "approve") {
        const undo = r.undo_id ? async () => { await run(() => api.post("/api/proposals/undo", { id: r.undo_id }), "Change undone"); } : undefined;
        toast("Change applied", undo);
      } else toast("Change rejected");
    } catch (e) { toast(errorText(e), undefined, true); }
  };
  const summary = (p: { tool: string; args: Record<string, any> }) => `${p.tool.replace(/_/g, " ")}: ${Object.entries(p.args).map(([k, v]) => `${k} ${typeof v === "string" ? v : JSON.stringify(v)}`).join(", ")}`;
  return (
    <div class="col" style={{ gap: 8 }}>
      {list.map((p) => (
        <div class="card" key={p.id} style={{ borderColor: "var(--purple)" }}>
          <span class="label">The assistant wants to make this change</span>
          <span class="mono" style={{ fontSize: 12, overflowWrap: "anywhere" }}>{summary(p)}</span>
          <div class="row"><Button small kind="primary" onClick={() => decide(p.id, "approve")}>Approve</Button><Button small kind="ghost" onClick={() => decide(p.id, "reject")}>Reject</Button></div>
        </div>
      ))}
    </div>
  );
}
