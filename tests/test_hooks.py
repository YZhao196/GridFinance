from dataclasses import replace
from datetime import date, datetime

import pytest

from finance_tool.engine import ledger as led
from finance_tool.engine import review
from finance_tool.hooks import cache as hc
from finance_tool.hooks import library
from finance_tool.hooks import templates as ht
from finance_tool.hooks.types import HookContext, Row, WidgetData, widget_data
from finance_tool.store.entities import (
    EXPENSE,
    Account,
    AuditEntry,
    ChatMessage,
    CustomTile,
    Goal,
    ImportRecord,
    Item,
    Note,
    Rule,
    Settings,
    StoreDocument,
    Transaction,
)
from finance_tool.store.store import Store

from fixtures import TODAY, build_store

OCTOBER = (date(2026, 10, 1), date(2026, 10, 31))


@pytest.fixture
def store():
    return build_store()


@pytest.fixture
def ctx(store):
    return HookContext(store=store.view(), lens="month", start=OCTOBER[0], end=OCTOBER[1],
                       label="October 2026", today=TODAY)


def series(*pairs):
    return [(date(2026, 10, day), value) for day, value in pairs]


# ---------------------------------------------------------------------- WidgetData


def test_the_sign_is_derived_unless_it_is_set():
    assert WidgetData(value=10).effective_sign == 1
    assert WidgetData(value=-10).effective_sign == -1
    assert WidgetData(value=0).effective_sign == 0
    assert WidgetData(value=None).effective_sign == 0
    # An explicit sign overrides the value — for a figure where up is bad.
    assert WidgetData(value=10, sign=-1).effective_sign == -1


def test_one_point_is_a_fact_and_two_is_a_trend():
    assert WidgetData(series=series((1, 5))).has_series is False
    assert WidgetData(series=series((1, 5), (2, 6))).has_series is True
    assert WidgetData(series=None).has_series is False
    assert WidgetData(series=[]).has_series is False


def test_emptiness():
    assert WidgetData().is_empty is True
    assert WidgetData(value=0).is_empty is False
    assert WidgetData(note="+12 uncategorised").is_empty is False
    assert WidgetData(rows=[]).is_empty is False


def test_row_sign_follows_the_value_by_default():
    assert Row(label="x", value=5.0).effective_sign == 1
    assert Row(label="x", value=-5.0).effective_sign == -1
    assert Row(label="x", value=None).effective_sign == 0
    assert Row(label="x", value=5.0, sign=-1).effective_sign == -1


def test_widget_data_helpers_do_not_mutate():
    original = widget_data(10.0, series=series((1, 1)), note="hi")
    assert original.with_value(20.0).value == 20.0
    assert original.value == 10.0
    assert original.without_series().series is None
    assert original.series


def test_the_context_exposes_its_span_and_its_peers(ctx):
    peer = WidgetData(value=99.0)
    ctx = replace(ctx, peers={"hero": peer})

    assert ctx.span == OCTOBER
    assert ctx.peer("hero") is peer
    assert ctx.peer("nobody") is None


def test_a_tile_without_its_own_period_follows_the_canvas_period(ctx):
    """Spent and Gained on a canvas moved back a month must show that month, not today's."""
    sept = replace(ctx, start=date(2026, 9, 1), end=date(2026, 9, 30), label="September 2026")
    for hook in (library.spent, library.gained):
        assert hook(sept, {}).note == "September 2026"
        assert hook(ctx, {}).note == "October 2026"
        assert hook(sept, {"period": "month", "anchor": "2026-10-10"}).note == "October 2026"


# ----------------------------------------------------------------------- templates


def constant(value):
    return lambda ctx, config: WidgetData(value=value)


def test_ratio_divides_and_reports_its_parts(ctx):
    hook = ht.ratio(constant(4550.0), constant(1299.49))
    data = hook(ctx, {})

    assert data.value == pytest.approx(4550.0 / 1299.49)
    assert data.extra["numerator"] == 4550.0
    assert data.extra["denominator"] == 1299.49


def test_ratio_is_guarded_against_a_zero_denominator(ctx):
    assert ht.ratio(constant(10.0), constant(0.0))(ctx, {}) is None
    assert ht.ratio(constant(10.0), constant(None))(ctx, {}) is None


def test_ratio_of_nothing_is_nothing(ctx):
    missing = lambda ctx, config: None
    assert ht.ratio(missing, constant(10.0))(ctx, {}) is None
    assert ht.ratio(constant(10.0), missing)(ctx, {}) is None


def test_ratio_accepts_a_plain_number_as_a_constant(ctx):
    assert ht.ratio(constant(12.0), 12)(ctx, {}).value == pytest.approx(1.0)


def test_ratio_pairs_series_on_dates_not_on_position(ctx):
    """Two widgets built from different lenses must not be zipped positionally."""
    left = lambda ctx, config: WidgetData(series=series((1, 10), (2, 20), (3, 30)))
    right = lambda ctx, config: WidgetData(series=series((2, 2), (3, 3)))
    data = ht.ratio(left, right)(ctx, {})

    assert data.series == [(date(2026, 10, 2), pytest.approx(10.0)),
                           (date(2026, 10, 3), pytest.approx(10.0))]


def test_ratio_ignores_a_zero_denominator_point_in_the_series(ctx):
    left = lambda ctx, config: WidgetData(series=series((1, 10), (2, 20)))
    right = lambda ctx, config: WidgetData(value=2.0, series=series((1, 0), (2, 2)))
    data = ht.ratio(left, right)(ctx, {})
    assert data.series == [(date(2026, 10, 2), pytest.approx(10.0))]


def test_share_of_returns_a_percentage(ctx):
    data = ht.share_of(constant(25.0), constant(200.0))(ctx, {})
    assert data.value == pytest.approx(12.5)
    assert data.extra["unit"] == "%"


def test_delta_subtracts_and_carries_its_parts(ctx):
    data = ht.delta(constant(4550.0), constant(4100.0))(ctx, {})
    assert data.value == pytest.approx(450.0)
    assert data.extra["minuend"] == 4550.0
    assert data.extra["subtrahend"] == 4100.0


def test_delta_can_go_negative(ctx):
    assert ht.delta(constant(4100.0), constant(4550.0))(ctx, {}).value == pytest.approx(-450.0)


def test_delta_of_a_series(ctx):
    left = lambda ctx, config: WidgetData(series=series((1, 10), (2, 20)))
    right = lambda ctx, config: WidgetData(series=series((1, 4), (2, 5)))
    assert ht.delta(left, right)(ctx, {}).series == [
        (date(2026, 10, 1), pytest.approx(6.0)),
        (date(2026, 10, 2), pytest.approx(15.0)),
    ]


def test_cumulative_runs_a_total(ctx):
    hook = ht.cumulative(lambda ctx, config: WidgetData(series=series((1, 10), (2, -3), (3, 5))))
    data = hook(ctx, {})

    assert data.series == [
        (date(2026, 10, 1), pytest.approx(10.0)),
        (date(2026, 10, 2), pytest.approx(7.0)),
        (date(2026, 10, 3), pytest.approx(12.0)),
    ]
    assert data.value == pytest.approx(12.0)      # the running total is the period total
    assert data.extra["cumulative"] is True


def test_cumulative_of_a_scalar_leaves_it_alone(ctx):
    data = ht.cumulative(constant(7.5))(ctx, {})
    assert data.value == pytest.approx(7.5)
    assert data.series is None


def test_rolling_mean_grows_in_from_the_left(ctx):
    hook = ht.rolling_mean(
        lambda ctx, config: WidgetData(series=series((1, 10), (2, 20), (3, 30))), 2)
    data = hook(ctx, {})

    # The first point is the mean of what exists; the rest are true two-point means.
    assert [value for _, value in data.series] == [10.0, pytest.approx(15.0),
                                                   pytest.approx(25.0)]
    assert data.extra["window"] == 2


def test_rolling_mean_of_a_window_longer_than_the_series_still_works(ctx):
    hook = ht.rolling_mean(lambda ctx, config: WidgetData(series=series((1, 10))), 12)
    data = hook(ctx, {})
    assert len(data.series) == 1
    assert data.series[0][1] == pytest.approx(10.0)


def test_a_window_of_zero_or_less_is_clamped(ctx):
    hook = ht.rolling_mean(lambda ctx, config: WidgetData(series=series((1, 4), (2, 8))), 0)
    assert [v for _, v in hook(ctx, {}).series] == [4.0, 8.0]


def test_scale(ctx):
    data = ht.scale(constant(10.0), 3.0)(ctx, {})
    assert data.value == pytest.approx(30.0)


def test_scale_of_a_series(ctx):
    data = ht.scale(lambda ctx, config: WidgetData(series=series((1, 2), (2, 4))), 2.0)(ctx, {})
    assert [v for _, v in data.series] == [4.0, 8.0]


def test_scale_leaves_an_absent_value_absent(ctx):
    missing = lambda ctx, config: WidgetData()
    assert ht.scale(missing, 2.0)(ctx, {}).value is None


def test_combine_sums_and_means(ctx):
    assert ht.combine(constant(1.0), constant(2.0), constant(3.0))(ctx, {}).value == \
        pytest.approx(6.0)
    assert ht.combine(constant(1.0), constant(2.0), constant(3.0),
                      op="mean")(ctx, {}).value == pytest.approx(2.0)


def test_combine_ignores_the_absent_and_refuses_the_empty(ctx):
    missing = lambda ctx, config: None
    assert ht.combine(constant(1.0), missing)(ctx, {}).value == pytest.approx(1.0)
    assert ht.combine(missing, missing)(ctx, {}) is None


def test_templates_are_not_a_closed_grammar(ctx):
    """§28: anything outside the set is still just a Python function."""
    def income_over_expenses(ctx, config):
        data = ctx.store
        from finance_tool.engine import ledger as led
        totals = led.plan_totals(data, ctx.span)
        if not totals.expenses:
            return None
        return WidgetData(value=totals.income / totals.expenses)

    assert income_over_expenses.__class__.__name__ == "function"

    data = income_over_expenses(ctx, {})
    assert data.value == pytest.approx(4550.0 / 1299.49)


def test_the_registry_names_every_template():
    assert set(ht.TEMPLATES) == {"ratio", "share_of", "delta", "cumulative",
                                 "rolling_mean", "scale", "combine"}


# --------------------------------------------------------------------------- cache


def test_freeze_makes_anything_hashable():
    assert hc.freeze({"a": 1, "b": 2}) == hc.freeze({"b": 2, "a": 1})
    assert hc.freeze([1, {"a": [2, 3]}]) == hc.freeze([1, {"a": [2, 3]}])
    assert hash(hc.freeze({"a": [1, 2], "b": {"c": 3}}))
    assert hc.freeze(None) is None


def test_the_key_covers_everything_the_output_depends_on(store, ctx):
    base = hc.cache_key("hero", {"period": "month"}, ctx)

    assert base != hc.cache_key("hero", {"period": "month"}, replace(ctx, lens="year"))
    assert base != hc.cache_key("hero", {"period": "month"}, replace(ctx, start=date(2026, 9, 1)))
    assert base != hc.cache_key("hero", {"period": "week"}, ctx)
    assert base != hc.cache_key("other", {"period": "month"}, ctx)


def test_a_store_write_invalidates_by_exact_key(store, ctx):
    """§28: memoised on store.version, so invalidation is exact rather than timed."""
    before = hc.cache_key("hero", {}, ctx)
    store.version += 1
    after = hc.cache_key("hero", {}, replace(ctx, store=store.view()))
    assert before != after


def test_a_currency_change_invalidates(store, ctx):
    before = hc.cache_key("hero", {}, ctx)
    store.settings.currency = "NZD"
    after = hc.cache_key("hero", {}, replace(ctx, store=store.view()))
    assert before != after


def test_a_cached_call_is_computed_once(ctx):
    calls = []

    def hook(ctx, config):
        calls.append(config)
        return WidgetData(value=42.0)

    cache = hc.HookCache()
    first = cache.call("h", hook, ctx, {"a": 1})
    second = cache.call("h", hook, ctx, {"a": 1})

    assert first is second
    assert len(calls) == 1
    assert cache.hits == 1
    assert cache.misses == 1


def test_a_different_config_is_a_different_entry(ctx):
    cache = hc.HookCache()
    cache.call("h", lambda ctx, config: WidgetData(value=config.get("n", 0)), ctx, {"n": 1})
    cache.call("h", lambda ctx, config: WidgetData(value=config.get("n", 0)), ctx, {"n": 2})
    assert cache.misses == 2
    assert len(cache) == 2


def test_absence_is_cached_too(ctx):
    """A hook that returns None is a result, and asking again should not recompute it."""
    calls = []

    def hook(ctx, config):
        calls.append(1)
        return None

    cache = hc.HookCache()
    assert cache.call("h", hook, ctx) is None
    assert cache.call("h", hook, ctx) is None
    assert len(calls) == 1


def test_a_hook_is_not_handed_the_callers_config_dict(ctx):
    """A hook must not be able to mutate the config the caller keeps."""
    seen = {}

    def hook(ctx, config):
        config["touched"] = True
        seen.update(config)
        return None

    original = {"a": 1}
    hc.HookCache().call("h", hook, ctx, original)

    assert seen == {"a": 1, "touched": True}
    assert original == {"a": 1}


def test_the_cache_evicts_the_oldest_first(ctx):
    cache = hc.HookCache(maxsize=2)
    cache.call("a", lambda ctx, config: WidgetData(value=1.0), ctx)
    cache.call("b", lambda ctx, config: WidgetData(value=2.0), ctx)
    cache.call("c", lambda ctx, config: WidgetData(value=3.0), ctx)

    assert len(cache) == 2
    assert cache.get(hc.cache_key("a", {}, ctx))[0] is False
    assert cache.get(hc.cache_key("c", {}, ctx))[0] is True


def test_clearing_and_the_hit_rate(ctx):
    cache = hc.HookCache()
    assert cache.hit_rate is None

    cache.call("h", lambda ctx, config: WidgetData(value=1.0), ctx)
    cache.call("h", lambda ctx, config: WidgetData(value=1.0), ctx)
    assert cache.hit_rate == pytest.approx(0.5)

    cache.clear()
    assert len(cache) == 0
    assert cache.hit_rate is None


def test_a_maxsize_below_one_is_clamped():
    assert hc.HookCache(maxsize=0).maxsize == 1


def test_peers_are_gathered_from_the_canvas(ctx):
    data = {"a": WidgetData(value=1.0), "b": None, "c": WidgetData(value=3.0)}
    peers = hc.peers_of(None, data)

    assert set(peers) == {"a", "c"}
    assert hc.with_peers(ctx, peers).peer("a").value == 1.0


def test_the_review_widget_appears_when_only_queued_rows_remain():
    store = Store(doc=StoreDocument(transactions=[Transaction(
        id="t_low", date=date(2026, 10, 3), amount=-10.0, description="MYSTERY",
        account="a_everyday", category="Housing", category_source="llm",
        category_confidence=0.4, needs_review=True)]),
        settings=Settings(), data_dir=None)
    review.queue(store, store.view().transaction("t_low"))
    context = HookContext(store=store.view(), lens="month", start=OCTOBER[0],
                          end=OCTOBER[1], label="October 2026", today=TODAY)

    data = library.uncategorised_review(context, {})

    assert data is not None
    assert data.value == 1
    assert data.extra["queued"] == 1
    assert "waiting for review" in data.note


def _queued_store() -> Store:
    store = Store(doc=StoreDocument(transactions=[Transaction(
        id="t_low", date=date(2026, 10, 3), amount=-10.0, description="MYSTERY",
        merchant="Mystery Co", account="a_everyday", category="Housing",
        category_source="llm", category_confidence=0.4, needs_review=True)]),
        settings=Settings(), data_dir=None)
    review.queue(store, store.view().transaction("t_low"), reason="low_confidence",
                 options=["Groceries", "Housing"], suggested_category="Housing",
                 suggested_confidence=0.4)
    return store


def _context(store: Store) -> HookContext:
    return HookContext(store=store.view(), lens="month", start=OCTOBER[0],
                       end=OCTOBER[1], label="October 2026", today=TODAY)


def test_the_pending_categorisation_tile_shows_the_queue():
    store = _queued_store()

    data = library.pending_categorisation(_context(store), {})

    assert data is not None
    assert data.value == 1
    assert data.rows[0].label == "Mystery Co"
    assert "Housing" in data.rows[0].detail
    assert data.rows[0].reference["kind"] == "review"
    assert data.extra["suggested"] == 1
    assert data.extra["reasons"] == {"low_confidence": 1}


def test_pending_categorisation_is_absent_when_the_queue_is_empty():
    store = Store(doc=StoreDocument(), settings=Settings(), data_dir=None)

    assert library.pending_categorisation(_context(store), {}) is None


def test_the_chat_tile_is_present_before_the_first_message():
    store = Store(doc=StoreDocument(), settings=Settings(), data_dir=None)

    data = library.ai_chat(_context(store), {})

    assert data.is_empty is False
    assert data.rows == []
    assert "ask" in data.note
    assert data.extra["messages"] == 0


def test_the_chat_tile_previews_the_last_exchange_as_markdown():
    store = Store(doc=StoreDocument(messages=[
        ChatMessage(id="m1", role="user", content="How much did I spend?"),
        ChatMessage(id="m2", role="assistant",
                    content="**$42.00** on groceries.\n\n- Coles"),
    ]), settings=Settings(), data_dir=None)

    data = library.ai_chat(_context(store), {})

    assert [row.label for row in data.rows] == ["You", "Assistant"]
    assert data.rows[-1].detail == "**$42.00** on groceries. - Coles"
    assert data.rows[-1].reference["kind"] == "chat"
    assert data.extra["messages"] == 2


def test_alerts_count_reviews_and_only_recent_import_failures():
    store = _queued_store()
    store.doc.imports.extend([
        ImportRecord(id="im_old", filename="old.pdf", status="error",
                     error="unreadable", imported_at=datetime(2026, 9, 1, 9, 0)),
        ImportRecord(id="im_new", filename="new.pdf", status="error",
                     error="bad row", imported_at=datetime(2026, 10, 5, 9, 0)),
    ])

    data = library.alerts(_context(store), {})

    assert data is not None
    assert data.value == 2
    assert data.extra == {"reviews": 1, "import_errors": 1}
    assert {row.reference["kind"] for row in data.rows} == {"review", "import"}
    assert "old.pdf" not in [row.label for row in data.rows]


def test_alerts_are_absent_when_nothing_needs_attention():
    store = Store(doc=StoreDocument(), settings=Settings(), data_dir=None)

    assert library.alerts(_context(store), {}) is None


def test_the_notepad_lists_tabs_in_order():
    store = Store(doc=StoreDocument(notes=[
        Note(id="n_2", title="Second", body="later", order=1),
        Note(id="n_1", title="First", body="**first**", order=0),
    ]), settings=Settings(), data_dir=None)

    data = library.notepad(_context(store), {})

    assert [row.label for row in data.rows] == ["First", "Second"]
    assert data.rows[0].detail == "**first**"
    assert data.rows[0].reference == {"kind": "note", "id": "n_1"}
    assert data.extra["tabs"] == 2


def test_an_empty_notepad_is_a_considered_empty_state():
    store = Store(doc=StoreDocument(), settings=Settings(), data_dir=None)

    data = library.notepad(_context(store), {})

    assert data.is_empty is False
    assert data.rows == []
    assert data.note == "0 tabs"


def test_accounts_overview_lists_each_balance_and_links_to_it():
    store = Store(doc=StoreDocument(
        accounts=[
            Account(id="a_1", name="Everyday", kind="transaction", balance=100.0,
                    currency="AUD", masked="****1234"),
            Account(id="a_2", name="Savings", kind="savings", balance=500.0,
                    currency="AUD"),
        ],
        transactions=[Transaction(id="t1", date=date(2026, 10, 1), amount=-10.0,
                                  description="COLES", account="a_1")],
    ), settings=Settings(), data_dir=None)

    data = library.accounts_overview(_context(store), {})

    assert data.value == 600.0
    assert [row.label for row in data.rows] == ["Everyday", "Savings"]
    assert data.rows[0].reference == {"kind": "account", "id": "a_1", "currency": "AUD",
                                      "foreign": False}
    assert "****1234" in data.rows[0].detail
    assert data.extra["accounts"] == 2


def test_top_merchants_links_to_the_merchant():
    store = Store(doc=StoreDocument(transactions=[
        Transaction(id="t1", date=date(2026, 10, 1), amount=-10.0,
                    description="COLES 1234", merchant="Coles", account="a_1"),
        Transaction(id="t2", date=date(2026, 10, 2), amount=-5.0,
                    description="COLES 5678", merchant="Coles", account="a_1"),
    ]), settings=Settings(), data_dir=None)

    data = library.top_merchants(_context(store), {})

    assert data.rows[0].label == "Coles"
    assert data.rows[0].value == 15.0
    assert data.rows[0].reference == {"kind": "merchant", "merchant": "COLES"}


def test_recent_transactions_are_newest_first_and_link_to_the_row():
    store = Store(doc=StoreDocument(
        accounts=[Account(id="a_1", name="Everyday", currency="AUD")],
        transactions=[
            Transaction(id="t1", date=date(2026, 10, 1), amount=-10.0,
                        description="COLES", account="a_1", category="Groceries"),
            Transaction(id="t2", date=date(2026, 10, 3), amount=-20.0,
                        description="DINNER", account="a_1"),
        ]), settings=Settings(), data_dir=None)

    data = library.transactions_recent(_context(store), {})

    assert [row.reference["id"] for row in data.rows] == ["t2", "t1"]
    assert data.rows[0].reference["kind"] == "transaction"
    assert data.value == 2


def test_import_history_names_failures():
    store = Store(doc=StoreDocument(imports=[
        ImportRecord(id="im_1", filename="ok.csv", source_type="csv",
                     status="ok", rows_new=3,
                     imported_at=datetime(2026, 10, 1, 9, 0)),
        ImportRecord(id="im_2", filename="bad.pdf", source_type="pdf",
                     status="error", error="unreadable",
                     imported_at=datetime(2026, 10, 2, 9, 0)),
    ]), settings=Settings(), data_dir=None)

    data = library.import_history(_context(store), {})

    assert [row.label for row in data.rows] == ["bad.pdf", "ok.csv"]
    assert data.rows[0].reference == {"kind": "import", "id": "im_2"}
    assert data.extra["failures"] == 1
    assert "1 failed" in data.note


def test_rules_overview_lists_active_rules_and_hits():
    store = Store(doc=StoreDocument(rules=[
        Rule(id="r_1", name="Coles", match="COLES", category="Groceries",
             priority=10, hit_count=4),
        Rule(id="r_2", name="Old", match="X", category="Shopping", priority=5,
             active=False),
    ]), settings=Settings(), data_dir=None)

    data = library.rules_overview(_context(store), {})

    assert data.value == 1
    assert [row.label for row in data.rows] == ["Coles", "Old"]
    assert data.rows[0].reference == {"kind": "rule", "id": "r_1"}
    assert "4 hits" in data.rows[0].detail
    assert "off" in data.rows[1].detail


def test_spent_and_gained_follow_the_tile_period():
    store = Store(doc=StoreDocument(transactions=[
        Transaction(id="t1", date=date(2026, 10, 1), amount=-100.0,
                    description="OCT", account="a_1", category="Groceries"),
        Transaction(id="t2", date=date(2026, 9, 15), amount=-50.0,
                    description="SEP", account="a_1", category="Dining & Takeaway"),
        Transaction(id="t3", date=date(2026, 9, 20), amount=200.0,
                    description="SEP INCOME", account="a_1", category="Income"),
        Transaction(id="t4", date=date(2026, 10, 2), amount=300.0,
                    description="OCT INCOME", account="a_1", category="Income"),
    ]), settings=Settings(), data_dir=None)
    context = _context(store)

    october = library.spent(context, {})
    september = library.spent(context, {"period": "month", "anchor": "2026-09-15"})
    gained_october = library.gained(context, {})
    gained_september = library.gained(context, {"start": "2026-09-01",
                                                "end": "2026-09-30"})

    assert october.value == 100.0 and october.extra["period"] == \
        ["2026-10-01", "2026-10-31"]
    assert september.value == 50.0
    assert gained_october.value == 300.0
    assert gained_september.value == 200.0


def test_upcoming_expenses_lists_the_next_days():
    store = Store(doc=StoreDocument(items=[
        Item(id="d_rent", name="Rent", type=EXPENSE, amount=520.0,
             start=date(2026, 10, 1),
             recurrence={"rrule": "FREQ=MONTHLY;BYMONTHDAY=1"}),
    ]), settings=Settings(), data_dir=None)

    data = library.upcoming_expenses(_context(store), {"days": 30})

    assert data.value == 520.0
    assert data.rows[0].label == "Rent"
    assert data.rows[0].reference["kind"] == "item"


def test_ai_insight_finds_a_mover_and_a_new_merchant():
    store = Store(doc=StoreDocument(transactions=[
        Transaction(id="t1", date=date(2026, 10, 1), amount=-100.0,
                    description="COLES", merchant="Coles", account="a_1",
                    category="Groceries"),
        Transaction(id="t2", date=date(2026, 9, 1), amount=-10.0,
                    description="CAFE", merchant="Cafe", account="a_1",
                    category="Dining & Takeaway"),
    ]), settings=Settings(), data_dir=None)

    data = library.ai_insight(_context(store), {})

    labels = [row.label for row in data.rows]
    assert "Groceries" in labels
    assert "Coles" in labels
    assert data.extra["facts"] >= 2


def test_ai_anomalies_flags_a_duplicate_charge():
    store = Store(doc=StoreDocument(transactions=[
        Transaction(id="t1", date=date(2026, 10, 1), amount=-20.0,
                    description="COLES", merchant="Coles", account="a_1"),
        Transaction(id="t2", date=date(2026, 10, 1), amount=-20.0,
                    description="COLES", merchant="Coles", account="a_1"),
    ]), settings=Settings(), data_dir=None)

    data = library.ai_anomalies(_context(store), {})

    assert data.value == 1
    assert data.rows[0].reference["kind"] == "transaction"
    assert "appears 2 times" in data.rows[0].detail


def test_ai_goal_coach_lists_each_goal_and_its_projection():
    store = Store(doc=StoreDocument(goals=[
        Goal(id="g_1", name="Trip", target=1000.0, saved=100.0),
    ]), settings=Settings(), data_dir=None)

    data = library.ai_goal_coach(_context(store), {})

    assert data.rows[0].label == "Trip"
    assert data.rows[0].reference == {"kind": "goal", "id": "g_1"}
    assert data.value == 1.0


def test_ai_renewal_advisor_lists_the_next_two_months():
    store = Store(doc=StoreDocument(items=[
        Item(id="d_rent", name="Rent", type=EXPENSE, amount=520.0,
             start=date(2026, 10, 1), category="Housing",
             recurrence={"rrule": "FREQ=MONTHLY;BYMONTHDAY=1"}),
    ]), settings=Settings(), data_dir=None)

    data = library.ai_renewal_advisor(_context(store), {})

    assert [row.label for row in data.rows] == ["Rent", "Rent"]
    assert data.value == 1040.0
    assert data.rows[0].reference["kind"] == "item"


def test_ai_canvas_answers_from_the_tiles_on_it():
    store = Store(doc=StoreDocument(), settings=Settings(), data_dir=None)
    context = replace(_context(store), peers={"tile_a": WidgetData(value=1.0)})

    data = library.ai_canvas(context, {})

    assert data.value == 1.0
    assert data.rows[0].reference["kind"] == "chat"
    assert "1 tile in view" in data.note


def test_ai_tile_builder_lists_custom_tiles():
    store = Store(doc=StoreDocument(custom_tiles=[
        CustomTile(id="ct_1", title="My metric", kind="metric",
                   sql="SELECT 1 AS n"),
    ]), settings=Settings(), data_dir=None)

    data = library.ai_tile_builder(_context(store), {})

    assert data.value == 1.0
    assert data.rows[0].label == "My metric"
    assert data.rows[0].reference == {"kind": "tile", "id": "ct_1"}


def test_the_merged_tiles_declare_their_views():
    from finance_tool.hooks import views

    assert views.views_for("hero_pl") == (
        ("net", "Net"), ("in_out", "In / Out"), ("trend", "Trend"))
    assert views.default_view("savings_goals") == "bars"
    assert views.labels_for("people_roster") == {"rollup": "Rollup",
                                                 "roster": "Roster"}
    assert views.views_for("consumables")[1] == ("grid", "Grid")
    assert views.views_for("notepad") == ()
    for hook_id in views.MERGED_VIEWS:
        assert library.get_hook(hook_id) is not None


def test_the_merged_hooks_have_one_survivor_each():
    assert library.get_hook("goal_projection") is None
    assert library.get_hook("savings_goals") is not None
    assert library.get_hook("owed_to_you") is None
    assert library.get_hook("people_roster") is not None
    assert library.get_hook("cost_per_use") is None
    assert library.get_hook("consumables") is not None


def test_the_bills_calendar_groups_bills_by_due_date():
    store = Store(doc=StoreDocument(items=[
        Item(id="d_rent", name="Rent", type=EXPENSE, amount=520.0,
             start=date(2026, 10, 1), category="Housing",
             recurrence={"rrule": "FREQ=MONTHLY;BYMONTHDAY=1"}),
    ]), settings=Settings(), data_dir=None)

    data = library.bills_calendar(_context(store), {})

    assert data.value == 520.0
    assert data.extra["count"] == 1
    assert data.extra["days"][0]["date"] == "2026-10-01"
    assert data.extra["days"][0]["bills"][0]["name"] == "Rent"
    assert data.note == "1 bill"


def test_an_empty_bills_calendar_is_a_considered_state():
    store = Store(doc=StoreDocument(), settings=Settings(), data_dir=None)

    data = library.bills_calendar(_context(store), {})

    assert data.value == 0.0
    assert data.extra["days"] == []
    assert data.note == "no bills this month"


def test_the_text_tile_returns_its_config_text():
    store = Store(doc=StoreDocument(), settings=Settings(), data_dir=None)

    data = library.text_tile(_context(store), {"text": "**Rent** is due on the 1st."})

    assert data.extra["text"] == "**Rent** is due on the 1st."
    assert data.extra["editable"] is True
    assert data.is_empty is False


def test_an_empty_text_tile_is_a_considered_empty_state():
    store = Store(doc=StoreDocument(), settings=Settings(), data_dir=None)

    data = library.text_tile(_context(store), {})

    assert data.extra["text"] == ""
    assert data.is_empty is False        # the tile stays, with its placeholder


def test_the_audit_tile_shows_newest_first():
    store = Store(doc=StoreDocument(audit=[
        AuditEntry(id="au_1", at=datetime(2026, 10, 1, 9, 0), actor="ai",
                   action="set_category", target="t1"),
        AuditEntry(id="au_2", at=datetime(2026, 10, 2, 9, 0), actor="mcp",
                   action="create_note", target="n1"),
    ]), settings=Settings(), data_dir=None)

    data = library.audit_log(_context(store), {})

    assert [row.label for row in data.rows] == ["create_note", "set_category"]
    assert data.rows[0].detail == "mcp · n1"
    assert data.rows[0].reference["kind"] == "audit"
    assert data.extra["entries"] == 2


def test_the_hero_falls_back_to_actual_net_when_there_is_no_plan(store):
    store.doc.items.clear()
    view = store.view()
    context = HookContext(store=view, lens="month", start=OCTOBER[0], end=OCTOBER[1],
                          label="October 2026", today=TODAY)
    actual = led.actual_totals(view, OCTOBER)

    data = library.hero_pl(context, {})

    assert data.value == pytest.approx(actual.net)
    assert data.extra["basis"] == "actual"
    assert data.extra["income"] == pytest.approx(actual.income)
    assert data.extra["expenses"] == pytest.approx(actual.expenses)


def test_the_hero_labels_a_real_plan_as_the_plan_basis(ctx):
    data = library.hero_pl(ctx, {})

    assert data.extra["basis"] == "plan"
