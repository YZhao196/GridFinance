"""Regression tests for a batch of engine and API fixes. Every figure is worked by hand."""

import time
from datetime import date, datetime

import pytest

from finance_tool import webapp
from finance_tool.demo import TODAY as DEMO_TODAY, demo_store
from finance_tool.engine import analytics as an
from finance_tool.engine import categories as cats
from finance_tool.engine import detect as det
from finance_tool.engine import goals as gl
from finance_tool.engine import ledger as led
from finance_tool.engine import transfers
from finance_tool.engine.recurrence import occurrence_dates
from finance_tool.engine.rrule import parse_rrule
from finance_tool.hooks import library
from finance_tool.hooks.types import HookContext
from finance_tool.store.entities import (
    EXPENSE, INCOME, Account, Goal, Item, Settings, StoreDocument, Transaction)
from finance_tool.store.store import Store

from fixtures import TODAY, build_store


def _store(items=(), goals=(), transactions=(), accounts=()):
    return Store(doc=StoreDocument(items=list(items), goals=list(goals),
                                   transactions=list(transactions), accounts=list(accounts)),
                 settings=Settings(), data_dir=None, clock=lambda: datetime(2026, 10, 7, 12))


def monthly(item_id, kind, amount, start, end=None, day=1, **kw):
    return Item(id=item_id, name=item_id, type=kind, amount=amount, start=start, end=end,
                recurrence={"rrule": f"FREQ=MONTHLY;BYMONTHDAY={day}"}, **kw)


# ------------------------------------------------------------- 3: forecast from today


def test_liquid_forecast_does_not_recount_the_elapsed_part_of_the_period():
    view = build_store().view()
    ctx = HookContext(store=view, lens="month", start=date(2026, 10, 1),
                      end=date(2026, 10, 31), label="Oct", today=TODAY)
    point = library.liquid_forecast(ctx, {"months": 2}).extra["points"][0]
    # Opening is the balance today (10400). Oct 8-31 brings salary 3200 + freelance on
    # 16 and 30 Oct 900, less Spotify 12.99, electricity 145, gym 24, water 60 and
    # coffee on 10 Mon/Wed/Fri days x 4.50 = 45: 4100 - 286.99 = 3813.01.
    assert point["net"] == pytest.approx(3813.01)
    assert point["balance"] == pytest.approx(10400 + 3813.01)


# ------------------------------------------------- 4: goals honour item start and end


def test_goal_surplus_and_ledger_plan_skip_items_that_are_not_active():
    store = _store(
        items=[monthly("inc", INCOME, 1000, date(2025, 1, 1)),
               monthly("old", EXPENSE, 400, date(2025, 1, 1), end=date(2025, 12, 31), category="A"),
               monthly("new", EXPENSE, 300, date(2030, 1, 1), category="B")],
        goals=[Goal(id="g", name="G", target=1200.0, saved=0.0)])
    view, today = store.view(), date(2026, 10, 7)
    # Only the 1000 income is live today, so the surplus is 1000 and 1200 takes 2 months.
    assert gl.monthly_surplus(view, today) == pytest.approx(1000.0)
    proj = gl.goal_projections(view, today)[0]
    assert (proj.monthly, proj.months, proj.eta) == (pytest.approx(1000.0), 2, date(2026, 12, 7))
    assert led.monthly_plan_by_category(view.items, today) == {}
    assert led.plan_totals(view, (date(2026, 10, 1), date(2026, 10, 31))).net == pytest.approx(1000.0)


def test_a_linked_goal_ignores_items_that_are_not_active():
    store = _store(
        items=[monthly("save", EXPENSE, 300, date(2025, 1, 1), end=date(2025, 12, 31))],
        goals=[Goal(id="g", name="G", target=1200.0, saved=0.0, linked_def_ids=["save"])])
    view = store.view()
    assert gl.linked_monthly(view, view.goal("g")) == pytest.approx(300.0)  # no date: counts
    assert gl.linked_monthly(view, view.goal("g"), date(2026, 10, 7)) == 0.0
    assert gl.contributions(view, date(2026, 10, 7))["g"] == 0.0


# ------------------------------------------------------ 5: month bars are whole months


def test_week_lens_month_bars_and_averages_cover_the_whole_month():
    view = build_store().view()
    week = (date(2026, 9, 28), date(2026, 10, 4))
    # October nets 3250.51 whole (4550 income - 1299.49 expenses), not just 1-4 Oct.
    last = an.month_over_month(view, week, periods=3)[-1]
    assert last.label.startswith("October") and last.span == (date(2026, 10, 1), date(2026, 10, 31))
    assert last.plan_net == pytest.approx(3250.51)
    month = (date(2026, 10, 1), date(2026, 10, 31))
    assert an.metrics(view, week).avg_net == pytest.approx(an.metrics(view, month).avg_net)


# --------------------------------------------------- 6: bills are selected by due date


def test_due_soon_overdue_and_calendar_use_the_due_date():
    a = Item(id="a", name="A", type=EXPENSE, amount=100, start=date(2026, 10, 11), due="2026-11-20")
    b = Item(id="b", name="B", type=EXPENSE, amount=50, start=date(2026, 10, 25), due="1",
             recurrence={"rrule": "FREQ=MONTHLY;BYMONTHDAY=25"})
    view, today = _store(items=[a, b]).view(), date(2026, 11, 15)
    # A is due 20 Nov (5 days away). B's 25 Oct occurrence resolves to due 1 Nov: overdue (a due day before the occurrence day is next month's).
    assert [o.item_id for o in led.due_soon_bills(view, today)] == ["a"]
    assert [(o.item_id, o.date) for o in led.overdue_bills(view, today)] == [("b", date(2026, 10, 25))]
    # November's calendar holds exactly the bills falling due in November.
    due = led.bills_due_in_range(view, date(2026, 11, 1), date(2026, 11, 30), include_paid=True)
    assert [(o.item_id, o.due) for o in due] == [("b", date(2026, 11, 1)), ("a", date(2026, 11, 20))]


# ----------------------------------------------- 10: transfers are not subscriptions


def test_recurring_transfers_are_not_untracked_subscriptions():
    rows = []
    for i, month in enumerate((1, 2, 3, 4)):
        rows.append(Transaction(id=f"s{i}", date=date(2026, month, 5), amount=-500.0,
                                description="TRANSFER TO SAVINGS", category="Transfers"))
        rows.append(Transaction(id=f"n{i}", date=date(2026, month, 9), amount=-35.5,
                                description="NETFLIX"))
    found = det.detect_subscriptions(_store(transactions=rows).view())
    assert len(found) == 1 and "NETFLIX" in str(found[0]) and "SAVINGS" not in str(found[0])


# ------------------------------------------------ 11: a split keeps the month-end day


def test_split_tail_keeps_a_month_end_and_a_leap_day_schedule():
    month_end = Item(id="m", name="M", type=EXPENSE, amount=1, start=date(2026, 1, 31),
                     recurrence={"rrule": "FREQ=MONTHLY"})
    leap = Item(id="y", name="Y", type=EXPENSE, amount=1, start=date(2024, 2, 29),
                recurrence={"rrule": "FREQ=YEARLY"})
    store = _store(items=[month_end, leap])
    _, tail = store.split_series_from("m", date(2026, 2, 28))
    got = occurrence_dates(tail, date(2026, 1, 1), date(2026, 6, 30))
    assert got == [date(2026, 2, 28), date(2026, 3, 31), date(2026, 4, 30),
                   date(2026, 5, 31), date(2026, 6, 30)]
    _, tail = store.split_series_from("y", date(2025, 2, 28))
    got = occurrence_dates(tail, date(2025, 1, 1), date(2028, 12, 31))
    assert got == [date(2025, 2, 28), date(2026, 2, 28), date(2027, 2, 28), date(2028, 2, 29)]


# ------------------------------------------------------ 12: rate matches the scheduler


@pytest.mark.parametrize("text", [
    "FREQ=MONTHLY;BYMONTHDAY=31,-1",
    "FREQ=MONTHLY;BYMONTHDAY=29,30,31",
    "FREQ=MONTHLY;BYDAY=4FR,5FR",
    "FREQ=MONTHLY;BYDAY=1MO,2MO,3MO,4MO,5MO",
    "FREQ=DAILY;BYMONTH=2,3;INTERVAL=3",
])
def test_rate_per_month_equals_the_scheduler_count(text):
    rule = parse_rrule(text)
    actual = len(rule.dates(date(2000, 1, 31), date(2000, 1, 1), date(2399, 12, 31))) / 4800
    assert rule.rate_per_month() == pytest.approx(actual, abs=0.002)
    if "31,-1" in text:
        assert rule.rate_per_month() == pytest.approx(1.0)   # both are the last day


# ---------------------------------------------- 14: category kinds ignore case


@pytest.mark.parametrize("name", ["transfers", "TRANSFERS", "Transfer", " transfer ",
                                  "Credit card payment", "Transfers"])
def test_transfer_kind_is_case_insensitive(name):
    assert cats.kind_of(name) == cats.TRANSFER and cats.is_transfer(name)


def test_unknown_names_are_still_spending():
    assert cats.kind_of("Pocket money") == cats.EXPENSE


# ------------------------------------- 15: a big equal-amount batch does not recurse


def test_detecting_a_thousand_equal_transfers_does_not_overflow_the_stack():
    rows = []
    for i in range(1100):
        day = date(2026, 10, 1 + i % 3)
        rows.append(Transaction(id=f"d{i:04d}", date=day, amount=-10.0, account="a_1", description="OUT"))
        rows.append(Transaction(id=f"c{i:04d}", date=day, amount=10.0, account="a_2", description="IN"))
    store = _store(transactions=rows, accounts=[Account(id="a_1", name="A"), Account(id="a_2", name="B")])
    started = time.perf_counter()
    pairs = transfers.detect_transfers(store.view())
    assert len(pairs) == 1100               # every debit finds a credit on its own day
    assert time.perf_counter() - started < 30


# ---------------------------------------- 40 and 43: transactions API, paging, names


@pytest.fixture
def server(tmp_path):
    def factory():
        store = demo_store(DEMO_TODAY, data_dir=tmp_path)
        store.save()
        return store
    srv = webapp.Server(tmp_path, port=0, today=DEMO_TODAY, store_factory=factory)
    yield srv
    srv.close()


def ok(srv, method, path, body=None):
    status, payload = srv.dispatch(method, path, body or {})
    assert status == 200, payload
    return payload


def test_every_row_is_reachable_by_paging_past_the_server_cap(server):
    def add(store):
        store.doc.transactions += [
            Transaction(id=f"bulk{i:04d}", date=date(2025, 1, 1), amount=-1.0, description=f"B{i}",
                        category="Food") for i in range(1100)]
        store.version += 1
    server.worker.submit(add, server.app.store).result()
    first = ok(server, "GET", "/api/transactions?limit=5000&sort=date&dir=desc")
    assert first["total"] == 1112 and len(first["rows"]) == 1000
    rest = ok(server, "GET", "/api/transactions?limit=1000&offset=1000&sort=date&dir=desc")
    assert len(rest["rows"]) == 112
    ids = {r["id"] for r in first["rows"]} | {r["id"] for r in rest["rows"]}
    assert len(ids) == 1112


def test_the_named_uncategorised_category_matches_the_unset_ones(server):
    unset = ok(server, "GET", "/api/transactions?uncategorised=true")
    named = ok(server, "GET", "/api/transactions?category=Uncategorised")
    assert unset["total"] == 2 and named["total"] == 2
    ok(server, "PUT", "/api/e/transactions/t_4", {"category": "Uncategorised"})
    assert ok(server, "GET", "/api/e/transactions/t_4")["category"] in (None, "")


def test_an_out_of_range_due_day_is_unreadable_not_clamped():
    from finance_tool.engine import recurrence as rec

    occ = date(2026, 3, 5)
    for junk in ("0", "32", "99"):
        item = monthly("x", EXPENSE, 10, date(2026, 1, 1))
        item.due = junk
        assert rec._due_date(item, occ, None) == occ  # falls back to the occurrence itself
    item = monthly("y", EXPENSE, 10, date(2026, 1, 1))
    item.due = "31"
    assert rec._due_date(item, occ, None) == date(2026, 3, 31)
