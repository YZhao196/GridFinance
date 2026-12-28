"""Pending rows settle, failed syncs are not stamped, and small window/failure polish (§22)."""

import json
from datetime import date, datetime, timezone

import pytest

from finance_tool import webapp
from finance_tool.demo import TODAY as DEMO_TODAY
from finance_tool.demo import demo_store
from finance_tool.engine import feeds, sheets
from finance_tool.engine import sync as sy
from finance_tool.engine.sync import FetchResult, RemoteAccount, RemoteTransaction
from finance_tool.store.entities import Account, StoreDocument
from finance_tool.store.store import Store

TODAY = date(2026, 9, 30)
NOW = datetime(2026, 9, 30, 12, 0)


def _epoch(when):
    return int(datetime(when.year, when.month, when.day, tzinfo=timezone.utc).timestamp())


def _txn(txn_id, when, amount, pending):
    return RemoteTransaction(id=txn_id, amount=amount, description="CAFE", posted=when,
                             posted_epoch=0 if pending else _epoch(when), pending=pending)


def _feed(*txns):
    return FetchResult(accounts=[RemoteAccount(id="acc-1", name="Everyday", currency="AUD",
                                               balance=10.0, transactions=list(txns))],
                       provider="redbark")


@pytest.fixture
def store():
    made = Store(doc=StoreDocument(accounts=[Account(
        id="a1", name="Everyday", kind="transaction", balance=0.0, currency="AUD")]),
        data_dir=None, clock=lambda: NOW)
    made.settings.enable_bank_sync = True
    made.settings.feed_include_pending = True
    return made


def _apply(store, feed, since=date(2026, 9, 1)):
    return sy.apply_fetch(store, feed, provider="redbark", today=TODAY, imported_at=NOW,
                          since=since)


def _rows(store):
    return {t.external_id: t for t in store.doc.transactions}


def test_same_id_pending_to_posted_updates_amount_and_status(store):
    _apply(store, _feed(_txn("p1", date(2026, 9, 20), -4.0, True)))
    _apply(store, _feed(_txn("p1", date(2026, 9, 21), -4.5, False)))

    (row,) = store.doc.transactions
    assert (row.status, row.amount, row.date) == ("posted", -4.5, date(2026, 9, 21))


def test_posted_under_a_new_id_replaces_the_pending_row(store):
    _apply(store, _feed(_txn("p1", date(2026, 9, 20), -4.0, True)))
    _apply(store, _feed(_txn("s1", date(2026, 9, 21), -4.5, False)))

    assert list(_rows(store)) == ["s1"]  # spend counted once


def test_pending_still_returned_is_kept_and_posted_rows_are_never_pruned(store):
    _apply(store, _feed(_txn("p1", date(2026, 9, 20), -4.0, True),
                        _txn("s0", date(2026, 9, 10), -9.0, False)))
    _apply(store, _feed(_txn("p1", date(2026, 9, 20), -4.0, True)))

    assert set(_rows(store)) == {"p1", "s0"}


def test_hand_touched_pending_rows_are_not_dropped(store):
    _apply(store, _feed(_txn("a", date(2026, 9, 20), -1.0, True),
                        _txn("b", date(2026, 9, 20), -2.0, True),
                        _txn("c", date(2026, 9, 20), -3.0, True),
                        _txn("d", date(2026, 9, 20), -4.0, True)))
    rows = _rows(store)
    rows["a"].category, rows["a"].category_source = "Dining", "user"
    rows["b"].note = "split with Sam"
    rows["c"].category = "Transfer"
    _apply(store, _feed())  # nothing returned any more

    assert set(_rows(store)) == {"a", "b", "c"}


def _vanished(store, *extra):
    """Store pending row 'x' (plus any extras), then a sync that no longer returns them."""
    _apply(store, _feed(_txn("x", date(2026, 9, 20), -7.0, True), *extra))
    return _rows(store)["x"]


@pytest.mark.parametrize("case", ["tag", "review", "audit_link", "audit_target",
                                  "user_rule", "transfer_pair"])
def test_referenced_pending_rows_survive_the_feed_dropping_them(store, case):
    from finance_tool.store.entities import AuditEntry, ReviewItem
    if case == "transfer_pair":
        store.doc.accounts.append(Account(id="a2", name="Save", kind="savings", balance=0.0,
                                          currency="AUD"))
    row = _vanished(store)
    if case == "tag":
        row.tags = ["trip"]
    elif case == "review":
        store.doc.reviews.append(ReviewItem(id="r1", transaction_id=row.id, status="resolved"))
    elif case == "audit_link":
        store.doc.audit.append(AuditEntry(id="au1", action="settle_bill", target="item1",
                                          detail=f"paid 2026-09-20 \u00b7 transaction {row.id}"))
    elif case == "audit_target":
        store.doc.audit.append(AuditEntry(id="au1", action="add_note", target=row.id))
    elif case == "user_rule":
        row.rule_id = "rule_mine"
    elif case == "transfer_pair":
        from finance_tool.store.entities import Transaction
        store.doc.transactions.append(Transaction(
            id="t_other", date=date(2026, 9, 20), amount=7.0, description="IN", account="a2"))
    result = _apply(store, _feed())
    assert "x" in _rows(store) and result.pending_dropped == 0


def test_unreferenced_pending_row_is_dropped_and_counted_in_the_summary(store):
    row = _vanished(store)
    row.rule_id = "seed_coffee"  # a seed rule is the app's, not the user's
    result = _apply(store, _feed())
    assert "x" not in _rows(store)
    assert result.pending_dropped == 1 and "1 dropped" in result.describe()


def test_settled_pending_rows_are_counted_in_the_summary(store):
    _vanished(store)
    result = _apply(store, _feed(_txn("x", date(2026, 9, 21), -7.0, False)))
    assert result.pending_settled == 1
    assert "1 pending transaction settled, 0 dropped" in result.describe()


def test_pending_older_than_the_window_or_on_a_failed_account_is_kept(store):
    _apply(store, _feed(_txn("old", date(2026, 8, 1), -1.0, True),
                        _txn("p1", date(2026, 9, 20), -1.0, True)))
    _apply(store, FetchResult(accounts=[RemoteAccount(id="acc-1", name="Everyday",
                                                     currency="AUD", balance=1.0)],
                              errors=["Everyday: boom"], failed_ids=["acc-1"],
                              provider="redbark"))
    assert set(_rows(store)) == {"old", "p1"}
    _apply(store, _feed())
    assert set(_rows(store)) == {"old"}


def test_start_ignores_a_foreign_currency_account(store):
    store.doc.accounts[0].external_id, store.doc.accounts[0].provider = "acc-1", "redbark"
    store.doc.accounts[0].high_water = _epoch(date(2026, 9, 28))
    store.doc.accounts.append(Account(id="a2", name="USD", kind="transaction", balance=0.0,
                                      currency="USD", external_id="acc-2", provider="redbark"))
    store.settings.currency = "AUD"

    start = sy._start_for(store, "redbark", today=TODAY, lookback_days=90)

    assert start == date(2026, 9, 23)


# ------------------------------------------------------------ feeds failure messages


def _stub(account_status, names=("Everyday",)):
    class Stub:
        def request(self, method, url, *, data=None, headers=None):
            if "/v1/transactions" in url:
                return sy.Response(account_status, b"")
            if "/v1/balances" in url:
                return sy.Response(200, json.dumps({"data": []}).encode())
            rows = [{"id": f"acc_{i}", "connectionId": "c", "name": n, "type": "transaction",
                     "currency": "AUD", "accountNumber": f"1234567{i}"}
                    for i, n in enumerate(names)]
            return sy.Response(200, json.dumps(
                {"data": rows, "pagination": {"hasMore": False}}).encode())
    return Stub()


def test_every_account_refused_raises_the_reconnect_error():
    with pytest.raises(sy.SyncError) as caught:
        feeds.fetch_redbark("k", since=date(2026, 9, 1), today=TODAY,
                            transport=_stub(401, ("A", "B")))
    assert caught.value.needs_reconnect and caught.value.kind == "unauthorised"


def test_one_refused_account_beside_a_healthy_one_is_not_a_reconnect():
    calls = {"n": 0}
    base = _stub(200, ("A", "B"))

    class Mixed:
        def request(self, method, url, **kw):
            if "/v1/transactions" in url:
                calls["n"] += 1
                if "acc_0" in url:
                    return sy.Response(401, b"")
                return sy.Response(200, json.dumps(
                    {"data": [], "pagination": {"hasMore": False}}).encode())
            return base.request(method, url, **kw)

    out = feeds.fetch_redbark("k", since=date(2026, 9, 1), today=TODAY, transport=Mixed())
    assert len(out.errors) == 1 and out.failed_ids == ["acc_0"]


def test_a_truncated_message_does_not_repeat_the_account_name(monkeypatch):
    def boom(self, account, since, today, include_pending):
        raise sy.SyncError(f"{account.name}: Redbark returned more than 5 pages",
                           kind="truncated")
    monkeypatch.setattr(feeds._Redbark, "transactions", boom)
    out = feeds.fetch_redbark("k", since=date(2026, 9, 1), today=TODAY,
                              transport=_stub(200, ("A", "B")))
    assert out.errors[0].count("A:") == 1


# ----------------------------------------------------- failed syncs are not stamped


@pytest.fixture
def server(tmp_path):
    def factory():
        made = demo_store(DEMO_TODAY, data_dir=tmp_path)
        made.save()
        return made

    srv = webapp.Server(tmp_path, port=0, today=DEMO_TODAY, store_factory=factory)
    yield srv
    srv.close()


def test_a_failed_sync_does_not_stamp_last_refreshed(server, monkeypatch):
    server.dispatch("PATCH", "/api/settings", {
        "sheets_enabled": True,
        "sheets_url": "https://docs.google.com/spreadsheets/d/abc/edit"})

    def broken(*args, **kwargs):
        raise sheets.SheetError("the sheet is private")
    monkeypatch.setattr(sheets, "run_sheet_sync", broken)

    status, out = server.dispatch("POST", "/api/sync", None)

    assert status == 200 and out["ok"] is False
    _, boot = server.dispatch("GET", "/api/bootstrap", None)
    assert not boot["settings"]["feed_last_sync"]


def test_an_account_with_unreadable_rows_counts_as_not_fully_read(monkeypatch):
    class Rows:
        def request(self, method, url, **kw):
            if "/v1/transactions" in url:
                return sy.Response(200, json.dumps({"data": [{"id": "bad"}],
                                                    "pagination": {"hasMore": False}}).encode())
            return _stub(200).request(method, url, **kw)

    monkeypatch.setattr(feeds, "_map_redbark_transaction", lambda row, account_id: None)
    out = feeds.fetch_redbark("k", since=date(2026, 9, 1), today=TODAY, transport=Rows())
    assert out.failed_ids == ["acc_0"] and not out.errors  # kept, retried, never pruned


def test_a_protected_pending_row_adopts_its_posted_twin_instead_of_doubling(store):
    _apply(store, _feed(_txn("p1", date(2026, 9, 20), -33.0, True),
                        _txn("p2", date(2026, 9, 21), -12.5, True)))
    rows = _rows(store)
    rows["p1"].tags = ["holiday"]  # the user touched this one
    # The bank re-issues both as posted under new ids: p1 must keep its tag on ONE row.
    _apply(store, _feed(_txn("s1", date(2026, 9, 22), -33.0, False),
                        _txn("s2", date(2026, 9, 22), -12.5, False)))

    after = _rows(store)
    assert set(after) == {"s1", "s2"}  # no pending twin left behind, spend counted once
    assert after["s1"].tags == ["holiday"] and after["s1"].status == "posted"


def test_an_ambiguous_twin_is_left_alone(store):
    _apply(store, _feed(_txn("p1", date(2026, 9, 20), -33.0, True)))
    _rows(store)["p1"].tags = ["holiday"]
    _apply(store, _feed(_txn("s1", date(2026, 9, 21), -33.0, False),
                        _txn("s2", date(2026, 9, 22), -33.0, False)))  # two equal candidates
    assert "p1" in _rows(store) and {"s1", "s2"} <= set(_rows(store))


def test_a_pending_row_matching_a_bill_marked_paid_by_hand_is_not_dropped(store):
    from finance_tool.store.entities import EXPENSE, Item

    _apply(store, _feed(_txn("p1", date(2026, 9, 20), -33.0, True),
                        _txn("p2", date(2026, 9, 21), -12.5, True)))
    store.doc.items.append(Item(id="d_bill", name="Phone", type=EXPENSE, amount=33.0,
                                start=date(2026, 9, 1), paid=[date(2026, 9, 19)]))
    _apply(store, _feed())  # the feed stops returning both pending rows

    assert set(_rows(store)) == {"p1"}  # the paid bill's row stays; the unrelated one goes


def test_a_hand_paid_look_alike_is_not_counted_beside_its_posted_twin(store):
    from finance_tool.store.entities import EXPENSE, Item

    store.doc.items.append(Item(id="d_bill", name="Phone", type=EXPENSE, amount=33.0,
                                start=date(2026, 9, 1), paid=[date(2026, 9, 19)]))
    _apply(store, _feed(_txn("p1", date(2026, 9, 20), -33.0, True)))
    # Re-issued posted under a new id, four days later: too far to adopt, still the same spend.
    _apply(store, _feed(_txn("s1", date(2026, 9, 24), -33.0, False)))

    assert set(_rows(store)) == {"s1"}
