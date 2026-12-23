// One renderer per hook. A renderer is a pure function of WidgetData and the tile's measured
// box: it never computes a competing figure, categorises a row or opens the database (§1, App. I).
import type { WidgetData } from "../api";
import { openPop, openRef } from "../state";
import { BillsCalendar, BudgetPace, BudgetReport, BudgetVsActual, CostSummary, DueSoon, Renewals, SpendingCalendar, Subscriptions, Untracked, Upcoming } from "./bills";
import { HeroPL, Ledger, MonthTable, PeriodSummary, PlanVsActual, PredictedIncome, SpentGained, Transactions, WeeklyPL } from "./cash";
import { AIChat } from "./chat";
import { Blank, type BodyProps } from "./kit";
import { Accounts, CategoryDonut, Composition, Cumulative, DailySpend, Forecast, Goals, MetricStrip, NetWorth, PLTrend, Records, SpendByTag, TopMerchants } from "./money";
import { Anomalies, AskCanvas, AuditLog, Consumables, Custom, GoalCoach, ImportHistory, Insight, Notepad, Pending, People, RenewalAdvisor, Rules, TextTile, TileBuilder, Uncategorised } from "./other";

export type { BodyProps, Box } from "./kit";

export const BODIES: Record<string, (p: BodyProps) => any> = {
  hero_pl: HeroPL, period_summary: PeriodSummary, incoming_ledger: Ledger, outgoing_ledger: Ledger, weekly_pl: WeeklyPL,
  plan_vs_actual: PlanVsActual, month_table: MonthTable, predicted_income: PredictedIncome, gained: SpentGained, transactions_recent: Transactions,
  due_soon: DueSoon, subscription_list: Subscriptions, cost_summary: CostSummary, renewal_timeline: Renewals,
  untracked_charges: Untracked, upcoming_expenses: Upcoming, bills_calendar: BillsCalendar,
  budget_pace: BudgetPace, budget_vs_actual: BudgetVsActual, budget_report: BudgetReport,
  daily_spend: DailySpend, spending_calendar: SpendingCalendar, category_donut: CategoryDonut,
  spending_composition: Composition, spend_by_tag: SpendByTag, spent: SpentGained, top_merchants: TopMerchants,
  metric_strip: MetricStrip, record_months: Records, pl_trend: PLTrend,
  savings_goals: Goals, cumulative_savings: Cumulative, savings_record: Records, net_worth: NetWorth,
  liquid_forecast: Forecast, accounts_overview: Accounts,
  people_roster: People, consumables: Consumables,
  uncategorised_review: Uncategorised, pending_categorisation: Pending, rules_overview: Rules,
  ai_chat: AIChat, ai_insight: Insight, ai_anomalies: Anomalies, ai_goal_coach: GoalCoach,
  ai_renewal_advisor: RenewalAdvisor, ai_canvas: AskCanvas, ai_tile_builder: TileBuilder,
  notepad: Notepad, text_tile: TextTile, import_history: ImportHistory, audit_log: AuditLog,
};

// Tiles that are never "No data": they invite input or carry their own empty state.
const ALWAYS = new Set(["ai_chat", "ai_canvas", "ai_tile_builder", "notepad", "text_tile", "audit_log", "import_history", "rules_overview", "bills_calendar", "budget_pace", "budget_vs_actual", "budget_report", "ai_insight", "ai_anomalies", "ai_goal_coach", "ai_renewal_advisor", "pending_categorisation"]);

// An empty tile says what is missing and, where one step fixes it, offers that step. A hook
// with no data says nothing about other periods, so these never claim there is nothing at all.
const NOTHING = "Nothing planned in this period.";
const PLAN_EMPTY: Record<string, string> = {
  hero_pl: NOTHING, period_summary: NOTHING, plan_vs_actual: NOTHING,
  incoming_ledger: "No income planned in this period.", outgoing_ledger: "No payments planned in this period.",
  weekly_pl: "Needs at least two weeks with planned amounts.", predicted_income: "No income expected in that period.",
  due_soon: "Nothing overdue or due soon.", subscription_list: "No shared costs in this period.",
  cost_summary: "No subscriptions or shared costs.", renewal_timeline: "No renewals coming up.",
  upcoming_expenses: "Nothing coming up.", budget_pace: "No budgets in this period.",
};
const SPEND_EMPTY = new Set(["daily_spend", "spending_calendar", "category_donut", "spending_composition", "spend_by_tag"]);
const EMPTY_TEXT: Record<string, string> = {
  untracked_charges: "No untracked repeat charges.", uncategorised_review: "Nothing to categorise.",
  pending_categorisation: "Nothing waiting for review.", metric_strip: "Not enough history yet.",
  cumulative_savings: "No savings recorded yet.", savings_goals: "No goals yet.",
  people_roster: "No people yet.", consumables: "Nothing tracked yet.",
};

export function TileBody({ data, ...props }: Omit<BodyProps, "data"> & { data: WidgetData | null }) {
  const { hook } = props;
  if (!data || (data.is_empty && !ALWAYS.has(hook))) {
    if (PLAN_EMPTY[hook]) return <Blank text={PLAN_EMPTY[hook]} action="Add a recurring bill" onAction={() => openRef({ kind: "new_item" })} />;
    if (SPEND_EMPTY.has(hook)) return <Blank text={data?.note || "No spending in this period."} action="Import a statement" onAction={() => openPop("import", { tab: "file" })} />;
    return <Blank text={data?.note || EMPTY_TEXT[hook] || "Nothing to show yet."} />;
  }
  const Body = BODIES[hook] ?? Custom;
  return <Body {...props} data={data} />;
}
