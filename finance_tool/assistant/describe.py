"""Plain words for a tool call: the chat's activity list, approval cards and undo list."""

from __future__ import annotations

from datetime import date

from finance_tool.assistant.tools import _find_goal
from finance_tool.engine import recurrence as rec

_SYMBOLS = {"GBP": "£", "EUR": "€", "JPY": "¥"}
_EVERY = {"DAILY": "day", "WEEKLY": "week", "MONTHLY": "month", "YEARLY": "year"}


def _repeat(rrule) -> str:
    if not rrule:
        return ""
    parts = dict(part.split("=", 1) for part in str(rrule).upper().split(";") if "=" in part)
    if "," in parts.get("BYDAY", "") + parts.get("BYMONTHDAY", ""):
        return f", repeating ({_text(rrule, 80)})"    # several days: "every week" would lie
    unit = _EVERY.get(parts.get("FREQ", "").strip())
    if unit is None:
        return ", repeating"
    every = parts.get("INTERVAL", "1").strip()
    times = f", {parts['COUNT'].strip()} times" if parts.get("COUNT") else ""
    return (f", every {unit}" if every == "1" else f", every {every} {unit}s") + times


def _text(value, limit: int = 60) -> str:
    out = " ".join(str(value or "").split())
    return out if len(out) <= limit else out[: limit - 1] + "…"


def _day(value) -> str:
    try:
        day = value if isinstance(value, date) else date.fromisoformat(str(value))
    except ValueError:
        return _text(value, 20)
    return f"{day.day} {day:%b %Y}"


def _money(view, value) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return _text(value, 20)
    sign = "−" if number < 0 else ""
    return f"{sign}{_SYMBOLS.get(view.currency, '$')}{abs(number):,.2f}"


def _find(rows, key):
    return next((row for row in rows if row.id == str(key or "")), None)


def _txn(view, key) -> str:
    txn = view.transaction(str(key or ""))
    if txn is None:
        return "a transaction"
    when = f", {_day(txn.date)}" if txn.date else ""
    return f"“{_text(txn.merchant or txn.description, 40)}” ({_money(view, txn.amount)}{when})"


def _named(rows, key, fallback: str) -> str:
    row = _find(rows, key)
    name = getattr(row, "name", "") or getattr(row, "title", "") if row else ""
    return f"“{_text(name, 40)}”" if name else fallback


def _span(args) -> str:
    start, end = args.get("start"), args.get("end")
    if start and end:
        return f", {_day(start)} to {_day(end)}"
    if start:
        return f" since {_day(start)}"
    if end:
        return f" up to {_day(end)}"
    return ""


def _document(view, args) -> str:
    record = view.file(str(args.get("file_id") or ""))
    name = f"“{_text(record.name, 40)}”" if record else "a file"
    # The same words before and after: a step in the history must not turn into an "update".
    parts = [f"File {name} in Documents"]
    if args.get("name"):
        parts.append(f"name it “{_text(args['name'], 40)}”")
    if args.get("category"):
        parts.append(_text(args["category"], 20))
    if args.get("date"):
        parts.append(f"dated {_day(args['date'])}")
    if args.get("expires"):
        parts.append(f"expires {_day(args['expires'])}")
    if args.get("note") is not None:
        note = " ".join(str(args["note"]).split())
        # Whoever approves this must know there is more than the line shows.
        more = f" (and {len(note) - 200} more characters)" if len(note) > 200 else ""
        parts.append(f"note “{_text(note, 200)}”{more}")
    return " · ".join(parts)


def _goal(view, args, old_word: str) -> str:
    name = _text(args.get("name"), 40)
    found = _find_goal(view, args.get("name"))
    parts = []
    for key, label in (("target", "target"), ("saved", "saved so far")):
        if args.get(key) is None:
            continue
        before = f"{_money(view, getattr(found, key))} → " if found and old_word else ""
        parts.append(f"{label} {before}{_money(view, args[key])}")
    verb = "Goal" if not old_word else "Update goal" if found else "New goal"
    return f"{verb} “{name}”: {', '.join(parts)}" if parts else f"{verb} “{name}”"


def _bill(view, args, old_word: str) -> str:
    item = _find(view.items, args.get("item_id"))
    parts = []
    if args.get("amount") is not None:
        before = f"{_money(view, item.amount)} → " if item and old_word else ""
        later = item and rec.recurrence_kind(item) != rec.ONCE
        parts.append(f"amount {before}{_money(view, args['amount'])}"
                     + (" from the next due date" if later else ""))
    if args.get("name"):
        parts.append(f"rename to “{_text(args['name'], 40)}”")
    if args.get("end"):
        parts.append(f"last date {_day(args['end'])}")
    return f"Change {_named(view.items, args.get('item_id'), 'a bill')}: {', '.join(parts)}"


def _describe(view, name: str, args: dict, old_word: str) -> str:
    if name == "set_category":
        txn = view.transaction(str(args.get("transaction_id") or ""))
        was = f" ({old_word} {txn.category or 'uncategorised'})" if txn and old_word else ""
        return f"Categorise {_txn(view, args.get('transaction_id'))} as {_text(args.get('category'))}{was}"
    if name == "create_rule":
        how = {"equals": "matching exactly", "regex": "matching the pattern",
               "merchant": "from merchant"}.get(
                   str(args.get("match_type") or "").strip().lower(), "containing")
        return (f"Rule: put payments {how} “{_text(args.get('pattern'), 40)}” "
                f"under {_text(args.get('category'))}, past ones too")
    if name == "add_note":
        return f"Note on {_txn(view, args.get('transaction_id'))}: “{_text(args.get('note'))}”"
    if name == "add_expense":
        repeat = _repeat(args.get("recurrence"))
        start = f", from {_day(args['start'])}" if args.get("start") else ""
        return (f"Add bill “{_text(args.get('name'), 40)}” "
                f"{_money(view, args.get('amount'))}{repeat}{start}")
    if name == "settle_bill":
        action = str(args.get("action") or "paid").strip().lower()
        verb = {"paid": "Mark paid", "unpaid": "Mark unpaid", "reschedule": "Move",
                "skip": "Skip", "unskip": "Restore"}.get(action, f"“{_text(action, 20)}” on")
        moved = f" to {_day(args['new_date'])}" if args.get("new_date") else ""
        return (f"{verb} {_named(view.items, args.get('item_id'), 'a bill')} "
                f"({_day(args.get('date'))}){moved}")
    if name == "save_goal":
        return _goal(view, args, old_word)
    if name == "update_bill":
        return _bill(view, args, old_word)
    if name == "save_document":
        return _document(view, args)
    if name == "create_note":
        return f"New note “{_text(args.get('title') or 'Untitled', 40)}”"
    if name == "append_to_note":
        return (f"Add to note {_named(view.doc.notes, args.get('note_id'), '')}: "
                f"“{_text(args.get('text'))}”")
    if name == "append_to_profile":
        return f"Add to your profile: “{_text(args.get('text'))}”"
    if name == "create_custom_tile":
        return f"Create tile “{_text(args.get('title'), 40)}”"
    if name == "search_transactions":
        query = f" for “{_text(args.get('query'), 30)}”" if args.get("query") else ""
        category = f" in {_text(args.get('category'), 30)}" if args.get("category") else ""
        return f"Searched transactions{query}{category}{_span(args)}"
    if name == "get_spending_summary":
        return f"Added up spending{_span(args)}"
    if name == "upcoming_expenses":
        return f"Checked bills due in the next {int(args.get('days') or 30)} days"
    if name == "read_tile":
        hook = str(args.get("hook_id") or "").replace("_", " ")
        return f"Read the {hook} figures" if hook else "Listed the available figures"
    return {
        "get_finance_context": "Read your account snapshot",
        "list_uncategorised": "Listed uncategorised transactions",
        "list_review_items": "Checked the review questions",
        "list_categories": "Listed your categories",
        "list_recurring": "Looked for recurring payments",
        "late_payments": "Checked overdue bills",
        "list_notes": "Listed your notes",
        "list_documents": "Checked your documents",
        "read_note": "Read a note",
        "read_profile": "Read your profile",
        "write_summaries": "Write the yearly summary files",
        "list_custom_tiles": "Listed custom tiles",
        "run_custom_tile": "Ran a custom tile",
        "list_audit": "Read the change history",
        "query_sql": "Queried the ledger",
    }.get(name) or name.replace("_", " ").capitalize()


def describe(view, name: str, args: dict | None, *, old_word: str = "") -> str:
    """One line for ``name(args)``.

    ``old_word`` adds what the change replaces, read from ``view`` before it is applied:
    "now" for a change still waiting, "was" for one in the undo list.
    """
    try:
        return _describe(view, name, args or {}, old_word)
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        # The arguments come from a model; a label is never worth failing a request.
        return str(name).replace("_", " ").capitalize()
