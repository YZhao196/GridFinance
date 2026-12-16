import type { JSX } from "preact";
import type { Placed, TileResult, WidgetData } from "../api";
import { money } from "../format";
import { Icon, IconButton } from "../components/ui";
import type { TileDef } from "../catalogue";
import { bandsFor } from "../grid";
import { boot, openPop, openRef, setTileConfig } from "../state";
import { ACCOUNT_SCOPED_FALLBACK } from "./scope";
import { TileBody } from "./bodies";

const PERIODS: { id: string; label: string; lens: "month" | "quarter" | "year"; back: number }[] = [
  { id: "month0", label: "This month", lens: "month", back: 0 },
  { id: "month1", label: "Last month", lens: "month", back: 1 },
  { id: "quarter0", label: "This quarter", lens: "quarter", back: 0 },
  { id: "quarter1", label: "Last quarter", lens: "quarter", back: 1 },
  { id: "year0", label: "This year", lens: "year", back: 0 },
  { id: "year1", label: "Last year", lens: "year", back: 1 },
];

function anchorFor(p: (typeof PERIODS)[number], today: string): string {
  const [y, m] = today.split("-").map(Number);
  const d = new Date(y, m - 1, 15);
  if (p.lens === "month") d.setMonth(d.getMonth() - p.back);
  if (p.lens === "quarter") d.setMonth(d.getMonth() - 3 * p.back);
  if (p.lens === "year") d.setFullYear(d.getFullYear() - p.back);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

const currentPeriod = (config: Record<string, any>, today: string) => {
  if (config.start && config.end) return "custom";
  if (!config.period) return "";
  const hit = PERIODS.find((p) => p.lens === config.period && String(config.anchor ?? "").slice(0, 7) === anchorFor(p, today).slice(0, 7))
    ?? PERIODS.find((p) => p.lens === config.period && !config.anchor && p.back === 0);
  return hit?.id ?? "";
};

/** The small remark at the right of a tile's header (the mockup's "Total −$3,353.42", "Anthropic · model"). */
function headNote(hook: string, data: WidgetData | null, ai: { provider: string; model: string }): string | null {
  if (hook === "ai_chat") return ai.provider ? `${ai.provider} · ${ai.model || "no model"}` : null;
  if (!data) return null;
  if (hook === "outgoing_ledger" && data.value !== null) return `Total ${money(-data.value)}`;
  if (hook === "incoming_ledger" && data.value !== null) return `Total ${money(data.value)}`;
  // The calendar's body carries its empty state; repeating it in the header duplicates it.
  if (hook === "bills_calendar") return Number(data.extra?.count ?? 0) > 0 ? data.note : null;
  if (hook.startsWith("ai_") || hook === "text_tile") return null;
  return data.note;
}

// Plan-only tiles whose empty state is fixed by adding a bill.
const BILL_EMPTY = new Set(["due_soon", "incoming_ledger", "outgoing_ledger",
  "upcoming_expenses", "subscription_list"]);

// Tiles that hold lists scroll inside themselves (as in the mockup); the rest never show a scrollbar.
const LISTY = new Set(["incoming_ledger", "outgoing_ledger", "upcoming_expenses", "subscription_list", "transactions_recent", "pending_categorisation", "rules_overview", "audit_log", "import_history", "accounts_overview", "month_table", "budget_pace", "budget_report", "budget_vs_actual", "savings_goals", "people_roster", "consumables", "top_merchants", "untracked_charges", "due_soon", "ai_insight", "ai_anomalies", "ai_goal_coach", "ai_renewal_advisor", "ai_tile_builder", "predicted_income", "spent", "gained", "notepad"]);

export interface TileCardProps {
  placed: Placed;
  def: TileDef;
  result: TileResult | undefined;
  editing: boolean;
  dragging?: boolean;
  resizing?: boolean;
  style: JSX.CSSProperties;
  onGripDown?: (e: PointerEvent) => void;
  onKeyDown?: (e: KeyboardEvent) => void;
  onRemove?: () => void;
  handles?: JSX.Element | null;
  nofly?: boolean;
}

export function TileCard({ placed, def, result, editing, dragging, resizing, style, onGripDown, onKeyDown, onRemove, handles, nofly }: TileCardProps) {
  const b = boot.value!;
  const w = placed.w, h = placed.h;
  const bands = bandsFor(w, h);
  const hook = placed.widget;
  const scoped = (b.account_scoped?.length ? b.account_scoped : ACCOUNT_SCOPED_FALLBACK).includes(hook) && b.accounts.length > 0;
  const views = b.views[hook];
  const showHead = editing || h > 2;
  const data = result?.data ?? null;
  const per = def.period ? currentPeriod(placed.config, b.today) : "";
  const pad = w <= 6 ? 12 : w <= 10 ? 16 : w <= 14 ? 20 : 24;
  const cls = `tile ${LISTY.has(hook) ? "scroll" : ""} ${bands.compact ? "c" : ""} ${editing ? "editing" : ""} ${dragging ? "dragging" : ""} ${resizing ? "resizing" : ""} ${nofly ? "nofly" : ""}`;
  return (
    <div class={cls} style={{ ...style, "--tp": `${pad}px` } as any} tabIndex={0} data-tile={hook} role="group" aria-label={def.name} onKeyDown={onKeyDown}>
      {showHead && (
        <div class="tile-head" data-nodrag="0">
          <span class="name" title={def.name}>{def.name}</span>
          {scoped && w >= 8 && (
            <select aria-label={`${def.name}: account`} data-nodrag="1" value={placed.config.account ?? "total"} onChange={(e) => setTileConfig(hook, { account: (e.target as HTMLSelectElement).value === "total" ? "" : (e.target as HTMLSelectElement).value })}>
              <option value="total">Total</option>
              {b.accounts.map((a) => <option key={a.id} value={a.id}>{a.name}{a.masked ? ` ${a.masked}` : ""}</option>)}
            </select>
          )}
          {def.period && w >= 8 && (
            <select aria-label={`${def.name}: period`} data-nodrag="1" value={per} onChange={(e) => {
              const v = (e.target as HTMLSelectElement).value;
              if (v === "custom") return openPop("range", { hook, config: placed.config });
              if (v === "") return setTileConfig(hook, { period: null, anchor: null, start: null, end: null });
              const p = PERIODS.find((x) => x.id === v)!;
              setTileConfig(hook, { period: p.lens, anchor: anchorFor(p, b.today), start: null, end: null });
            }}>
              <option value="">Canvas period</option>
              {PERIODS.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
              <option value="custom">Custom…</option>
            </select>
          )}
          {views && w >= 8 && (
            <select class="view" aria-label={`${def.name}: view`} data-nodrag="1" value={placed.config.view ?? views[0].id} onChange={(e) => setTileConfig(hook, { view: (e.target as HTMLSelectElement).value })}>
              {views.map((v) => <option key={v.id} value={v.id}>{v.label}</option>)}
            </select>
          )}
          {headNote(hook, data, b.ai) && w >= 10 ? <span class="note">{headNote(hook, data, b.ai)}</span> : null}
          <span class="grip" title="Drag to move" onPointerDown={onGripDown}><Icon name="draggable" size={16} /></span>
          {editing && <IconButton icon="close" label={`Remove ${def.name}`} onClick={onRemove} />}
        </div>
      )}
      <div class="tile-body">
        {result?.error ? <div class="tile-err" role="alert">{result.error}</div>
          : !result ? <div class="tile-nodata"><span class="spin" /></div>
          : !data ? <div class="tile-nodata" style={BILL_EMPTY.has(hook) ? { flexDirection: "column", gap: 6 } : undefined}>
              <span>No data</span>
              {BILL_EMPTY.has(hook) && <button class="link-btn" onClick={() => openRef({ kind: "new_item" })}>Add a recurring bill</button>}
            </div>
          : <TileBody data={data} hook={hook} w={w} h={h} config={placed.config} />}
      </div>
      {handles}
    </div>
  );
}
