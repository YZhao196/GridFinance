// The assistant's pure parts: the transcript folded into turns, and the task list.

export interface Attached { id: string; name: string; size: number; kept: boolean; available: boolean }
export interface ChatMsg { id: string; role: "user" | "assistant" | "tool"; content: string; thinking: string; tool_calls: any[]; files?: Attached[] }
export interface Step { id: string; name: string; label: string; args: unknown; result?: string; state: "running" | "ok" | "wait" | "fail"; note: string }
export interface AiTurn { role: "assistant"; id: string; ids: string[]; text: string; thinking: string; steps: Step[] }
export type Turn = { role: "user"; id: string; text: string; files: Attached[] } | AiTurn;

/** What a tool's answer means to the person watching. */
export function stepState(content: string, isError: boolean): Pick<Step, "state" | "note"> {
  let data: any = null;
  try { data = JSON.parse(content); } catch { /* a few tools answer in plain text */ }
  if (data?.pending_approval) return { state: "wait", note: "waiting for you" };
  if (isError || data?.error) return { state: "fail", note: String(data?.error ?? "failed") };
  if (Array.isArray(data)) return { state: "ok", note: `${data.length} found` };
  if (typeof data?.total === "number") return { state: "ok", note: `${data.total} found` };
  return { state: "ok", note: data?.ok ? "done" : "" };
}

/** Tool rounds are stored as separate messages; one turn holds the steps and the answer. */
export function fold(msgs: ChatMsg[]): Turn[] {
  const turns: Turn[] = [];
  let open: AiTurn | null = null;
  for (const m of msgs) {
    if (m.role === "user") { open = null; turns.push({ role: "user", id: m.id, text: m.content, files: m.files ?? [] }); continue; }
    if (m.role === "tool") {
      const meta = m.tool_calls?.[0] ?? {};
      const step = open?.steps.find((s) => s.id === meta.tool_call_id);
      if (step) Object.assign(step, stepState(m.content, !!meta.is_error), { result: m.content });
      open?.ids.push(m.id);
      continue;
    }
    const calls = m.tool_calls ?? [];
    if (!open) { open = { role: "assistant", id: m.id, ids: [], text: "", thinking: "", steps: [] }; turns.push(open); }
    open.ids.push(m.id);
    if (m.thinking) open.thinking = [open.thinking, m.thinking].filter(Boolean).join("\n\n");
    for (const c of calls) open.steps.push({ id: c.id, name: c.name, label: c.label ?? c.name, args: c.arguments, state: "running", note: "" });
    if (m.content.trim()) open.text = [open.text, m.content].filter(Boolean).join("\n\n");
    if (!calls.length) open = null; // a reply that asks for nothing ends the turn
  }
  return turns;
}

/** What each tool does, in the user's words; the server's descriptions are written for the model. */
export const TOOL_HINTS: Record<string, string> = {
  get_finance_context: "Balances, recent spending, open questions",
  search_transactions: "Find payments by name, date or amount",
  get_spending_summary: "Totals by category, merchant and month",
  list_uncategorised: "Payments that have no category yet",
  list_review_items: "Questions about unclear payments",
  set_category: "Put one payment in a category",
  create_rule: "Categorise similar payments automatically",
  add_note: "Attach a note to a payment",
  write_summaries: "Write a summary for each financial year",
  read_profile: "Your profile notes",
  append_to_profile: "Add a lasting fact to your profile",
  list_categories: "Your category names",
  list_recurring: "Subscriptions and repeat payments",
  upcoming_expenses: "Bills due in the coming weeks",
  list_notes: "Your notepad tabs",
  read_note: "One notepad tab in full",
  create_note: "Add a notepad tab",
  append_to_note: "Add to the end of a note",
  add_expense: "Add a bill or planned expense",
  create_custom_tile: "Make a new dashboard tile from a query",
  list_custom_tiles: "Custom tiles and their queries",
  run_custom_tile: "Figures from one custom tile",
  late_payments: "Overdue bills and likely matching payments",
  settle_bill: "Mark a bill paid, unpaid, moved or skipped",
  save_goal: "Create or update a savings goal",
  update_bill: "Change a bill's amount, name or end date",
  list_documents: "Names, categories and expiry dates of documents",
  save_document: "Keep an attached file, or update a kept one",
  list_audit: "Recent changes to your data",
  read_tile: "The figures behind any dashboard tile",
  query_sql: "Read-only database query for anything else",
};

export const toolTitle = (name: string) => (name === "query_sql" ? "Query with SQL" : (name[0]?.toUpperCase() ?? "") + name.slice(1).replace(/_/g, " "));

export const conversationText = (msgs: ChatMsg[]) =>
  fold(msgs).map((t) => (t.role === "user" ? `You: ${[...t.files.map((f) => `[${f.name}]`), t.text].join(" ")}` : `Assistant: ${[...t.steps.map((s) => `[${s.label}]`), t.text].filter(Boolean).join("\n")}`)).join("\n\n");

/** A note's title from a reply: its first line, without the markdown. */
export const noteTitle = (text: string) => (text.split("\n").find((l) => l.trim()) ?? "Assistant reply").replace(/[#*_`>|]/g, "").trim().slice(0, 48) || "Assistant reply";

export interface Task { label: string; hint: string; prompt: string; fill?: boolean; writes?: boolean; attach?: boolean }

export const ASK = {
  worth: "What makes up my net worth, and how has it moved over the last six months?",
  spent: "Where did my money go this month? Compare it with last month and name the biggest changes.",
  due: "What is due in the next 7 days, and can my balances cover it?",
  overdue: "Check my overdue bills against my bank transactions and mark the ones that were actually paid.",
  uncategorised: "Categorise my uncategorised transactions. Where a merchant repeats, add a rule too.",
};

export const TASKS: { group: string; tasks: Task[] }[] = [
  { group: "Understand", tasks: [
    { label: "Where did my money go?", hint: "This month against last", prompt: ASK.spent },
    { label: "Monthly check-up", hint: "Spending, budgets, bills, and three things to do", prompt: "Do a monthly check-up: income against spending, budgets that are over, overdue bills and anything unusual. Finish with the three things I should do." },
    { label: "Review subscriptions", hint: "What they cost, and what has gone up", prompt: "List my recurring payments with their monthly cost. Point out price rises and any that are not in my plan." },
  ] },
  { group: "Documents", tasks: [
    { label: "File a document…", hint: "Attach it, and I name, sort and date it", prompt: "File the attached document: pick the category, and note any renewal or expiry date.", fill: true, writes: true, attach: true },
    { label: "Read a bill or receipt…", hint: "Attach it to add the bill or match the payment", prompt: "Read the attached bill. Check whether it is already in my plan or paid, and add it if not.", fill: true, writes: true, attach: true },
    { label: "What expires soon?", hint: "Policies, warranties and renewals", prompt: "Which of my documents expire in the next 90 days, and is there a bill that goes with each?" },
  ] },
  { group: "Tidy up", tasks: [
    { label: "Categorise new spending", hint: "Files transactions and adds rules", prompt: ASK.uncategorised, writes: true },
    { label: "Match overdue bills", hint: "Marks the ones your bank shows as paid", prompt: ASK.overdue, writes: true },
    { label: "Answer review questions", hint: "One at a time, together", prompt: "Go through my open review questions with me, one at a time.", writes: true },
  ] },
  { group: "Plan ahead", tasks: [
    { label: "Plan next month", hint: "Income, bills and what is left", prompt: "Plan next month: expected income, bills due and what is left over. Flag anything that does not fit." },
    { label: "Can I afford…?", hint: "Checked against bills and balances", prompt: "Can I afford ", fill: true },
    { label: "Add a bill…", hint: "Say what, how much and when", prompt: "Add a bill: ", fill: true, writes: true },
    { label: "Set a savings goal…", hint: "Say what for and how much", prompt: "Set a savings goal: ", fill: true, writes: true },
    { label: "A price changed…", hint: "Updates a bill or ends a subscription", prompt: "Update this bill: ", fill: true, writes: true },
  ] },
];

const task = (label: string) => TASKS.flatMap((g) => g.tasks).find((t) => t.label === label)!;
export const STARTERS = ["Where did my money go?", "Monthly check-up", "Categorise new spending", "Can I afford…?"].map(task);
