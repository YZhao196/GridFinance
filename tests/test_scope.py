"""Tile scope: one account, and internal transfers out (§28)."""

from datetime import date

from finance_tool.hooks import cache as hc
from finance_tool.hooks import library, scope
from finance_tool.hooks.types import HookContext, WidgetData
from finance_tool.store.entities import (
    Account,
    Settings,
    StoreDocument,
    Transaction,
)
from finance_tool.store.store import Store

OCTOBER = (date(2026, 10, 1), date(2026, 10, 31))
TODAY = date(2026, 10, 7)


def _store() -> Store:
    return Store(doc=StoreDocument(
        accounts=[
            Account(id="a_1", name="Everyday", balance=100.0, currency="AUD"),
            Account(id="a_2", name="Savings", balance=500.0, currency="AUD"),
        ],
        transactions=[
            Transaction(id="t1", date=date(2026, 10, 1), amount=-10.0,
                        description="COLES", account="a_1", category="Groceries"),
            Transaction(id="t2", date=date(2026, 10, 2), amount=-20.0,
                        description="TO SAVINGS", account="a_1",
                        category="Transfers"),
            Transaction(id="t3", date=date(2026, 10, 3), amount=-30.0,
                        description="DINNER", account="a_2",
                        category="Dining & Takeaway"),
        ],
    ), settings=Settings(), data_dir=None)


def _context(store: Store) -> HookContext:
    return HookContext(store=store.view(), lens="month", start=OCTOBER[0],
                       end=OCTOBER[1], label="October 2026", today=TODAY)


def _ids(view) -> list[str]:
    return [txn.id for txn in view.transactions]


def test_the_default_scope_removes_transfer_rows():
    view = scope.scoped_view(_store().view())

    assert _ids(view) == ["t1", "t3"]


def test_a_tile_can_opt_back_into_transfers():
    view = scope.scoped_view(_store().view(), include_transfers=True)

    assert _ids(view) == ["t1", "t2", "t3"]


def test_account_scope_keeps_only_that_account():
    view = scope.scoped_view(_store().view(), account="a_2")

    assert _ids(view) == ["t3"]
    assert [account.id for account in view.accounts] == ["a_2"]


def test_total_and_all_mean_every_account():
    store = _store()

    for value in ("", "all", "ALL", "total", "Total"):
        account, include = scope.scope_config({"account": value})
        assert account == ""
        assert include is False
        assert len(scope.scoped_view(store.view(), account=account).transactions) == 2


def test_the_cache_scopes_before_the_hook_and_keys_by_account():
    def count(ctx, config):
        return WidgetData(value=float(len(ctx.store.transactions)))

    cache = hc.HookCache()
    ctx = _context(_store())

    one = cache.call("count", count, ctx, {"account": "a_1"})
    two = cache.call("count", count, ctx, {"account": "a_2"})
    whole = cache.call("count", count, ctx, {})

    assert (one.value, two.value, whole.value) == (1.0, 1.0, 2.0)
    assert cache.misses == 3                    # each scope is its own key


def test_every_account_scoped_hook_is_a_real_tile():
    assert scope.ACCOUNT_SCOPED <= set(library.hook_ids())
    assert "daily_spend" in scope.ACCOUNT_SCOPED
    assert "incoming_ledger" not in scope.ACCOUNT_SCOPED
    assert "notepad" not in scope.ACCOUNT_SCOPED
