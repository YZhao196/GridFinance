// The 52 built-in tiles (FRONTEND.md §6). Names, floors and menu categories are content;
// the data for each comes from its hook.
type Dots = [number, number];
export interface TileDef {
  hook: string;
  name: string;
  category: string;
  min: Dots;
  size: Dots; // the size a newly placed tile gets
  max: Dots;
  period?: boolean; // Spent / Gained carry their own period select (§4.7)
}

export const CATEGORIES = [
  "Cash flow", "Bills & subscriptions", "Budgets", "Spending", "Insights",
  "Savings & net worth", "People & shared", "Review", "Assistant", "Notes & system",
] as const;

// Sizes are width × height in grid dots: the smallest a tile can be dragged to, the size a
// new one gets, and the largest (past it, more room adds nothing).
const t = (hook: string, name: string, category: string, min: Dots, size: Dots, max: Dots, period = false): TileDef =>
  ({ hook, name, category, min, size, max, period });

export const CATALOGUE: TileDef[] = [
  t("hero_pl", "Hero P&L", "Cash flow", [6, 4], [10, 4], [24, 10]),
  t("period_summary", "Period summary", "Cash flow", [7, 4], [16, 4], [32, 7]),
  t("incoming_ledger", "Incoming ledger", "Cash flow", [9, 5], [12, 7], [24, 18]),
  t("outgoing_ledger", "Outgoing ledger", "Cash flow", [9, 5], [12, 7], [24, 18]),
  t("weekly_pl", "Weekly P&L", "Cash flow", [8, 5], [12, 5], [24, 10]),
  t("plan_vs_actual", "Plan vs actual", "Cash flow", [8, 5], [10, 5], [20, 9]),
  t("month_table", "Month-by-month table", "Cash flow", [8, 6], [24, 7], [32, 12]),
  t("predicted_income", "Predicted income", "Cash flow", [6, 4], [8, 5], [16, 12]),
  t("gained", "Gained", "Cash flow", [6, 4], [8, 5], [16, 10], true),
  t("transactions_recent", "Recent transactions", "Cash flow", [9, 6], [12, 8], [32, 12]),

  t("due_soon", "Due soon / overdue", "Bills & subscriptions", [6, 4], [6, 4], [16, 12]),
  t("subscription_list", "Subscription list", "Bills & subscriptions", [8, 5], [12, 6], [28, 16]),
  t("cost_summary", "Cost summary", "Bills & subscriptions", [6, 4], [8, 4], [16, 10]),
  t("renewal_timeline", "Renewal timeline", "Bills & subscriptions", [10, 5], [24, 5], [32, 12]),
  t("untracked_charges", "Untracked charges", "Bills & subscriptions", [8, 5], [10, 5], [20, 10]),
  t("upcoming_expenses", "Upcoming expenses", "Bills & subscriptions", [7, 5], [12, 7], [20, 16]),
  t("bills_calendar", "Bills calendar", "Bills & subscriptions", [8, 6], [16, 8], [28, 14]),

  t("budget_pace", "Budget pace", "Budgets", [7, 5], [8, 6], [16, 14]),
  t("budget_vs_actual", "Budget vs actual", "Budgets", [8, 5], [24, 6], [32, 16]),
  t("budget_report", "Budget report", "Budgets", [8, 5], [16, 6], [32, 16]),

  t("daily_spend", "Daily spend", "Spending", [8, 4], [12, 5], [32, 10]),
  t("spending_calendar", "Spending calendar", "Spending", [8, 6], [16, 8], [28, 14]),
  t("category_donut", "Category donut", "Spending", [7, 5], [10, 6], [20, 10]),
  t("spending_composition", "Spending composition", "Spending", [8, 5], [16, 5], [32, 9]),
  t("spend_by_tag", "Spend by tag", "Spending", [6, 4], [8, 5], [16, 11]),
  t("spent", "Spent", "Spending", [6, 4], [8, 4], [16, 10], true),
  t("top_merchants", "Top merchants", "Spending", [6, 5], [8, 6], [16, 11]),

  t("metric_strip", "Metric strip", "Insights", [10, 4], [24, 4], [32, 8]),
  t("record_months", "Record months", "Insights", [8, 4], [16, 4], [24, 6]),
  t("pl_trend", "P&L trend", "Insights", [8, 5], [12, 6], [32, 12]),

  t("savings_goals", "Goals", "Savings & net worth", [6, 4], [8, 4], [24, 12]),
  t("cumulative_savings", "Cumulative savings", "Savings & net worth", [8, 4], [12, 5], [32, 12]),
  t("savings_record", "Savings record", "Savings & net worth", [8, 4], [16, 4], [24, 6]),
  t("net_worth", "Net worth", "Savings & net worth", [6, 4], [8, 5], [24, 12]),
  t("liquid_forecast", "Liquid-balance forecast", "Savings & net worth", [10, 6], [24, 7], [32, 14]),
  t("accounts_overview", "Accounts", "Savings & net worth", [8, 5], [12, 6], [24, 14]),

  t("people_roster", "People", "People & shared", [7, 5], [8, 5], [20, 14]),
  t("consumables", "Consumables", "People & shared", [6, 4], [8, 5], [24, 12]),

  t("uncategorised_review", "Uncategorised review", "Review", [8, 3], [8, 3], [16, 10]),
  t("pending_categorisation", "Pending categorisation", "Review", [8, 5], [8, 6], [18, 10]),
  t("rules_overview", "Categorisation rules", "Review", [8, 5], [12, 7], [24, 13]),

  t("ai_chat", "AI chat", "Assistant", [8, 8], [8, 10], [24, 18]),
  t("ai_insight", "Insight digest", "Assistant", [6, 4], [8, 5], [18, 8]),
  t("ai_anomalies", "Anomaly watch", "Assistant", [6, 4], [8, 5], [18, 11]),
  t("ai_goal_coach", "Goal coach", "Assistant", [7, 4], [8, 6], [18, 11]),
  t("ai_renewal_advisor", "Renewal advisor", "Assistant", [8, 5], [16, 6], [28, 12]),
  t("ai_canvas", "Ask this canvas", "Assistant", [6, 4], [8, 4], [16, 5]),
  t("ai_tile_builder", "Tile builder", "Assistant", [8, 4], [12, 5], [24, 11]),

  t("notepad", "Notepad", "Notes & system", [7, 6], [8, 8], [24, 18]),
  t("text_tile", "Text", "Notes & system", [4, 3], [8, 3], [32, 18]),
  t("import_history", "Import history", "Notes & system", [8, 5], [12, 6], [24, 12]),
  t("audit_log", "Audit log", "Notes & system", [8, 5], [12, 7], [24, 16]),
];

export const BY_HOOK = new Map(CATALOGUE.map((d) => [d.hook, d]));

export function defFor(hook: string, custom: { id: string; title: string }[] = []): TileDef {
  const found = BY_HOOK.get(hook);
  if (found) return found;
  const own = hook.startsWith("custom:");
  const title = own ? custom.find((c) => c.id === hook.slice(7))?.title ?? "Custom tile" : hook;
  return t(hook, title, own ? "Assistant" : "Notes & system", [6, 4], [8, 4], [24, 14]);
}
