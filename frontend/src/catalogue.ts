// The 50 built-in tiles (FRONTEND.md §6). Names, floors and menu categories are content;
// the data for each comes from its hook.
export interface TileDef {
  hook: string;
  name: string;
  category: string;
  size: [number, number]; // the size a newly placed tile gets
  period?: boolean; // Spent / Gained carry their own period select (§4.7)
}

export const CATEGORIES = [
  "Cash flow", "Bills & subscriptions", "Budgets", "Spending", "Insights",
  "Savings & net worth", "People & shared", "Review", "Assistant", "Notes & system",
] as const;

// Widths are listed in the mockup's twelve-column units; the square dot grid is twice as
// fine, so a new tile spans two dots per mockup column. Heights are already in dot rows.
const t = (hook: string, name: string, category: string, size: [number, number], period = false): TileDef =>
  ({ hook, name, category, size: [size[0] * 2, size[1]], period });

export const CATALOGUE: TileDef[] = [
  t("hero_pl", "Hero P&L", "Cash flow", [5, 4]),
  t("period_summary", "Period summary", "Cash flow", [8, 4]),
  t("incoming_ledger", "Incoming ledger", "Cash flow", [6, 7]),
  t("outgoing_ledger", "Outgoing ledger", "Cash flow", [6, 7]),
  t("weekly_pl", "Weekly P&L", "Cash flow", [6, 4]),
  t("plan_vs_actual", "Plan vs actual", "Cash flow", [5, 4]),
  t("month_table", "Month-by-month table", "Cash flow", [12, 7]),
  t("predicted_income", "Predicted income", "Cash flow", [4, 5]),
  t("gained", "Gained", "Cash flow", [4, 5], true),
  t("transactions_recent", "Recent transactions", "Cash flow", [6, 8]),

  t("due_soon", "Due soon / overdue", "Bills & subscriptions", [3, 4]),
  t("subscription_list", "Subscription list", "Bills & subscriptions", [6, 6]),
  t("cost_summary", "Cost summary", "Bills & subscriptions", [4, 3]),
  t("renewal_timeline", "Renewal timeline", "Bills & subscriptions", [12, 5]),
  t("untracked_charges", "Untracked charges", "Bills & subscriptions", [5, 5]),
  t("upcoming_expenses", "Upcoming expenses", "Bills & subscriptions", [6, 7]),
  t("bills_calendar", "Bills calendar", "Bills & subscriptions", [8, 7]),

  t("budget_pace", "Budget pace", "Budgets", [4, 6]),
  t("budget_vs_actual", "Budget vs actual", "Budgets", [12, 6]),
  t("budget_report", "Budget report", "Budgets", [8, 6]),

  t("daily_spend", "Daily spend", "Spending", [6, 4]),
  t("spending_calendar", "Spending calendar", "Spending", [8, 6]),
  t("category_donut", "Category donut", "Spending", [5, 5]),
  t("spending_composition", "Spending composition", "Spending", [8, 4]),
  t("spend_by_tag", "Spend by tag", "Spending", [4, 4]),
  t("spent", "Spent", "Spending", [4, 5], true),
  t("top_merchants", "Top merchants", "Spending", [4, 5]),

  t("metric_strip", "Metric strip", "Insights", [12, 3]),
  t("record_months", "Record months", "Insights", [8, 3]),
  t("pl_trend", "P&L trend", "Insights", [6, 5]),

  t("savings_goals", "Goals", "Savings & net worth", [4, 4]),
  t("cumulative_savings", "Cumulative savings", "Savings & net worth", [6, 4]),
  t("savings_record", "Savings record", "Savings & net worth", [8, 3]),
  t("net_worth", "Net worth", "Savings & net worth", [4, 4]),
  t("liquid_forecast", "Liquid-balance forecast", "Savings & net worth", [12, 5]),
  t("accounts_overview", "Accounts", "Savings & net worth", [6, 5]),

  t("people_roster", "People", "People & shared", [4, 4]),
  t("consumables", "Consumables", "People & shared", [4, 4]),

  t("uncategorised_review", "Uncategorised review", "Review", [4, 3]),
  t("pending_categorisation", "Pending categorisation", "Review", [4, 5]),
  t("rules_overview", "Categorisation rules", "Review", [6, 6]),

  t("ai_chat", "AI chat", "Assistant", [4, 7]),
  t("ai_insight", "Insight digest", "Assistant", [4, 4]),
  t("ai_anomalies", "Anomaly watch", "Assistant", [4, 4]),
  t("ai_goal_coach", "Goal coach", "Assistant", [4, 4]),
  t("ai_renewal_advisor", "Renewal advisor", "Assistant", [8, 5]),
  t("ai_canvas", "Ask this canvas", "Assistant", [4, 3]),
  t("ai_tile_builder", "Tile builder", "Assistant", [6, 4]),

  t("notepad", "Notepad", "Notes & system", [4, 6]),
  t("text_tile", "Text", "Notes & system", [4, 3]),
  t("import_history", "Import history", "Notes & system", [6, 5]),
  t("audit_log", "Audit log", "Notes & system", [6, 6]),
];

export const BY_HOOK = new Map(CATALOGUE.map((d) => [d.hook, d]));

export function defFor(hook: string, custom: { id: string; title: string }[] = []): TileDef {
  const found = BY_HOOK.get(hook);
  if (found) return found;
  if (hook.startsWith("custom:")) {
    const tile = custom.find((c) => c.id === hook.slice(7));
    return t(hook, tile?.title ?? "Custom tile", "Assistant", [4, 4]);
  }
  return t(hook, hook, "Notes & system", [4, 4]);
}
