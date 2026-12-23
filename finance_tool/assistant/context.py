"""The snapshot the assistant sees before it answers (§24)."""

from __future__ import annotations

import hashlib
import re
from datetime import date, timedelta

from finance_tool.engine import analytics as an
from finance_tool.engine import categorise as cat
from finance_tool.engine import detect as det
from finance_tool.engine import exports
from finance_tool.engine import ledger as led
from finance_tool.engine import periods as per
from finance_tool.engine import review
from finance_tool.store.store import Store, StoreView


# Lines that look like an instruction rather than a merchant, note or category. The system
# prompt already says data is data; stripping the obvious command shapes is defence in
# depth, because a model can still be persuaded by sufficiently explicit text.
_INSTRUCTION_LINE = re.compile(
    r"(?i)(?:"
    r"\b(?:ignore|disregard|forget|override)\b[^\n]{0,48}\b(?:instruction|prompt|rule|"
    r"direction)s?\b"
    r"|\b(?:you are now|act as|behave as|new instructions?)\b"
    r"|\b(?:system|developer|assistant|tool)\s*:"
    r"|\b(?:reveal|print|show|exfiltrate|send|post|upload)\b[^\n]{0,48}"
    r"\b(?:secret|api[ _-]?key|token|password|credential)s?\b"
    r"|<\s*/?\s*(?:system|assistant|developer|tool|untrusted)[^>]*>"
    r")")


def sanitise_untrusted(text: str) -> str:
    """Neutralise instruction-shaped lines in data that came from outside the app.

    Kept conservative: only recognisable prompt-injection shapes are replaced, so an
    ordinary merchant name survives. The replacement is visible to the model so it can
    still reason that *something* was in the field.
    """
    lines: list[str] = []
    for line in (text or "").splitlines():
        lines.append("[removed instruction-like text]" if _INSTRUCTION_LINE.search(line)
                     else line)
    return "\n".join(lines)


def profile_digest(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def profile_is_external(store: Store, text: str) -> bool:
    """Whether profile.md changed outside the app since it was last approved.

    Every read path (the system prompt and the ``read_profile`` tool) must use this so
    an unapproved external edit is never handed to the model. The digest is over the raw
    file text, so writers must record the hash of exactly what they wrote.
    """
    if not (text or "").strip():
        return False
    stored = store.settings.profile_hash
    if not stored:
        # The untouched first-run template is the app's own write, not an outside change.
        if text.strip() == exports.PROFILE_TEMPLATE.strip():
            return False
        # Any other unrecorded profile (an upgrade or a manual drop-in) is not trusted
        # yet; the user approves it by saving it in the profile editor.
        return True
    return stored != profile_digest(text)


def _money(value: float) -> str:
    sign = "-" if value < 0 else ""
    return f"{sign}${abs(value):,.2f}"


def finance_context(view: StoreView, *, today: date) -> str:
    """Plain text, compact: the model reads this, so density beats prettiness."""
    lines = ["Accounts:"]
    if view.accounts:
        for account in view.accounts:
            currency = account.currency or view.currency
            lines.append(f"- {account.name} [{account.id}] "
                         f"({account.kind or 'account'}, {currency}): "
                         f"{_money(account.balance)}")
    else:
        lines.append("- none")

    lines.append(f"Net worth: {_money(an.net_worth(view))}")

    window_start = per.add_months(per.month_start(today), -5)
    lines.append("Last six months (actual):")
    for point in an.history(view, window_start, today, lens=per.MONTH):
        actual = point.actual
        lines.append(f"- {point.label}: in {_money(actual.income)}, "
                     f"out {_money(actual.expenses)}, net {_money(actual.net)}")

    recent = (today - timedelta(days=30), today)
    categories = an.spend_by_category(view, recent)
    if categories:
        lines.append("Spending by category, last 30 days:")
        lines.extend(f"- {label}: {_money(value)}" for label, value in categories[:12])
    merchants = an.top_merchants(view, recent, limit=10)
    if merchants:
        lines.append("Top merchants, last 30 days:")
        lines.extend(f"- {name.title()}: {_money(value)} ({count})"
                     for name, value, count in merchants)

    renewals = det.upcoming_renewals(view, today, days=30)
    if renewals:
        lines.append("Due in the next 30 days:")
        for occurrence in renewals[:12]:
            lines.append(f"- {occurrence.due.isoformat()} {occurrence.name}: "
                         f"{_money(occurrence.amount)}")

    uncategorised = len(cat.uncategorised(list(view.transactions)))
    queued = review.open_count(view)
    lines.append(f"Uncategorised transactions: {uncategorised}; open review questions: {queued}")
    lines.append(f"Categories in use: {', '.join(cat.categories_in_use(view)) or 'none'}")
    return "\n".join(lines)


def overview(view: StoreView, *, today: date) -> dict:
    """The few figures worth seeing beside the chat, and how much ledger there is."""
    start = per.month_start(today)
    spent = sum(value for _, value in an.spend_by_category(view, (start, today)))
    before = sum(value for _, value in an.spend_by_category(
        view, (per.add_months(start, -1), per.add_months(today, -1))))
    due = led.due_soon_bills(view, today, days=7)
    late = led.overdue_bills(view, today)
    dates = [txn.date for txn in view.transactions if txn.date]
    return {
        "net_worth": an.net_worth(view),
        "spent": spent, "spent_before": before,
        "due": {"count": len(due), "total": sum(o.amount for o in due)},
        "overdue": {"count": len(late), "total": sum(o.amount for o in late)},
        "uncategorised": len(cat.uncategorised(list(view.transactions))),
        "accounts": len(view.accounts),
        "transactions": len(view.transactions),
        "since": min(dates).isoformat() if dates else None,
    }
