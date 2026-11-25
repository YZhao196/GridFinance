"""The shared sync half, with a synthetic FetchResult (§22).

Feeds are tested separately. Here the rows are already typed, so these tests cover the part
every feed shares: account adoption, identity, currency, watermarks and failure — none of
which should depend on which provider answered.
"""

from datetime import date, datetime, timedelta, timezone

import pytest

from finance_tool.engine import categorise as cat
from finance_tool.engine import sync as sy
from finance_tool.engine.sync import FetchResult, RemoteAccount, RemoteTransaction
from finance_tool.store.entities import (
    EXPENSE,
    Account,
    Item,
    Rule,
    StoreDocument,
)
from finance_tool.store.store import Store

TODAY = date(2026, 9, 30)
NOW = datetime(2026, 9, 30, 12, 0)


def epoch(when: date) -> int:
    return int(datetime(when.year, when.month, when.day, tzinfo=timezone.utc).timestamp())


def txn(txn_id: str, when: date | None, amount: float, description: str
        ) -> RemoteTransaction:
    return RemoteTransaction(id=txn_id, amount=amount, description=description,
                             posted=when, posted_epoch=epoch(when) if when else 0)


def remote(account_id: str = "acc-1", name: str = "Savings", currency: str = "AUD",
           balance: float | None = 2400.0, transactions=()) -> RemoteAccount:
    return RemoteAccount(id=account_id, name=name, currency=currency, balance=balance,
                         transactions=list(transactions))


def fetched(*accounts: RemoteAccount, errors=(), failed_ids=()) -> FetchResult:
    return FetchResult(accounts=list(accounts), errors=list(errors),
                       failed_ids=list(failed_ids), provider="redbark")


@pytest.fixture
def store():
    store = Store(
        doc=StoreDocument(accounts=[Account(
            id="a_everyday", name="Everyday", kind="transaction",
            balance=0.0, currency="AUD")]),
        data_dir=None,
        clock=lambda: NOW,
    )
    store.settings.enable_bank_sync = True
    cat.ensure_seed_rules(store)
    return store


def _apply(store, feed, **kwargs):
    return sy.apply_fetch(store, feed, provider="redbark", today=TODAY,
                          imported_at=NOW, **kwargs)


def test_sync_imports_a_matching_currency_account(store):
    result = _apply(store, fetched(remote(transactions=[
        txn("t1", date(2026, 9, 1), -10.0, "COLES 1234"),
    ])))

    assert result.ok is True and result.imported == 1
    account = store.view().account_by_external("acc-1", "redbark")
    assert account is not None and account.provider == "redbark"
    assert account.balance == pytest.approx(2400.0)
    assert account.high_water == epoch(date(2026, 9, 1))


def test_sync_is_idempotent(store):
    feed = fetched(remote(transactions=[txn("t1", date(2026, 9, 1), -10.0, "COLES")]))

    _apply(store, feed)
    second = _apply(store, feed)

    assert second.imported == 0
    assert second.summary.duplicates == 1
    assert len(store.doc.transactions) == 1


def test_two_same_day_same_amount_rows_both_survive(store):
    result = _apply(store, fetched(remote(transactions=[
        txn("c1", date(2026, 9, 22), -4.50, "CAFE LATTE"),
        txn("c2", date(2026, 9, 22), -4.50, "CAFE LATTE"),
    ])))

    assert result.imported == 2
    assert len(store.doc.transactions) == 2


def test_a_rule_categorises_on_the_way_in(store):
    store.add("rules", Rule(id="r_coles", match="COLES", category="Groceries",
                            priority=10))

    _apply(store, fetched(remote(transactions=[
        txn("t1", date(2026, 9, 1), -10.0, "COLES 1234"),
    ])))

    assert store.doc.transactions[0].category == "Groceries"


def test_a_foreign_currency_account_is_flagged_and_not_imported(store):
    result = _apply(store, fetched(remote(
        account_id="acc-usd", name="US Savings", currency="USD",
        transactions=[txn("u1", date(2026, 9, 1), -10.0, "FOREIGN")])))

    assert result.imported == 0
    assert result.skipped_accounts and "USD" in result.skipped_accounts[0]
    assert not any(txn.external_id == "u1" for txn in store.doc.transactions)


def test_a_missing_balance_does_not_zero_a_known_account(store):
    store.view().account("a_everyday").balance = 100.0

    _apply(store, fetched(remote(name="Everyday", balance=None)))

    assert store.view().account("a_everyday").balance == pytest.approx(100.0)


def test_an_empty_account_records_that_it_was_read(store):
    result = _apply(store, fetched(remote(transactions=[])))

    assert result.ok is True
    account = store.view().account_by_external("acc-1", "redbark")
    assert account.high_water == epoch(TODAY)


def test_the_next_run_reaches_back_for_late_transactions(store):
    _apply(store, fetched(remote(transactions=[txn("t1", date(2026, 9, 20), -10.0, "X")])))

    start = sy._start_for(store, "redbark", today=TODAY, lookback_days=90)

    assert start == date(2026, 9, 15)          # high-water 20 Sep minus 5 days


def test_a_failed_account_does_not_advance_its_watermark(store):
    result = _apply(store, fetched(
        remote(account_id="acc-bad", transactions=[]),
        errors=["Bad account: HTTP 500"], failed_ids=["acc-bad"]))

    assert result.ok is False
    assert store.view().account_by_external("acc-bad", "redbark").high_water is None


def test_a_partial_failure_keeps_the_healthy_account(store):
    result = _apply(store, fetched(
        remote(account_id="acc-ok", transactions=[
            txn("t1", date(2026, 9, 1), -10.0, "COLES")]),
        remote(account_id="acc-bad", transactions=[]),
        errors=["Bad: HTTP 500"], failed_ids=["acc-bad"]))

    assert result.ok is True
    assert result.failed_accounts == 1
    assert result.imported == 1


def test_an_undated_row_is_counted_not_dropped(store):
    result = _apply(store, fetched(remote(transactions=[
        txn("late", None, -10.0, "NO DATE"),
    ])))

    assert result.imported == 0
    assert any("no readable date" in warning for warning in result.warnings)


def test_sync_never_touches_the_plan(store):
    store.add("items", Item(id="d_rent", name="Rent", amount=520.0, type=EXPENSE,
                            start=date(2026, 9, 1)))
    before = store.doc.items[0].to_dict()

    _apply(store, fetched(remote(transactions=[
        txn("t1", date(2026, 9, 1), -520.0, "RENT")])))

    assert store.doc.items[0].to_dict() == before


def test_high_water_is_absent_for_an_unknown_account(store):
    assert sy.high_water_date(store, "missing", provider="redbark") is None


def test_provider_selection_is_redbark_only(store):
    from finance_tool.store.secrets import Secrets

    assert sy.FEED_PROVIDERS == ("redbark",)
    assert sy.provider_for(store.view(), Secrets(feed_redbark="k")) == "redbark"
    assert sy.provider_for(store.view(), Secrets(), "banksync") == ""
    assert sy.sync_enabled(store.view(), Secrets(feed_redbark="k")) is True
    store.settings.enable_bank_sync = False
    assert sy.sync_enabled(store.view(), Secrets(feed_redbark="k")) is False
