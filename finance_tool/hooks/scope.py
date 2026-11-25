"""Tile-level scope: one account, and no internal transfers (§28).

The filter lives here rather than in each hook. Every hook already reads ``ctx.store``, so
scoping the view once — before the hook runs — makes the rule universal: a tile cannot
forget it, and a new tile inherits it.

Two config keys drive it:

* ``account`` — an account id, or ``"total"`` / ``"all"`` / absent for every account.
* ``include_transfers`` — default false. Transaction-kind rows marked ``Transfers`` or
  ``Credit Card Payment`` are money moving between the user's own accounts, not spending
  or income, so they are removed before any tile computes a total. A transaction-history
  tile can opt back in by setting this true.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any

from finance_tool.engine import periods as per
from finance_tool.engine.categories import is_transfer
from finance_tool.hooks.types import HookContext
from finance_tool.store.store import StoreView

ALL = "total"

# Tiles that read bank transactions or account balances. Only these show the account
# selector (§4.6); a plan-only tile scoped to one account would silently report zero actual
# spend and no plan, which is a lie about the plan rather than a view of the bank.
ACCOUNT_SCOPED = frozenset({
    "hero_pl", "period_summary", "weekly_pl", "spending_calendar",
    "uncategorised_review", "pending_categorisation", "untracked_charges",
    "net_worth", "budget_pace", "metric_strip", "record_months", "pl_trend",
    "category_donut", "month_table", "budget_vs_actual", "liquid_forecast",
    "spending_composition", "plan_vs_actual", "cumulative_savings",
    "savings_record", "spend_by_tag", "daily_spend", "budget_report",
    "top_merchants", "transactions_recent", "spent", "gained",
})


def supports_account(hook_id: str) -> bool:
    return hook_id in ACCOUNT_SCOPED


def scope_config(config: dict[str, Any] | None) -> tuple[str, bool]:
    """The account id to keep (``""`` for every account) and whether transfers stay."""
    config = config or {}
    account = str(config.get("account") or "").strip()
    if account.lower() in {"", "all", "total"}:
        account = ""
    return account, bool(config.get("include_transfers"))


def scoped_view(view: StoreView, *, account: str = "",
                include_transfers: bool = False) -> StoreView:
    """The same snapshot with only one account's rows, and transfers removed."""
    accounts = view.doc.accounts
    transactions = view.doc.transactions
    if account:
        accounts = [entry for entry in accounts if entry.id == account]
        transactions = [entry for entry in transactions if entry.account == account]
    if not include_transfers:
        transactions = [entry for entry in transactions
                        if not is_transfer(entry.category)]
    if accounts is view.doc.accounts and transactions is view.doc.transactions:
        return view
    return replace(view, doc=replace(view.doc, accounts=accounts,
                                    transactions=transactions))


def scoped_context(ctx: HookContext, config: dict[str, Any] | None) -> HookContext:
    account, include_transfers = scope_config(config)
    view = scoped_view(ctx.store, account=account,
                       include_transfers=include_transfers)
    return ctx if view is ctx.store else replace(ctx, store=view)


def _iso(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def config_span(ctx: HookContext, config: dict[str, Any] | None
                ) -> tuple[date, date, str]:
    """The period a tile asks for, defaulting to the canvas's own span.

    ``start``/``end`` are a custom range; otherwise ``period`` is a lens and ``anchor`` an
    ISO date inside it. Bad config falls back to the canvas rather than raising — a tile
    may never fail on a malformed choice.
    """
    config = config or {}
    start = _iso(config.get("start"))
    end = _iso(config.get("end"))
    if start and end:
        if start > end:
            start, end = end, start
        return start, end, f"{start:%d %b %Y} – {end:%d %b %Y}"
    lens = per.normalise_lens(str(config.get("period") or "")) if config.get("period") \
        else ctx.lens
    anchor = _iso(config.get("anchor")) or ctx.today
    span = per.range_for_lens(lens, anchor)
    return span[0], span[1], per.label_for(lens, span)
