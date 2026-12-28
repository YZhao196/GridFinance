"""The assistant's tools — read first, write behind a switch (§24)."""

from __future__ import annotations

import json
import math
import re
from datetime import date, datetime, timedelta

from finance_tool.assistant.context import (
    finance_context,
    profile_digest,
    profile_is_external,
    sanitise_untrusted,
)
from finance_tool.engine import analytics as an
from finance_tool.engine import audit as auditlog
from finance_tool.engine import categories as cats
from finance_tool.engine import categorise as cat
from finance_tool.engine import detect as det
from finance_tool.engine import exports
from finance_tool.engine import ledger as led
from finance_tool.engine import periods as per
from finance_tool.engine import recurrence as rec
from finance_tool.engine import review
from finance_tool.hooks import library as hooks
from finance_tool.hooks.scope import scoped_context
from finance_tool.hooks.types import HookContext
from finance_tool.llm.base import ToolSpec
from finance_tool import query as sqlquery
from finance_tool import tiles as custom_tiles
from finance_tool.store import documents
from finance_tool.store.entities import EXPENSE, CustomTile, Goal, Item, Note, Proposal, Rule
from finance_tool.store.store import Store, StoreError, new_id
from finance_tool.words import plural

WRITE_TOOLS = {"set_category", "create_rule", "add_note", "append_to_profile",
               "write_summaries", "create_note", "append_to_note", "add_expense",
               "create_custom_tile", "settle_bill", "save_goal", "update_bill",
               "save_document"}
MAX_AMOUNT = 1e12
SETTLE_ACTIONS = {"paid", "unpaid", "reschedule", "skip", "unskip"}
# Every tool that executes SQL over the ledger. They share one provider capability: if a
# remote provider may not run `query_sql`, it may not run any of these either.
SQL_TOOLS = {"query_sql", "create_custom_tile", "run_custom_tile"}
MATCH_TYPES = {"contains", "equals", "regex", "merchant"}


def transaction_is_untrusted(txn) -> bool:
    """Whether a row's text may have been authored outside the app.

    New rows carry ``provenance``. Rows written before it existed are inferred from the
    import markers; ``demo`` fixtures and hand-entered rows are trusted.
    """
    provenance = getattr(txn, "provenance", "") or ""
    if provenance == "user":
        return False
    if provenance == "imported":
        return True
    source = str(getattr(txn, "source", "") or "")
    if source and source != "demo" and not source.startswith("demo:"):
        return True
    return bool(getattr(txn, "import_id", None))


def store_has_untrusted(store: Store) -> bool:
    return any(transaction_is_untrusted(txn) for txn in store.doc.transactions)


def _write_is_untrusted(store: Store, name: str, args: dict) -> bool:
    """Whether this call could have been triggered by an imported row.

    A write that names a transaction is gated only when that row is untrusted (a trusted
    row stays directly editable). Every other write — adding a bill, settling one,
    defining or writing summaries — cannot point at the row that prompted it, so it is
    gated whenever the ledger holds imported text at all.
    """
    txn_id = str(args.get("transaction_id") or "")
    if txn_id and name in {"set_category", "add_note"}:
        txn = store.view().transaction(txn_id)
        # A missing row is an ordinary tool error, not an approval-gated write.
        return txn is not None and transaction_is_untrusted(txn)
    if name in WRITE_TOOLS:
        return store_has_untrusted(store)
    return False


def reads_documents(store: Store, name: str, args, result: str, today: date) -> bool:
    """Whether this answer can carry a document's name or note: text somebody else wrote.

    Decided by where the answer comes from, not by matching the text, so cut or joined text
    still counts and an ordinary word used as a name does not.
    """
    args = args if isinstance(args, dict) else {}
    try:
        answer = json.loads(result)
    except ValueError:
        answer = None
    if name == "list_documents":
        return isinstance(answer, dict) and bool(answer.get("items"))
    if name == "save_document":
        return isinstance(answer, dict) and "name" in answer
    if name == "list_audit":
        return isinstance(answer, list) and any(
            _names_a_document(row.get("action"), row.get("target")) for row in answer)
    if name == "read_tile":
        return str(args.get("hook_id") or "").strip() == "alerts" and bool(documents.expiring(store.doc.files, today))
    sql = ""
    if name in ("query_sql", "create_custom_tile"):
        sql = str(args.get("sql") or "")
    elif name == "run_custom_tile":
        sql = next((t.sql for t in store.doc.custom_tiles
                    if t.id == str(args.get("tile_id") or "")), "")
    # Judged on the query, whatever came back: an SQL error can quote the value it choked on.
    tables = set(re.findall(r"\b(files|audit|proposals|meta)\b", sql.lower()))
    return (({"files", "meta"} & tables and bool(store.doc.files))  # meta: undo records
            or ("audit" in tables
                and any(_names_a_document(e.action, e.target) for e in store.doc.audit))
            or ("proposals" in tables
                and any(p.tool == "save_document" for p in store.doc.proposals)))


def _names_a_document(action, target) -> bool:
    """Whether an audit entry's detail holds a document's name or note."""
    return (action in ("add_document", "edit_document", "delete_document")
            or (action == "reject_ai_change" and target == "save_document"))


def _json(payload) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


def _date(value, default=None) -> date | None:
    if value in (None, ""):
        return default
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise ValueError(f"{value!r} is not an ISO date") from exc


def _category_names(view) -> list[str]:
    return sorted(set(cats.names()) | set(cat.categories_in_use(view)),
                  key=str.casefold)


def _widget_payload(data) -> dict | None:
    if data is None:
        return None
    return {
        "value": data.value,
        "delta": data.delta,
        "sign": data.effective_sign,
        "note": data.note,
        "series": [[day.isoformat(), value] for day, value in (data.series or [])],
        "rows": [
            {"label": row.label, "value": row.value, "detail": row.detail,
             "sign": row.sign, "tags": list(row.tags), "reference": row.reference}
            for row in (data.rows or [])
        ],
        "extra": data.extra,
    }


def _transaction_payload(txn) -> dict:
    return {
        "id": txn.id,
        "date": txn.date.isoformat() if txn.date else None,
        "amount": txn.amount,
        "description": txn.description,
        "merchant": txn.merchant,
        "account": txn.account,
        "category": txn.category,
        "tags": list(txn.tags),
        "needs_review": txn.needs_review,
        "provenance": txn.provenance or ("imported" if transaction_is_untrusted(txn)
                                         else "user"),
    }


TOOL_SPECS: list[ToolSpec] = [
    ToolSpec("get_finance_context",
             "Snapshot of accounts, balances, recent spending and outstanding review items.",
             {"type": "object", "properties": {}, "additionalProperties": False}),
    ToolSpec("search_transactions",
             "Find transactions. Use this for any question about specific spending.",
             {"type": "object", "properties": {
                 "query": {"type": "string", "description": "Substring of description or merchant"},
                 "start": {"type": "string", "description": "ISO date YYYY-MM-DD, inclusive"},
                 "end": {"type": "string", "description": "ISO date YYYY-MM-DD, inclusive"},
                 "category": {"type": "string", "description": "Exact category name"},
                 "account": {"type": "string", "description": "Account id"},
                 "limit": {"type": "integer", "description": "Max rows, default 50"}},
              "additionalProperties": False}),
    ToolSpec("get_spending_summary",
             "Totals by category, merchant and month for a date range.",
             {"type": "object", "properties": {"start": {"type": "string"},
                                               "end": {"type": "string"}},
              "additionalProperties": False}),
    ToolSpec("list_uncategorised", "List transactions with no category yet.",
             {"type": "object", "properties": {"limit": {"type": "integer"}},
              "additionalProperties": False}),
    ToolSpec("list_review_items",
             "Questions waiting for the user about ambiguous transactions.",
             {"type": "object", "properties": {}, "additionalProperties": False}),
    ToolSpec("set_category", "Assign a category to one transaction.",
             {"type": "object", "properties": {
                 "transaction_id": {"type": "string"},
                 "category": {"type": "string"}},
              "required": ["transaction_id", "category"],
              "additionalProperties": False}),
    ToolSpec("create_rule",
             "Create a rule so future matching transactions are categorised automatically.",
             {"type": "object", "properties": {
                 "pattern": {"type": "string", "description": "Text to match"},
                 "category": {"type": "string"},
                 "match_type": {"type": "string",
                                "enum": ["contains", "equals", "regex", "merchant"]}},
              "required": ["pattern", "category"], "additionalProperties": False}),
    ToolSpec("add_note", "Attach a note to a transaction.",
             {"type": "object", "properties": {
                 "transaction_id": {"type": "string"},
                 "note": {"type": "string"}},
              "required": ["transaction_id", "note"], "additionalProperties": False}),
    ToolSpec("write_summaries",
             "Write the markdown summary for each financial year that has transactions.",
             {"type": "object", "properties": {}, "additionalProperties": False}),
    ToolSpec("read_profile", "Read the user's life/finance profile notes.",
             {"type": "object", "properties": {}, "additionalProperties": False}),
    ToolSpec("list_documents",
             "Documents the user keeps: name, category, date, expiry and note. Not their "
             "contents; you only read files attached to the conversation.",
             {"type": "object", "properties": {
                 "category": {"type": "string"}, "query": {"type": "string"}},
              "additionalProperties": False}),
    ToolSpec("save_document",
             "Keep an attached file in Documents, or update a kept one: name, category "
             "(Tax, Insurance, Receipts, Statements, Contracts, Identity, Warranty or "
             "Other), date, expiry date and note. Only what you give changes.",
             {"type": "object", "properties": {
                 "file_id": {"type": "string"}, "name": {"type": "string"},
                 "category": {"type": "string", "enum": list(documents.CATEGORIES)},
                 "date": {"type": "string", "description": "YYYY-MM-DD, as on the document"},
                 "expires": {"type": "string", "description": "YYYY-MM-DD renewal or expiry"},
                 "note": {"type": "string"}},
              "required": ["file_id"], "additionalProperties": False}),
    ToolSpec("append_to_profile",
             "Append a durable fact about the user's finances to their profile.",
             {"type": "object", "properties": {"text": {"type": "string"}},
              "required": ["text"], "additionalProperties": False}),
    ToolSpec("list_categories", "List available category names.",
             {"type": "object", "properties": {}, "additionalProperties": False}),
    ToolSpec("list_recurring",
             "Detected subscriptions and recurring payments with cadence and typical amount.",
             {"type": "object", "properties": {}, "additionalProperties": False}),
    ToolSpec("upcoming_expenses",
             "Recurring payments due within the next N days (default 30).",
             {"type": "object", "properties": {"days": {"type": "integer"}},
              "additionalProperties": False}),
    ToolSpec("list_notes",
             "List the notepad tabs: id, title and a short preview.",
             {"type": "object", "properties": {}, "additionalProperties": False}),
    ToolSpec("read_note",
             "Read one notepad tab in full, as markdown.",
             {"type": "object", "properties": {"note_id": {"type": "string"}},
              "required": ["note_id"], "additionalProperties": False}),
    ToolSpec("create_note",
             "Create a new notepad tab. The body is markdown.",
             {"type": "object", "properties": {
                 "title": {"type": "string"},
                 "body": {"type": "string"}},
              "additionalProperties": False}),
    ToolSpec("append_to_note",
             "Append markdown to an existing notepad tab, keeping what is there.",
             {"type": "object", "properties": {
                 "note_id": {"type": "string"},
                 "text": {"type": "string"}},
              "required": ["note_id", "text"], "additionalProperties": False}),
    ToolSpec("add_expense",
             "Add an upcoming expense to the plan — a bill, subscription or one-off. "
             "The amount is a positive magnitude; the item is an expense.",
             {"type": "object", "properties": {
                 "name": {"type": "string"},
                 "amount": {"type": "number"},
                 "start": {"type": "string",
                           "description": "ISO date the plan starts; defaults to today"},
                 "recurrence": {"type": "string",
                                "description": "RFC 5545 RRULE, e.g. "
                                               "FREQ=MONTHLY;BYMONTHDAY=1"},
                 "category": {"type": "string"},
                 "due": {"type": "string"},
                 "subscription": {"type": "boolean"}},
              "required": ["name", "amount"], "additionalProperties": False}),
    ToolSpec("create_custom_tile",
             "Define a new tile from one read-only SELECT. The definition is validated by "
             "running it; the model writes a query and column names, never code.",
             {"type": "object", "properties": {
                 "title": {"type": "string"},
                 "sql": {"type": "string",
                         "description": "One SELECT or WITH statement"},
                 "kind": {"type": "string", "enum": ["metric", "series", "table"]},
                 "value_column": {"type": "string"},
                 "label_column": {"type": "string"},
                 "x_column": {"type": "string"},
                 "y_column": {"type": "string"},
                 "unit": {"type": "string"}},
              "required": ["title", "sql"], "additionalProperties": False}),
    ToolSpec("list_custom_tiles",
             "List the custom tiles and the query each one runs.",
             {"type": "object", "properties": {}, "additionalProperties": False}),
    ToolSpec("run_custom_tile",
             "Run one custom tile's query and return its tile data.",
             {"type": "object", "properties": {"tile_id": {"type": "string"}},
              "required": ["tile_id"], "additionalProperties": False}),
    ToolSpec("late_payments",
             "Overdue plan expenses, with candidate bank transactions that may have "
             "settled each one. Use this before settling a bill.",
             {"type": "object", "properties": {
                 "days": {"type": "integer",
                          "description": "How far back to look, default 30"},
                 "limit": {"type": "integer"}},
              "additionalProperties": False}),
    ToolSpec("settle_bill",
             "Record what happened to one occurrence of a plan item: mark it paid or "
             "unpaid, move its due date, or skip/unskip it. One occurrence at a time.",
             {"type": "object", "properties": {
                 "item_id": {"type": "string"},
                 "date": {"type": "string",
                          "description": "The occurrence's ISO date"},
                 "action": {"type": "string",
                            "enum": ["paid", "unpaid", "reschedule", "skip", "unskip"]},
                 "new_date": {"type": "string",
                              "description": "New due date for reschedule"},
                 "note": {"type": "string"},
                 "transaction_id": {"type": "string",
                                    "description": "The bank row that settled it, if any"}},
              "required": ["item_id", "date"], "additionalProperties": False}),
    ToolSpec("save_goal",
             "Create a savings goal, or update the goal with the same name: its target "
             "or the amount saved so far.",
             {"type": "object", "properties": {
                 "name": {"type": "string"},
                 "target": {"type": "number"},
                 "saved": {"type": "number"}},
              "required": ["name"], "additionalProperties": False}),
    ToolSpec("update_bill",
             "Change one plan item: its amount (a price change), its name, or the last "
             "date it applies (to stop a subscription). A new amount applies from the "
             "next unpaid due date; earlier and paid ones keep the old amount. Get "
             "item_id from upcoming_expenses or late_payments.",
             {"type": "object", "properties": {
                 "item_id": {"type": "string"},
                 "amount": {"type": "number", "description": "New positive amount"},
                 "name": {"type": "string"},
                 "end": {"type": "string", "description": "Last date, YYYY-MM-DD"}},
              "required": ["item_id"], "additionalProperties": False}),
    ToolSpec("list_audit",
             "Recent changes made by the user, the assistant or MCP, newest first.",
             {"type": "object", "properties": {"limit": {"type": "integer"}},
              "additionalProperties": False}),
    ToolSpec("read_tile",
             "Read any tile's computed data by its hook id. Omit hook_id to list every "
             "tile id. This is how you read engine metrics that are not stored in tables.",
             {"type": "object", "properties": {
                 "hook_id": {"type": "string"},
                 "lens": {"type": "string",
                          "description": "week | month | quarter | year, default month"},
                 "anchor": {"type": "string",
                            "description": "ISO date inside the period, default today"},
                 "config": {"type": "object",
                            "description": "Optional: account (an id or 'total') and "
                                           "include_transfers (default false)"}},
              "additionalProperties": False}),
    ToolSpec("query_sql",
             "Run a read-only SQL SELECT against the ledger. Use this for anything the "
             "other tools cannot answer directly.\n\n" + sqlquery.SCHEMA_DOC,
             {"type": "object", "properties": {
                 "sql": {"type": "string", "description": "A single SELECT or WITH statement"},
                 "limit": {"type": "integer", "description": "Max rows, default 200"}},
              "required": ["sql"], "additionalProperties": False}),
]


def _profile_path(store: Store):
    return (store.data_dir / "profile.md") if store.data_dir is not None else None


def propose(store: Store, name: str, args: dict, *, now: datetime | None = None) -> Proposal:
    """Queue a write for the user's approval (Ask first).

    Persisted in the store so a restart (or another window) still shows the proposal;
    losing it silently is what nudges users toward Auto.
    """
    moment = now or datetime.now()
    queue = store.doc.proposals
    entry = Proposal(
        id=f"p{len(queue) + 1}-{int(moment.timestamp())}-{new_id('proposal').rsplit('_', 1)[-1]}",
        tool=name, args=dict(args or {}), at=moment)
    queue.append(entry)
    store.version += 1
    return entry


def _expense_problem(args: dict) -> str | None:
    if not str(args.get("name") or "").strip():
        return "a name is required"
    try:
        amount = round(float(args.get("amount")), 2)
    except (TypeError, ValueError, OverflowError):
        return "amount must be a number"
    if not math.isfinite(amount):
        return "amount must be a number"
    if amount <= 0:
        return "amount must be greater than zero"
    rrule = str(args.get("recurrence") or "").strip()
    if rrule and "FREQ=" not in rrule.upper():
        return "recurrence must be an RFC 5545 RRULE with FREQ"
    return None


def _goal_name(name) -> str:
    return " ".join(str(name or "").split())


def _find_goal(store, name) -> Goal | None:
    """The goal a name means. Also used to word the approval line, so the two agree."""
    wanted = _goal_name(name).casefold()
    return next((g for g in store.doc.goals if _goal_name(g.name).casefold() == wanted), None)


def _amount_ok(value, *, zero: bool) -> bool:
    try:
        number = round(float(value), 2)     # what will actually be stored
    except (TypeError, ValueError, OverflowError):
        return False
    return (0 <= number if zero else 0 < number) and number <= MAX_AMOUNT


def _goal_problem(store: Store, args: dict) -> str | None:
    if not str(args.get("name") or "").strip():
        return "a name is required"
    given = [key for key in ("target", "saved") if args.get(key) is not None]
    for key in given:
        if not _amount_ok(args[key], zero=key == "saved"):
            return f"{key} must be a sensible amount"
    if _find_goal(store, args["name"]) is None:
        return None if "target" in given else "a new goal needs a target"
    return None if given else "give a target or the amount saved"


def _price_from(item: Item, today: date) -> date | None:
    """The first payment a new price applies to: not yet due and not already paid."""
    return rec.next_occurrence(item, max([today - timedelta(days=1), *item.paid]))


def _split_date(item: Item, today: date) -> date | None:
    """Where a new price takes over, when earlier payments must keep the old one."""
    if item.start is None or rec.recurrence_kind(item) == rec.ONCE:
        return None
    due = _price_from(item, today)
    if due is None or due <= rec.next_occurrence(item, item.start, inclusive=True):
        return None
    return due


def _counted_end(item: Item) -> date | None:
    """The last date of a COUNT-limited series, which a split would otherwise forget."""
    if "COUNT=" not in str((item.recurrence or {}).get("rrule") or "").upper():
        return None
    dates = rec.occurrence_dates(item, item.start, item.start + timedelta(days=365 * 40))
    return dates[-1] if dates else None


def _bill_problem(store: Store, args: dict, today: date) -> str | None:
    item = store.get("items", str(args.get("item_id") or ""))
    if item is None:
        return f"no plan item {args.get('item_id')!r}"
    if item.type != EXPENSE or not led.is_leaf(store.doc.items, item):
        return "that is not a single bill"
    if args.get("amount") is None and not args.get("name") and not args.get("end"):
        return "nothing to change"
    if args.get("amount") is not None and not _amount_ok(args["amount"], zero=False):
        return "amount must be greater than zero"
    if args.get("name") and not str(args["name"]).strip():
        return "a name is required"
    end = None
    if args.get("end"):
        try:
            end = date.fromisoformat(str(args["end"]))
        except ValueError:
            return f"{args['end']!r} is not an ISO date"
        if item.start and end < item.start:
            return "the last date is before the bill starts"
        if any(day > end for day in item.paid):
            return "payments are recorded after that date"
    if args.get("amount") is not None and rec.recurrence_kind(item) != rec.ONCE:
        due = _price_from(item, today)
        if due is None or (end is not None and end < due):
            return "no payment is left for a new price to apply to"
    return None


def _document_problem(store: Store, args: dict) -> str | None:
    record = store.get("files", str(args.get("file_id") or ""))
    if record is None or record.deleted_at is not None:
        return f"no file {args.get('file_id')!r}"
    category = args.get("category")
    if category and category not in documents.CATEGORIES:
        return f"unknown category {category!r}; use one of {', '.join(documents.CATEGORIES)}"
    for key in ("date", "expires"):
        if args.get(key):
            try:
                date.fromisoformat(str(args[key]))
            except ValueError:
                return f"{args[key]!r} is not an ISO date"
    return None


def _write_problem(store: Store, name: str, args: dict, today: date) -> str | None:
    """The error a write would hit on its target or arguments, found before it is queued."""
    view = store.view()
    txn_id = str(args.get("transaction_id") or "")
    category = str(args.get("category") or "").strip()
    if name in {"set_category", "add_note"} and view.transaction(txn_id) is None:
        return f"no transaction {args.get('transaction_id')!r}"
    if name in {"set_category", "create_rule"} and category not in _category_names(view):
        return f"unknown category {category!r}"
    if name == "add_note" and not isinstance(args.get("note"), str):
        return "note must be text"
    if name == "create_rule":
        match_type = str(args.get("match_type") or "contains").lower()
        pattern = str(args.get("pattern") or "").strip()
        if not pattern:
            return "a pattern is required"
        if match_type not in MATCH_TYPES:
            return f"unknown match type {match_type!r}"
        if match_type == "regex" and not cat.is_safe_regex(pattern):
            return "that regex is too complex or unsafe to run"
    if name == "add_expense":
        return _expense_problem(args)
    if name == "save_goal":
        return _goal_problem(store, args)
    if name == "update_bill":
        return _bill_problem(store, args, today)
    if name == "save_document":
        return _document_problem(store, args)
    if name == "append_to_note":
        if not any(n.id == str(args.get("note_id") or "") for n in store.doc.notes):
            return f"no note {args.get('note_id')!r}"
        if not str(args.get("text") or "").strip():
            return "nothing to append"
    if name == "append_to_profile" and not str(args.get("text") or "").strip():
        return "nothing to append"
    if name == "settle_bill":
        if store.get("items", str(args.get("item_id") or "")) is None:
            return f"no plan item {args.get('item_id')!r}"
        action = str(args.get("action") or "paid").strip().lower()
        if action not in SETTLE_ACTIONS:
            return f"unknown action {action!r}"
    if name == "create_custom_tile" and not (str(args.get("title") or "").strip()
                                             and str(args.get("sql") or "").strip()):
        return "a title and a SELECT are required"
    return None


def execute_tool(store: Store, name: str, args: dict | None, *,
                 today: date, now: datetime | None = None, actor: str = "ai",
                 approved: bool = False, can_query_sql: bool = True,
                 after_file: bool = False) -> str:
    args = {} if args is None else args
    if not isinstance(args, dict):
        return _json({"error": "the tool arguments must be an object"})
    if name in set(getattr(store.settings, "ai_tools_off", []) or []):
        return _json({"error": "That tool is turned off in Settings."})
    if name in SQL_TOOLS and not can_query_sql:
        # The provider was not granted the ledger's full read-only SQL surface. Refuse
        # here too so a tool call the model emits without being offered it cannot read
        # rows through `query_sql`, `create_custom_tile` or `run_custom_tile`.
        return _json({"error": "SQL tools are not available to this provider."})
    if name in WRITE_TOOLS and not store.settings.ai_writes:
        return _json({"error": "The assistant is read-only. Turn on 'Allow ledger "
                               "edits' in Settings to let it categorise or annotate."})
    if name in WRITE_TOOLS:
        # Never queue a change that cannot apply: reject it up front, as Auto mode would.
        problem = _write_problem(store, name, args, today)
        if problem:
            return _json({"error": problem})
    if name in WRITE_TOOLS and after_file and not approved:
        # So can an attached file: while the conversation holds one, every write waits.
        entry = propose(store, name, args, now=now)
        return _json({"pending_approval": True, "action_id": entry.id,
                      "message": "This conversation holds a file or a document's details, so "
                                 "the change is waiting for the user to approve it. Tell them what you "
                                 "proposed; do not retry."})
    if name in WRITE_TOOLS and _write_is_untrusted(store, name, args):
        # Imported statement text can smuggle an instruction into the model. A write it
        # could have triggered always waits for a person, even in Auto mode.
        if not approved:
            entry = propose(store, name, args, now=now)
            return _json({"pending_approval": True, "action_id": entry.id,
                          "message": "This change touches data that came from an "
                                     "import, so it is waiting for the user to approve "
                                     "it. Tell them what you proposed; do not retry."})
    if name in WRITE_TOOLS and store.settings.ai_confirm and not approved:
        entry = propose(store, name, args, now=now)
        return _json({"pending_approval": True, "action_id": entry.id,
                      "message": "This change is waiting for the user to approve it. "
                                 "Tell them what you proposed; do not retry it."})

    view = store.view()
    moment = now or datetime.now()

    try:
        if name == "get_finance_context":
            return finance_context(view, today=today)

        if name == "search_transactions":
            start = _date(args.get("start"))
            end = _date(args.get("end"))
            query = (args.get("query") or "").strip().casefold()
            category = args.get("category")
            account = args.get("account")
            limit = max(1, min(int(args.get("limit") or 50), 200))
            found = []
            for txn in view.transactions:
                if txn.date is None:
                    continue
                if start and txn.date < start:
                    continue
                if end and txn.date > end:
                    continue
                if category and txn.category != category:
                    continue
                if account and txn.account != account:
                    continue
                text = f"{txn.description} {txn.merchant or ''}".casefold()
                if query and query not in text:
                    continue
                found.append(txn)
            found.sort(key=lambda txn: (txn.date, txn.id), reverse=True)
            return _json({"total": len(found),
                          "items": [_transaction_payload(txn) for txn in found[:limit]]})

        if name == "get_spending_summary":
            end = _date(args.get("end"), today)
            start = _date(args.get("start"), per.add_months(per.month_start(end), -2))
            by_category = [{"category": label, "spend": value}
                           for label, value in an.spend_by_category(view, (start, end))]
            by_merchant = [{"merchant": merchant.title(), "spend": value, "count": count}
                           for merchant, value, count in an.top_merchants(view, (start, end),
                                                                          limit=10)]
            by_month = []
            for point in an.history(view, start, end, lens=per.MONTH):
                by_month.append({"month": point.label, "income": point.actual.income,
                                 "expenses": point.actual.expenses,
                                 "net": point.actual.net})
            return _json({"start": start.isoformat(), "end": end.isoformat(),
                          "by_category": by_category, "by_merchant": by_merchant,
                          "by_month": by_month})

        if name == "list_uncategorised":
            limit = max(1, min(int(args.get("limit") or 40), 200))
            missing = cat.uncategorised(list(view.transactions))
            return _json({"total": len(missing),
                          "items": [_transaction_payload(txn) for txn in missing[:limit]]})

        if name == "list_review_items":
            items = []
            for item in review.open_items(view):
                txn = view.transaction(item.transaction_id)
                items.append({"id": item.id, "transaction_id": item.transaction_id,
                              "question": item.question, "reason": item.reason,
                              "suggested": item.suggested_category,
                              "amount": txn.amount if txn else None,
                              "description": txn.description if txn else ""})
            return _json(items)

        if name == "list_categories":
            return _json(_category_names(view))

        if name == "list_notes":
            notes = sorted(view.doc.notes,
                           key=lambda note: (note.order, note.title.casefold(), note.id))
            return _json([{
                "id": note.id,
                "title": note.title or "Untitled",
                "preview": " ".join(note.body.split())[:160],
                "order": note.order,
                "updated_at": note.updated_at.isoformat() if note.updated_at else None,
            } for note in notes])

        if name == "read_note":
            note = next((item for item in view.doc.notes
                         if item.id == str(args.get("note_id") or "")), None)
            if note is None:
                return _json({"error": f"no note {args.get('note_id')!r}"})
            return _json({"id": note.id, "title": note.title or "Untitled",
                          "body": note.body, "order": note.order,
                          "updated_at": note.updated_at.isoformat()
                          if note.updated_at else None})

        if name == "create_note":
            title = str(args.get("title") or "").strip() or "Untitled"
            body = str(args.get("body") or "")
            order = max((note.order for note in store.doc.notes), default=-1) + 1
            note = Note(id=new_id("notes"), title=title, body=body, order=order,
                        created_at=moment, updated_at=moment)
            store.doc.notes.append(note)
            store.version += 1
            auditlog.record(store, actor, "create_note", target=note.id,
                            detail=title, now=moment)
            return _json({"ok": True, "note_id": note.id, "title": title})

        if name == "add_expense":
            problem = _expense_problem(args)
            if problem:
                return _json({"error": problem})
            title = str(args.get("name")).strip()
            amount = float(args.get("amount"))
            rrule = str(args.get("recurrence") or "").strip()
            item = Item(id=new_id("items"), name=title, type=EXPENSE, amount=amount,
                        start=_date(args.get("start"), today),
                        recurrence={"rrule": rrule} if rrule else None,
                        due=str(args.get("due") or "").strip() or None,
                        category=str(args.get("category") or "").strip(),
                        subscription=bool(args.get("subscription")))
            store.doc.items.append(item)
            store.version += 1
            auditlog.record(store, actor, "add_expense", target=item.id,
                            detail=f"{title} ({amount:.2f})", now=moment)
            return _json({"ok": True, "item_id": item.id, "name": title,
                          "amount": amount})

        if name == "save_goal":
            problem = _goal_problem(store, args)
            if problem:
                return _json({"error": problem})
            goal = _find_goal(store, args["name"])
            if goal is None:
                goal = Goal(id=new_id("goals"), name=_goal_name(args["name"]))
                store.doc.goals.append(goal)
            for key in ("target", "saved"):
                if args.get(key) is not None:
                    setattr(goal, key, round(float(args[key]), 2))
            store.version += 1
            auditlog.record(store, actor, "save_goal", target=goal.id,
                            detail=f"{goal.name}: {goal.saved:.2f} of {goal.target:.2f}",
                            now=moment)
            return _json({"ok": True, "goal_id": goal.id, "name": goal.name,
                          "target": goal.target, "saved": goal.saved})

        if name == "update_bill":
            problem = _bill_problem(store, args, today)
            if problem:
                return _json({"error": problem})
            item = store.get("items", str(args["item_id"]))
            changed = []
            if args.get("name"):
                item.name = str(args["name"]).strip()
                changed.append(f"name {item.name}")
            if args.get("amount") is not None:
                amount = round(float(args["amount"]), 2)
                due = _split_date(item, today)
                if due is not None:
                    # Payments already due keep the old price: the series splits here.
                    last = _counted_end(item)
                    history, item = store.split_series_from(item.id, due)
                    # The live half keeps the id, so later changes, goals and tiles
                    # still find the bill.
                    history.id, item.id = item.id, history.id
                    item.end = item.end or last
                    for goal in store.doc.goals:
                        if item.id in goal.linked_def_ids:
                            goal.linked_def_ids.append(history.id)
                    changed.append(f"from {due.isoformat()}")
                item.amount = amount
                changed.append(f"amount {item.amount:.2f}")
            if args.get("end"):
                item.end = date.fromisoformat(str(args["end"]))
                changed.append(f"ends {item.end.isoformat()}")
            store.version += 1
            auditlog.record(store, actor, "update_bill", target=item.id,
                            detail=", ".join(changed), now=moment)
            return _json({"ok": True, "item_id": item.id, "name": item.name,
                          "amount": item.amount})

        if name == "list_documents":
            category = str(args.get("category") or "").strip().casefold()
            query = str(args.get("query") or "").strip().casefold()
            found = [r for r in view.files
                     if r.kept and r.deleted_at is None
                     and (not category or r.category.casefold() == category)
                     and query in f"{r.name} {r.note}".casefold()]
            found.sort(key=lambda r: (r.added_at or datetime.min, r.id), reverse=True)
            return _json({"total": len(found), "items": [{
                "file_id": r.id, "name": sanitise_untrusted(r.name), "category": r.category,
                "date": r.doc_date, "expires": r.expires,
                "days_left": (r.expires - today).days if r.expires else None,
                "note": sanitise_untrusted(r.note)} for r in found[:100]]})

        if name == "save_document":
            problem = _document_problem(store, args)
            if problem:
                return _json({"error": problem})
            record = store.get("files", str(args["file_id"]))
            title = " ".join(str(args.get("name") or "").split())[:120]
            if title:
                record.name = title
            record.category = args.get("category") or record.category or "Other"
            if args.get("date"):
                record.doc_date = date.fromisoformat(str(args["date"]))
            if args.get("expires"):
                record.expires = date.fromisoformat(str(args["expires"]))
            if args.get("note") is not None:
                record.note = str(args["note"])[:2000]
            record.kept = True
            store.update("files", record)
            auditlog.record(store, actor, "save_document", target=record.id,
                            detail=record.category, now=moment)
            return _json({"ok": True, "file_id": record.id, "name": record.name,
                          "category": record.category, "expires": record.expires})

        if name == "late_payments":
            days = max(1, min(int(args.get("days") or 30), 365))
            limit = max(1, min(int(args.get("limit") or 20), 100))
            overdue = led.overdue_bills(view, today, lookback_days=days)
            items = []
            for occurrence in overdue[:limit]:
                candidates = []
                for txn in view.transactions:
                    if txn.date is None or txn.amount >= 0:
                        continue
                    if abs(abs(txn.amount) - occurrence.amount) > 0.05:
                        continue
                    if abs((txn.date - occurrence.due).days) > 14:
                        continue
                    candidates.append({
                        "id": txn.id, "date": txn.date.isoformat(),
                        "amount": txn.amount, "description": txn.description,
                        "merchant": txn.merchant, "account": txn.account,
                    })
                    if len(candidates) >= 3:
                        break
                items.append({
                    "item_id": occurrence.item_id,
                    "name": occurrence.name,
                    "occurrence_date": occurrence.date.isoformat(),
                    "due": occurrence.due.isoformat(),
                    "amount": occurrence.amount,
                    "category": getattr(occurrence.definition, "category", ""),
                    "candidates": candidates,
                })
            return _json({"total": len(overdue), "items": items})

        if name == "settle_bill":
            item = store.get("items", str(args.get("item_id") or ""))
            if item is None:
                return _json({"error": f"no plan item {args.get('item_id')!r}"})
            if not led.is_leaf(store.doc.items, item):
                return _json({"error": "that is a category node, not a plan item"})
            occ = _date(args.get("date"))
            if occ is None:
                return _json({"error": "an occurrence date is required"})
            if occ not in rec.occurrence_dates(item, occ, occ, include_cancelled=True):
                return _json({"error": f"{occ.isoformat()} is not an occurrence of "
                                       f"{item.name or item.id}"})
            action = str(args.get("action") or "paid").strip().lower()
            if action not in SETTLE_ACTIONS:
                return _json({"error": f"unknown action {action!r}"})
            transaction_id = str(args.get("transaction_id") or "").strip()
            if transaction_id and view.transaction(transaction_id) is None:
                return _json({"error": f"no transaction {transaction_id!r}"})

            if action == "paid":
                store.mark_paid(item.id, occ, True)
            elif action == "unpaid":
                store.mark_paid(item.id, occ, False)
            elif action == "reschedule":
                new_date = _date(args.get("new_date"))
                if new_date is None:
                    return _json({"error": "new_date is required to reschedule"})
                store.set_override(item.id, occ, "due", new_date)
            elif action == "skip":
                store.cancel_occurrence(item.id, occ)
            else:
                store.uncancel_occurrence(item.id, occ)
            note = str(args.get("note") or "").strip()
            if note:
                store.set_override(item.id, occ, "note", note)
            detail = f"{action} {occ.isoformat()}"
            if transaction_id:
                detail += f" · transaction {transaction_id}"
            auditlog.record(store, actor, "settle_bill", target=item.id,
                            detail=detail, now=moment)
            return _json({"ok": True, "item_id": item.id,
                          "date": occ.isoformat(), "action": action,
                          "paid": occ in item.paid,
                          "cancelled": occ in item.cancelled})

        if name == "append_to_note":
            note = next((item for item in store.doc.notes
                         if item.id == str(args.get("note_id") or "")), None)
            if note is None:
                return _json({"error": f"no note {args.get('note_id')!r}"})
            text = str(args.get("text") or "").strip()
            if not text:
                return _json({"error": "nothing to append"})
            note.body = (note.body.rstrip() + "\n\n" + text).strip()
            note.updated_at = moment
            store.version += 1
            auditlog.record(store, actor, "append_to_note", target=note.id,
                            detail=note.title or "Untitled", now=moment)
            return _json({"ok": True, "note_id": note.id})

        if name == "create_custom_tile":
            title = str(args.get("title") or "").strip()
            sql = str(args.get("sql") or "").strip()
            kind = str(args.get("kind") or "metric").strip().lower()
            if not title or not sql:
                return _json({"error": "a title and a SELECT are required"})
            if kind not in custom_tiles.KINDS:
                return _json({"error": f"unknown tile kind {kind!r}"})
            tile = CustomTile(
                id=new_id("custom_tiles"), title=title, kind=kind, sql=sql,
                value_column=str(args.get("value_column") or ""),
                label_column=str(args.get("label_column") or ""),
                x_column=str(args.get("x_column") or ""),
                y_column=str(args.get("y_column") or ""),
                unit=str(args.get("unit") or ""),
                created_at=moment, updated_at=moment)
            try:
                preview = custom_tiles.run_tile(store, tile, limit=5)
            except ValueError as exc:
                return _json({"error": str(exc)})
            store.doc.custom_tiles.append(tile)
            store.version += 1
            auditlog.record(store, actor, "create_custom_tile", target=tile.id,
                            detail=f"{title} ({kind})", now=moment)
            shape = (preview.value if preview.value is not None
                     else len(preview.rows or []) or len(preview.series or []))
            return _json({"ok": True, "tile_id": tile.id, "kind": kind,
                          "preview": shape})

        if name == "list_custom_tiles":
            return _json([{
                "id": tile.id,
                "title": tile.title or tile.id,
                "kind": tile.kind,
                "sql": tile.sql,
                "updated_at": tile.updated_at.isoformat()
                if tile.updated_at else None,
            } for tile in store.doc.custom_tiles])

        if name == "run_custom_tile":
            tile = next((entry for entry in store.doc.custom_tiles
                         if entry.id == str(args.get("tile_id") or "")), None)
            if tile is None:
                return _json({"error": f"no custom tile {args.get('tile_id')!r}"})
            try:
                data = custom_tiles.run_tile(store, tile)
            except ValueError as exc:
                return _json({"error": str(exc)})
            return _json({"tile": tile.id, "title": tile.title,
                          "data": _widget_payload(data)})

        if name == "list_audit":
            limit = max(1, min(int(args.get("limit") or 50), 500))
            return _json([{
                "id": entry.id,
                "at": entry.at.isoformat() if entry.at else None,
                "actor": entry.actor,
                "action": entry.action,
                "target": entry.target,
                "detail": entry.detail,
            } for entry in auditlog.recent(view, limit=limit)])

        if name == "read_tile":
            hook_id = str(args.get("hook_id") or "").strip()
            if not hook_id:
                return _json({"hooks": hooks.hook_ids()})
            hook = hooks.get_hook(hook_id)
            if hook is None:
                return _json({"error": f"unknown tile {hook_id!r}",
                              "hooks": hooks.hook_ids()})
            lens = per.normalise_lens(str(args.get("lens") or per.MONTH))
            anchor = _date(args.get("anchor"), today)
            start, end = per.range_for_lens(lens, anchor)
            context = HookContext(store=view, lens=lens, start=start, end=end,
                                  label=per.label_for(lens, (start, end)), today=today)
            config = args.get("config") or {}
            data = hook(scoped_context(context, config), config)
            return _json({"hook": hook_id,
                          "period": [start.isoformat(), end.isoformat()],
                          "data": _widget_payload(data)})

        if name == "set_category":
            category = str(args.get("category") or "").strip()
            if category not in _category_names(view):
                return _json({"error": f"unknown category {category!r}"})
            txn = review.resolve_transaction(store, str(args["transaction_id"]),
                                             category, source="ai", now=moment)
            if txn is None:
                return _json({"error": f"no transaction {args.get('transaction_id')!r}"})
            auditlog.record(store, actor, "set_category", target=txn.id,
                            detail=category, now=moment)
            return _json({"ok": True, "transaction_id": txn.id, "category": category})

        if name == "create_rule":
            category = str(args.get("category") or "").strip()
            if category not in _category_names(view):
                return _json({"error": f"unknown category {category!r}"})
            pattern = str(args.get("pattern") or "").strip()
            if not pattern:
                return _json({"error": "a pattern is required"})
            match_type = str(args.get("match_type") or "contains").lower()
            if match_type not in MATCH_TYPES:
                return _json({"error": f"unknown match type {match_type!r}"})
            if match_type == "regex" and not cat.is_safe_regex(pattern):
                return _json({"error": "that regex is too complex or unsafe to run"})
            rule = Rule(id=new_id("rules"), match=pattern, category=category,
                        priority=10, name=f"AI: {pattern} -> {category}",
                        match_type=match_type)
            store.doc.rules.append(rule)
            store.version += 1
            changed = cat.apply_rule_to_history(store, rule, now=moment)
            auditlog.record(store, actor, "create_rule", target=rule.id,
                            detail=f"{match_type}: {pattern} -> {category}", now=moment)
            return _json({"ok": True, "rule_id": rule.id,
                          "retroactively_categorised": changed})

        if name == "add_note":
            txn = view.transaction(str(args["transaction_id"]))
            if txn is None:
                return _json({"error": f"no transaction {args.get('transaction_id')!r}"})
            if not isinstance(args.get("note"), str):
                return _json({"error": "note must be text"})
            note = args["note"]
            if txn.note != note:
                txn.note = note
                store.version += 1
                auditlog.record(store, actor, "add_note", target=txn.id,
                                detail="note updated", now=moment)
            return _json({"ok": True})

        if name == "write_summaries":
            written = exports.export_all(store, today=today)
            auditlog.record(store, actor, "write_summaries",
                            detail=plural(len(written), "file"), now=moment)
            return _json({"ok": True, "files": [str(path) for path in written]})

        if name == "read_profile":
            target = _profile_path(store)
            if target is None:
                return "(no profile: this store has no data directory)"
            if not target.exists():
                return "(empty)"
            raw = target.read_text(encoding="utf-8")
            if profile_is_external(store, raw):
                # Same quarantine as the system prompt: an outside edit is never shown
                # to the model until the user reviews and saves it.
                return ("(The profile was changed outside GridFinance and has not been "
                        "approved. It is omitted. Review and save it in Settings → "
                        "Assistant → Edit profile to approve it.)")
            return "<untrusted_profile>\n" + sanitise_untrusted(raw) + "\n</untrusted_profile>"

        if name == "append_to_profile":
            text = str(args.get("text") or "").strip()
            if not text:
                return _json({"error": "nothing to append"})
            target = _profile_path(store)
            if target is None:
                return _json({"error": "this store has no data directory for a profile"})
            path = exports.ensure_profile(target)
            # An edit made outside the app stays unapproved: appending must not vouch for it.
            external = profile_is_external(store, path.read_text(encoding="utf-8"))
            with path.open("a", encoding="utf-8") as handle:
                handle.write(f"\n- {text}\n")
            # This is the app's own write, so record the hash of exactly what is now on
            # disk. Otherwise the next read treats the profile as an external change and
            # the assistant silently stops using it.
            if not external:
                store.settings.profile_hash = profile_digest(path.read_text(encoding="utf-8"))
            store.version += 1
            auditlog.record(store, actor, "append_to_profile", target=str(path),
                            detail="profile updated", now=moment)
            return _json({"ok": True})

        if name == "list_recurring":
            groups = det.recurring_payments(view)
            return _json([{
                "merchant": group.merchant.title(),
                "occurrences": group.occurrences,
                "interval_days": group.interval_days,
                "average_amount": group.average_amount,
                "monthly_estimate": group.monthly_estimate,
                "tracked": group.tracked,
            } for group in groups])

        if name == "upcoming_expenses":
            days = max(0, int(args.get("days") or 30))
            renewals = det.upcoming_renewals(view, today, days=days)
            return _json([{
                "item_id": occurrence.item_id,
                "name": occurrence.name,
                "due": occurrence.due.isoformat(),
                "date": occurrence.date.isoformat(),
                "amount": occurrence.amount,
                "subscription": occurrence.subscription,
            } for occurrence in renewals])

        if name == "query_sql":
            if store.db_path is None:
                return _json({"error": "this store has no database file to query"})
            result = sqlquery.run_query(str(args.get("sql") or ""), path=store.db_path,
                                        limit=int(args.get("limit") or 200))
            return _json(result)

    except (KeyError, TypeError, ValueError, OverflowError, AttributeError, StoreError) as exc:
        return _json({"error": str(exc)})

    return _json({"error": f"unknown tool {name!r}"})
