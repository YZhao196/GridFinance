"""The catalogue's data hooks (§29).

One function per widget, each a thin reading of the engine. That thinness is the point:
if a figure here needed arithmetic of its own, the arithmetic would belong in the engine
where it can be tested without a display (§6).

Hooks are registered by id and looked up in code at build time. There is no plugins
directory and no ``importlib`` (§28) — a figure the catalogue does not ship is a function
someone adds to this file, not a script loaded against a live ledger.
"""

from __future__ import annotations

import statistics
from datetime import date, datetime, timedelta
from typing import Any, TypeVar

from finance_tool.engine import analytics as an
from finance_tool.engine import audit as auditlog
from finance_tool.engine import categorise as cat
from finance_tool.engine import detect as det
from finance_tool.engine import goals as gl
from finance_tool.engine import ledger as led
from finance_tool.engine import periods as per
from finance_tool.engine.recurrence import monthly_equiv
from finance_tool.engine import review as rev
from finance_tool.engine import shared as shr
from finance_tool.engine import tracker as trk
from finance_tool.hooks import scope as tile_scope
from finance_tool.hooks.types import Hook, HookContext, Row, WidgetData, widget_data
from finance_tool.store.documents import expiring
from finance_tool.words import plural

HOOKS: dict[str, Hook] = {}

H = TypeVar("H", bound=Hook)


def hook(hook_id: str) -> Any:
    def register(function: H) -> H:
        HOOKS[hook_id] = function
        return function

    return register


def get_hook(hook_id: str) -> Hook | None:
    return HOOKS.get(hook_id)


def hook_ids() -> list[str]:
    return sorted(HOOKS)


def _totals_summary(ctx: HookContext) -> an.PeriodSummary:
    return an.period_summary(ctx.store, ctx.span, lens=ctx.lens)


def _ledger_rows(ctx: HookContext, kind: str) -> list[Row]:
    rows: list[Row] = []
    for occ in led.ledger_rows(ctx.store, ctx.span, kind=kind, include_cancelled=True):
        rows.append(Row(
            label=occ.name,
            value=occ.signed_amount,
            detail=occ.due.isoformat(),
            sign=-1 if occ.cancelled else (0 if occ.paid else None),
            tags=occ.tags,
            reference={"kind": "item", "id": occ.item_id, "date": occ.date,
                       "paid": occ.paid, "cancelled": occ.cancelled,
                       "subscription": occ.subscription, "priority": occ.priority},
        ))
    return rows


# ----------------------------------------------------------------------- glance


@hook("hero_pl")
def hero_pl(ctx: HookContext, config: dict) -> WidgetData | None:
    """The loudest figure: the period's net, with the change that produced it.

    The plan is the primary figure when one exists. A store with transactions but no
    plan yet would otherwise show a contradictory $0 net beside real account flows, so
    the reconciled actual net is used until the first plan item is added.
    """
    summary = _totals_summary(ctx)
    if summary.plan.count == 0 and not summary.has_actual:
        return None
    use_actual = summary.plan.count == 0 and summary.has_actual
    totals = summary.actual if use_actual else summary.plan
    delta = summary.actual_delta.net if use_actual else summary.plan_delta.net
    window = summary.window
    points = window.points if window is not None else []
    series = [(point.date, point.actual.net if use_actual else point.plan_net)
              for point in points[-5:]]
    # Per-account actual net for the period, for the tile's account column.
    by_account: dict[str, float] = {}
    for txn in ctx.store.transactions:
        if txn.date is not None and ctx.start <= txn.date <= ctx.end:
            by_account[txn.account] = by_account.get(txn.account, 0.0) + txn.amount
    accounts = [{"id": key, "name": (ctx.store.account(key).name if ctx.store.account(key) else key),
                 "net": round(value, 2)}
                for key, value in sorted(by_account.items(), key=lambda kv: -abs(kv[1]))]
    return widget_data(
        totals.net,
        delta=delta,
        series=series or None,
        note=summary.label,
        income=totals.income,
        expenses=totals.expenses,
        actual_net=summary.actual_net,
        savings_rate=totals.savings_rate,
        basis="actual" if use_actual else "plan",
        accounts=accounts,
    )


@hook("period_summary")
def period_summary(ctx: HookContext, config: dict) -> WidgetData | None:
    """In / Out / Net for the span, each with its change against the previous span."""
    summary = _totals_summary(ctx)
    if summary.plan.count == 0 and not summary.has_actual:
        return None
    return widget_data(
        summary.net,
        delta=summary.plan_delta.net,
        note=summary.label,
        income=summary.plan.income,
        expenses=summary.plan.expenses,
        net=summary.net,
        actual_income=summary.actual.income,
        actual_expenses=summary.actual.expenses,
        prev_income=summary.prev_plan.income,
        prev_expenses=summary.prev_plan.expenses,
        prev_net=summary.prev_plan.net,
        prev_label=per.label_for(ctx.lens, per.previous_range(ctx.lens, ctx.span)),
        start=ctx.start.isoformat(), end=ctx.end.isoformat(),
    )


@hook("spending_calendar")
def spending_calendar(ctx: HookContext, config: dict) -> WidgetData | None:
    """A month of daily spend, with the plan's bills marked on their day."""
    daily = an.daily_spend(ctx.store, ctx.span)
    if not any(amount for _, amount in daily):
        return None
    peak = max((amount for _, amount in daily), default=0.0) or 1.0
    bills: dict[str, list[dict[str, Any]]] = {}
    for occ in led.bills_in_range(ctx.store, ctx.start, ctx.end, include_paid=True):
        bills.setdefault(occ.date.isoformat(), []).append({
            "name": occ.name, "amount": occ.amount, "paid": occ.paid,
            "item_id": occ.item_id, "occurrence": occ.date.isoformat(),
        })
    days = [{"date": day.isoformat(), "total": round(amount, 2),
             "bills": bills.get(day.isoformat(), [])}
            for day, amount in daily]
    return widget_data(
        sum(amount for _, amount in daily),
        note=ctx.label,
        month=[ctx.start.year, ctx.start.month],
        days=days,
        peak=peak,
    )


@hook("incoming_ledger")
def incoming_ledger(ctx: HookContext, config: dict) -> WidgetData | None:
    """The period's income, with a row for each occurrence.

    The total comes from the engine rather than from the rows, because the rows include
    cancelled occurrences — struck through, so the user can see what they cancelled —
    and a cancelled occurrence "doesn't happen" (§9). Summing the rows would quietly add
    back money the plan says is not coming.
    """
    rows = _ledger_rows(ctx, "income")
    if not rows:
        return None
    total = led.plan_totals(ctx.store, ctx.span).income
    return widget_data(total, rows=rows, income=total)


@hook("outgoing_ledger")
def outgoing_ledger(ctx: HookContext, config: dict) -> WidgetData | None:
    rows = _ledger_rows(ctx, "expense")
    if not rows:
        return None
    total = led.plan_totals(ctx.store, ctx.span).expenses
    return widget_data(total, rows=rows, expenses=total)


@hook("weekly_pl")
def weekly_pl(ctx: HookContext, config: dict) -> WidgetData | None:
    weeks = per.week_ranges(*ctx.span)
    if len(weeks) < 2:
        return None
    bars: list[dict[str, Any]] = []
    nets: list[tuple[date, float]] = []
    for index, span in enumerate(weeks):
        totals = led.plan_totals(ctx.store, span)
        bars.append({"index": index, "label": per.label_for(per.WEEK, span),
                     "start": span[0], "income": totals.income, "expenses": totals.expenses,
                     "net": totals.net, "is_current": per.contains(span, ctx.today)})
        nets.append((span[0], totals.net))
    if not any(bar["income"] or bar["expenses"] for bar in bars):
        return None
    return widget_data(sum(b["net"] for b in bars), series=nets, weeks=bars)


@hook("due_soon")
def due_soon(ctx: HookContext, config: dict) -> WidgetData | None:
    soon_days = int(config.get("days", 7))
    overdue = led.overdue_bills(ctx.store, ctx.today, lookback_days=90)
    upcoming = led.due_soon_bills(ctx.store, ctx.today, days=soon_days)
    if not overdue and not upcoming:
        return None

    rows = [
        Row(label=occ.name, value=occ.signed_amount, detail=f"overdue · {occ.due:%d %b}",
            target={"kind": "item", "id": occ.item_id},
            reference={"kind": "item", "id": occ.item_id, "date": occ.date,
                       "due": occ.due, "overdue": True, "paid": occ.paid})
        for occ in overdue[:6]
    ]
    rows += [
        Row(label=occ.name, value=occ.signed_amount, detail=f"due {occ.due:%d %b}",
            target={"kind": "item", "id": occ.item_id},
            reference={"kind": "item", "id": occ.item_id, "date": occ.date,
                       "due": occ.due, "overdue": False, "paid": occ.paid})
        for occ in upcoming[:6]
    ]
    return widget_data(
        -sum(occ.amount for occ in overdue),
        rows=rows,
        note=f"{len(overdue)} overdue · {len(upcoming)} due in {plural(soon_days, 'day')}",
        overdue_count=len(overdue),
        overdue_amount=sum(occ.amount for occ in overdue),
        due_soon_count=len(upcoming),
        due_soon_amount=sum(occ.amount for occ in upcoming),
        next_due=upcoming[0].date if upcoming else (overdue[0].date if overdue else None),
    )


@hook("savings_goals")
def savings_goals(ctx: HookContext, config: dict) -> WidgetData | None:
    projections = gl.goal_projections(ctx.store, ctx.today)
    if not projections:
        return None
    rows = [
        Row(label=p.name, value=p.saved,
            detail=_goal_detail(p),
            reference={"kind": "goal", "id": p.goal_id, "progress": p.progress,
                       "target": p.target, "monthly": p.monthly, "months": p.months,
                       "eta": p.eta, "complete": p.complete, "on_track": p.on_track})
        for p in projections
    ]
    total_target = sum(p.target for p in projections)
    return widget_data(
        sum(p.saved for p in projections),
        rows=rows,
        note=f"{sum(1 for p in projections if p.complete)} of {len(projections)} complete",
        progress=(sum(p.saved for p in projections) / total_target) if total_target else 0.0,
        target=total_target,
    )


def _goal_detail(projection) -> str:
    """ "1,500 of 6,000 · Oct 2027" — the amount first, because that is the figure."""
    saved = f"{projection.saved:,.0f} of {projection.target:,.0f}"
    if projection.complete:
        return f"{saved} · complete"
    if projection.eta is not None:
        return f"{saved} · {projection.eta:%b %Y}"
    if projection.beyond_horizon:
        return f"{saved} · {gl.TOO_FAR}"
    if projection.months:
        return f"{saved} · {plural(projection.months, 'month')} needed"
    return f"{saved} · not on track"


@hook("cost_summary")
def cost_summary(ctx: HookContext, config: dict) -> WidgetData | None:
    subs = led.subscription_totals(ctx.store, when=ctx.today)
    owed = shr.owed_summary(ctx.store, shr.default_span(ctx.store, ctx.today))
    if subs.count == 0 and owed.is_empty:
        return None
    return widget_data(
        subs.monthly,
        note=plural(subs.count, "subscription"),
        count=subs.count,
        yearly=subs.yearly,
        owed=owed.total,
        owed_people=owed.count,
        rows=[Row(label=item.name, value=-monthly_equiv(item), detail="monthly")
              for item in subs.items[:6]],
    )


@hook("bills_calendar")
def bills_calendar(ctx: HookContext, config: dict) -> WidgetData:
    """Bills due by day: the month's calendar, with no spending heatmap."""
    window = _calendar_span(ctx, config)
    by_day: dict[date, list] = {}
    for occurrence in led.bills_due_in_range(ctx.store, *window, include_paid=True):
        by_day.setdefault(occurrence.due, []).append(occurrence)
    days = []
    for when in sorted(by_day):
        bills = by_day[when]
        days.append({
            "date": when.isoformat(),
            "total": sum(bill.amount for bill in bills),
            "bills": [{
                "name": bill.name,
                "amount": bill.amount,
                "paid": bill.paid,
                "item_id": bill.item_id,
                "occurrence": bill.date.isoformat(),
                "category": getattr(bill.definition, "category", ""),
            } for bill in bills],
        })
    count = sum(len(day["bills"]) for day in days)
    return widget_data(
        sum(day["total"] for day in days),
        sign=-1,
        days=days,
        count=count,
        peak=max((day["total"] for day in days), default=0.0),
        month=(window[0].year, window[0].month),
        span=window,
        note=("1 bill" if count == 1 else f"{count} bills")
        if count else "no bills this month",
    )


def _calendar_span(ctx: HookContext, config: dict) -> tuple[date, date]:
    """The month containing the anchor's period — a calendar needs a whole month."""
    return per.range_for_lens(per.MONTH, ctx.start)


@hook("subscription_list")
def subscription_list(ctx: HookContext, config: dict) -> WidgetData | None:
    span = per.range_for_lens(ctx.lens, ctx.start)
    rows = shr.share_rows(ctx.store, *span)
    if not rows:
        return None
    return widget_data(
        sum(row.outstanding for row in rows),
        rows=[
            Row(label=row.occurrence.name,
                value=-row.occurrence.amount,
                detail=("settled" if row.settled else
                        f"{len(row.unpaid)} waiting · {row.outstanding:,.2f}"),
                reference={"kind": "item", "id": row.occurrence.item_id,
                           "date": row.occurrence.date, "unpaid": list(row.unpaid),
                           "outstanding": row.outstanding, "shares": dict(row.shares)})
            for row in rows
        ],
        note=plural(len(rows), "shared occurrence"),
    )


@hook("uncategorised_review")
def uncategorised_review(ctx: HookContext, config: dict) -> WidgetData | None:
    count = len(cat.uncategorised(list(ctx.store.transactions)))
    queued = rev.open_count(ctx.store)
    if count == 0 and queued == 0:
        return None
    suggestions = cat.suggest_rules(ctx.store, min_occurrences=2, limit=6)
    rows = [
        Row(label=suggestion.label, value=-suggestion.total,
            detail=plural(suggestion.occurrences, "transaction"),
            reference={"kind": "suggestion", "merchant": suggestion.merchant,
                       "category": suggestion.category, "tags": list(suggestion.tags),
                       "ids": list(suggestion.transaction_ids)})
        for suggestion in suggestions
    ]
    coverage = led.budget_coverage(ctx.store, ctx.span)
    return widget_data(
        count if count else queued,
        rows=rows,
        note=(cat.suggestions_summary(ctx.store) if count
              else f"{queued} waiting for review"),
        coverage=coverage.by_count,
        coverage_by_value=coverage.by_value,
        queued=queued,
    )


_REVIEW_REASONS = {
    "low_confidence": "AI is unsure",
    "no_ai": "no AI key",
    "ai_error": "AI error",
    "unknown": "no suggestion",
}


@hook("pending_categorisation")
def pending_categorisation(ctx: HookContext, config: dict) -> WidgetData | None:
    """Rows the classifier could not settle — the queue, not the uncategorised total."""
    items = rev.open_items(ctx.store)
    if not items:
        return None
    by_id = {txn.id: txn for txn in ctx.store.transactions}
    rows = []
    for item in items[:6]:
        txn = by_id.get(item.transaction_id)
        if txn is None:
            continue
        if item.suggested_category:
            detail = f"AI suggests {item.suggested_category}"
            if item.suggested_confidence is not None:
                detail += f" · {item.suggested_confidence:.0%}"
        else:
            detail = _REVIEW_REASONS.get(item.reason, item.reason)
        rows.append(Row(
            label=txn.merchant or txn.description,
            value=txn.amount,
            detail=detail,
            reference={"kind": "review", "id": item.id,
                       "transaction_id": txn.id, "reason": item.reason},
        ))
    reasons: dict[str, int] = {}
    for item in items:
        reasons[item.reason] = reasons.get(item.reason, 0) + 1
    return widget_data(
        len(items),
        rows=rows,
        note=f"{len(items)} waiting for a category",
        reasons=reasons,
        suggested=sum(1 for item in items if item.suggested_category),
    )


@hook("renewal_timeline")
def renewal_timeline(ctx: HookContext, config: dict) -> WidgetData | None:
    horizon_days = int(config.get("days", 60))
    renewals = det.upcoming_renewals(
        ctx.store, ctx.today, days=horizon_days,
        subscriptions_only=bool(config.get("subscriptions_only", False)))
    if not renewals:
        return None
    return widget_data(
        len(renewals),
        renewals=[{"date": occ.due, "occurrence": occ.date, "name": occ.name, "amount": occ.amount,
                   "subscription": occ.subscription, "item_id": occ.item_id}
                  for occ in renewals],
        note=f"next {plural(horizon_days, 'day')}",
        days=horizon_days,
        total=sum(occ.amount for occ in renewals),
    )


@hook("untracked_charges")
def untracked_charges(ctx: HookContext, config: dict) -> WidgetData | None:
    found = det.untracked_spend(ctx.store, today=ctx.today)
    if found.is_empty:
        return None
    return widget_data(
        found.monthly_total,
        rows=[
            Row(label=charge.suggested_name, value=-charge.monthly_estimate,
                detail=f"{charge.occurrences}× · about {charge.average_amount:,.2f}",
                reference={"kind": "charge", "merchant": charge.merchant,
                           "average": charge.average_amount,
                           "interval_days": charge.interval_days,
                           "ids": list(charge.transaction_ids)})
            for charge in found.charges[:6]
        ],
        note=f"{plural(found.count, 'recurring charge')} not in the ledger",
        yearly=found.yearly_total,
    )


@hook("people_roster")
def people_roster(ctx: HookContext, config: dict) -> WidgetData | None:
    span = shr.default_span(ctx.store, ctx.today)
    roster = shr.people_roster(ctx.store, span)
    if not roster:
        return None
    return widget_data(
        sum(b.outstanding for b in roster),
        rows=[
            Row(label=balance.person.name, value=balance.outstanding,
                detail=(f"{balance.settled:,.2f} settled of {balance.owed:,.2f}"
                        if balance.settled else plural(balance.occurrences, "occurrence")),
                reference={"kind": "person", "id": balance.person.id,
                           "owed": balance.owed, "settled": balance.settled,
                           "oldest": balance.oldest})
            for balance in roster
        ],
        note=f"{len(roster)} people",
    )


@hook("consumables")
def consumables(ctx: HookContext, config: dict) -> WidgetData | None:
    items = list(ctx.store.tracker)
    if not items:
        return None
    costs = trk.tracker_costs(items, ctx.today)
    annual = trk.tracker_annualised_spend(items, ctx.today)
    rows = []
    for cost in costs:
        detail = (f"{plural(cost.quantity, 'use')} · {cost.per_use:,.2f} each"
                  if cost.quantity else f"{cost.per_use:,.2f} each")
        if cost.per_year:
            detail += f" · {cost.per_year:,.0f}/year"
        rows.append(Row(label=cost.name, value=-cost.total, detail=detail,
                        reference={"kind": "consumable", "id": cost.item_id,
                                   "per_use": cost.per_use, "per_day": cost.per_day,
                                   "per_year": cost.per_year,
                                   "purchased_on": cost.purchased_on}))
    return widget_data(
        trk.tracker_total_spend(items),
        rows=rows,
        note=f"{len(items)} tracked · {annual:,.0f}/year",
        per_year=annual,
    )


@hook("predicted_income")
def predicted_income(ctx: HookContext, config: dict) -> WidgetData | None:
    ahead = int(config.get("periods", 1))
    span = per.step_lens(ctx.lens, ctx.start, ahead)
    projection = led.predicted_income(ctx.store, span)
    if projection.is_empty:
        return None
    return widget_data(
        projection.totals.income,
        rows=[Row(label=occ.name, value=occ.amount, detail=occ.date.isoformat(),
                  reference={"kind": "item", "id": occ.item_id, "date": occ.date})
              for occ in projection.sources],
        note=per.label_for(ctx.lens, span),
    )


@hook("net_worth")
def net_worth(ctx: HookContext, config: dict) -> WidgetData | None:
    series = an.net_worth_series(ctx.store, today=ctx.today)
    if not series.points and series.current == 0:
        return None
    return widget_data(
        series.current,
        delta=series.change,
        series=series.points if series.has_series else None,
        note=(f"including {', '.join(series.foreign)}" if series.foreign
              else f"in {ctx.store.currency}"),
        has_series=series.has_series,
        foreign=series.foreign,
    )


@hook("budget_pace")
def budget_pace(ctx: HookContext, config: dict) -> WidgetData | None:
    rows = led.budget_vs_actual(ctx.store, ctx.span, today=ctx.today)
    rows = [row for row in rows if row.planned or row.actual]
    if not rows:
        return None
    return widget_data(
        sum(row.variance for row in rows),
        rows=[
            Row(label=row.category, value=row.variance,
                detail=(f"{row.actual:,.0f} of {row.planned:,.0f}"
                        + (" · over pace" if row.over_pace else "")),
                reference={"kind": "category", "category": row.category,
                           "planned": row.planned, "actual": row.actual,
                           "variance": row.variance, "progress": row.progress,
                           "pace": row.pace, "pace_ratio": row.pace_ratio,
                           "on_track": row.on_track, "over_pace": row.over_pace})
            for row in rows
        ],
        note=f"{sum(1 for r in rows if not r.on_track)} of {len(rows)} over",
    )


# ------------------------------------------------------------------------ depth


@hook("metric_strip")
def metric_strip(ctx: HookContext, config: dict) -> WidgetData | None:
    summary = _totals_summary(ctx)
    window = summary.window
    if window is None or window.months == 0 or window.avg_income == 0:
        return None
    return widget_data(
        window.avg_net,
        metrics=[
            {"key": "income", "label": "Avg income", "value": window.avg_income,
             "series": window.series("income"), "sign": 1},
            {"key": "expenses", "label": "Avg expenses", "value": window.avg_expenses,
             "series": window.series("expenses"), "sign": -1},
            {"key": "net", "label": "Avg P&L", "value": window.avg_net,
             "series": window.series("net"), "sign": None},
            {"key": "rate", "label": "Avg saved",
             "value": window.avg_savings_rate, "series": [], "sign": None, "unit": "share"},
        ],
        months=window.months,
        note=f"over {plural(window.months, 'month')}",
    )


@hook("record_months")
def record_months(ctx: HookContext, config: dict) -> WidgetData | None:
    count = int(config.get("months", 12))
    points = an.month_over_month(ctx.store, ctx.span, lens=per.MONTH, periods=count)
    if len(points) < 2:
        return None
    found = an.records(points)
    return widget_data(
        found.months_positive,
        records=[
            {"key": "best", "label": "Best month",
             "value": found.best.plan_net if found.best else None,
             "when": found.best.label if found.best else "", "sign": None},
            {"key": "worst", "label": "Worst month",
             "value": found.worst.plan_net if found.worst else None,
             "when": found.worst.label if found.worst else "", "sign": None},
            {"key": "positive", "label": "Months positive",
             "value": found.months_positive, "when": f"of {found.months}",
             "sign": None, "count": True},
            {"key": "growth", "label": "Income growth",
             "value": found.income_growth, "when": "first to last", "sign": None},
        ],
        note=f"{found.months_positive} of {found.months} positive",
        months=found.months,
    )


@hook("pl_trend")
def pl_trend(ctx: HookContext, config: dict) -> WidgetData | None:
    count = int(config.get("months", 12))
    points = an.month_over_month(ctx.store, ctx.span, lens=per.MONTH, periods=count)
    if len(points) < 2:
        return None
    selected = None
    peer = ctx.peer("category_donut")
    if peer is not None:
        selected = (peer.extra or {}).get("selected")
    return widget_data(
        sum(p.plan_net for p in points),
        series=[(p.date, p.plan_net) for p in points],
        labels=[p.label for p in points],
        selected=selected,
        points=[{"date": p.date, "label": p.label, "net": p.plan_net,
                 "income": p.plan.income, "expenses": p.plan.expenses} for p in points],
        note="click a month to filter",
    )


@hook("category_donut")
def category_donut(ctx: HookContext, config: dict) -> WidgetData | None:
    basis = config.get("basis", "actual")
    span = _donut_span(ctx, config)
    slices = an.spend_by_category(ctx.store, span, basis=basis)
    if not slices:
        return None
    selected = config.get("selected") or (slices[0][0] if slices else None)
    total = sum(value for _, value in slices)
    return widget_data(
        total,
        slices=[{"label": label, "value": value,
                 "share": value / total if total else 0.0}
                for label, value in slices],
        selected=selected,
        basis=basis,
        span=list(span),
        note=per.label_for(per.MONTH, span) if basis == "actual" else "recurring plan",
    )


def _donut_span(ctx: HookContext, config: dict) -> tuple[date, date]:
    months = int(config.get("months", 1))
    # A month picked on a sibling tile (the trend line) narrows this tile alone (§10).
    anchor = tile_scope._iso(config.get("anchor")) or ctx.start
    if months <= 1:
        return per.range_for_lens(per.MONTH, anchor)
    first = per.step_lens(per.MONTH, anchor, -(months - 1))[0]
    start = per.range_for_lens(per.MONTH, first)[0]
    return start, per.range_for_lens(per.MONTH, anchor)[1]


@hook("month_table")
def month_table(ctx: HookContext, config: dict) -> WidgetData | None:
    count = int(config.get("months", 12))
    points = an.month_over_month(ctx.store, ctx.span, lens=per.MONTH, periods=count)
    if not points:
        return None
    return widget_data(
        sum(p.plan_net for p in points),
        rows=[
            Row(label=p.label, value=p.plan_net,
                detail=f"{p.plan.income:,.0f} in · {p.plan.expenses:,.0f} out",
                reference={"kind": "month", "date": p.date,
                           "income": p.plan.income, "expenses": p.plan.expenses,
                           "actual_net": p.actual_net, "deviation": p.deviation})
            for p in reversed(points)
        ],
        note=plural(len(points), "month"),
    )


@hook("budget_vs_actual")
def budget_vs_actual_hook(ctx: HookContext, config: dict) -> WidgetData | None:
    rows = led.budget_vs_actual(ctx.store, ctx.span, today=ctx.today)
    if not rows:
        # A considered empty state: a budget view with no budgets says so (§29).
        return widget_data(0.0, rows=[], note="no budgets yet")
    return widget_data(
        sum(row.actual for row in rows),
        rows=[
            Row(label=row.category, value=row.planned, detail=f"{row.actual:,.2f} actual",
                reference={"kind": "category", "category": row.category,
                           "planned": row.planned, "actual": row.actual,
                           "variance": row.variance, "progress": row.progress,
                           "pace": row.pace, "on_track": row.on_track})
            for row in rows
        ],
        planned=sum(row.planned for row in rows),
        actual=sum(row.actual for row in rows),
        note=ctx.label,
    )


@hook("liquid_forecast")
def liquid_forecast(ctx: HookContext, config: dict) -> WidgetData | None:
    months = int(config.get("months", 6))
    # The opening balance is already today's, so the elapsed part of the period is in it.
    first = max(ctx.start, ctx.today + timedelta(days=1))
    span = (first, per.range_for_lens(per.MONTH, per.step_lens(
        per.MONTH, ctx.start, months - 1)[0])[1])
    band = an.forecast_band(ctx.store, span, lens=per.MONTH)
    if band.is_flat:
        return None
    return widget_data(
        band.final,
        series=[(point.date, point.balance) for point in band.points],
        points=[{"label": point.label, "date": point.date, "balance": point.balance,
                 "low": point.low, "high": point.high, "net": point.plan_net}
                for point in band.points],
        opening=band.opening,
        low=band.final_low,
        high=band.final_high,
        sigma=band.sigma,
        first_negative=band.first_negative,
        note=f"in {ctx.store.currency}",
    )


@hook("spending_composition")
def spending_composition(ctx: HookContext, config: dict) -> WidgetData | None:
    basis = config.get("basis", "actual")
    picked = bool(config.get("anchor"))
    span = _donut_span(ctx, config) if picked else ctx.span
    slices = an.spend_by_category(ctx.store, span, basis=basis)
    if not slices:
        return None
    total = sum(value for _, value in slices)
    return widget_data(
        total,
        slices=[{"label": label, "value": value,
                 "share": value / total if total else 0.0}
                for label, value in slices],
        basis=basis,
        note=per.label_for(per.MONTH if picked else ctx.lens, span),
    )


@hook("plan_vs_actual")
def plan_vs_actual(ctx: HookContext, config: dict) -> WidgetData | None:
    summary = led.plan_summary(ctx.store, ctx.span)
    if summary.plan.count == 0 and summary.actual.count == 0:
        return None
    return widget_data(
        summary.plan.net,
        rows=[
            Row(label="Income", value=summary.plan.income,
                detail=f"{summary.actual.income:,.0f} reconciled"),
            Row(label="Expenses", value=-summary.plan.expenses,
                detail=f"{summary.actual.expenses:,.0f} reconciled"),
            Row(label="Net", value=summary.plan.net,
                detail=f"{summary.actual.net:,.0f} reconciled"),
        ],
        plan_in=summary.plan.income, plan_out=summary.plan.expenses,
        actual_in=summary.actual.income, actual_out=summary.actual.expenses,
        settled=summary.settled, occurrences=summary.occurrences,
        settled_ratio=summary.settled_ratio,
        note=ctx.label,
    )


@hook("cumulative_savings")
def cumulative_savings(ctx: HookContext, config: dict) -> WidgetData | None:
    count = int(config.get("months", 12))
    points = an.month_over_month(ctx.store, ctx.span, lens=per.MONTH, periods=count)
    if len(points) < 2:
        return None
    running = 0.0
    series: list[tuple[date, float]] = []
    for point in points:
        running += point.plan_net
        series.append((point.date, running))
    if running == 0:
        return None
    return widget_data(
        running,
        series=series,
        labels=[point.label for point in points],
        note=f"over {plural(len(points), 'month')}",
    )


@hook("savings_record")
def savings_record(ctx: HookContext, config: dict) -> WidgetData | None:
    count = int(config.get("months", 12))
    points = an.month_over_month(ctx.store, ctx.span, lens=per.MONTH, periods=count)
    if not points:
        return None
    found = an.savings_record(points)
    return widget_data(
        found.total,
        records=[
            {"key": "total", "label": "Total saved", "value": found.total,
             "when": f"over {plural(found.months, 'month')}"},
            {"key": "average", "label": "Average", "value": found.average,
             "when": "per month"},
            {"key": "best", "label": "Best month", "value": found.best,
             "when": found.best_label},
            {"key": "positive", "label": "Months tracked", "value": found.months_positive,
             "when": f"of {found.months}", "count": True},
        ],
        note=f"{plural(found.months, 'month')} tracked",
        months=found.months,
    )


@hook("spend_by_tag")
def spend_by_tag(ctx: HookContext, config: dict) -> WidgetData | None:
    slices = an.spend_by_tag(ctx.store, ctx.span)
    if not slices:
        return None
    total = sum(value for _, value in slices)
    return widget_data(
        total,
        slices=[{"label": label, "value": value,
                 "share": value / total if total else 0.0}
                for label, value in slices],
        note=ctx.label,
    )


@hook("daily_spend")
def daily_spend(ctx: HookContext, config: dict) -> WidgetData | None:
    days = an.daily_spend(ctx.store, ctx.span)
    if not any(value for _, value in days):
        return None
    return widget_data(
        sum(value for _, value in days),
        series=days,
        peak=max(value for _, value in days),
        label=per.label_for(ctx.lens, ctx.span),
    )


@hook("budget_report")
def budget_report(ctx: HookContext, config: dict) -> WidgetData | None:
    rows = led.budget_vs_actual(ctx.store, ctx.span, today=ctx.today)
    if not rows:
        return widget_data(0.0, rows=[], note="no budgets yet")
    coverage = led.budget_coverage(ctx.store, ctx.span)
    return widget_data(
        sum(row.planned for row in rows),
        rows=[
            Row(label=row.category, value=row.planned,
                detail=(f"{row.actual:,.2f} actual · {row.variance:+,.2f} "
                        f"({row.progress:.0%})"),
                reference={"kind": "category", "category": row.category,
                           "planned": row.planned, "actual": row.actual,
                           "variance": row.variance, "progress": row.progress,
                           "pace": row.pace, "pace_ratio": row.pace_ratio,
                           "on_track": row.on_track, "over_pace": row.over_pace})
            for row in rows
        ],
        planned=sum(row.planned for row in rows),
        actual=sum(row.actual for row in rows),
        coverage=coverage.by_count,
        coverage_value=coverage.by_value,
        note=f"{coverage.by_count:.0%} categorised",
    )


def _preview(text: str, limit: int = 120) -> str:
    flat = " ".join((text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


@hook("ai_chat")
def ai_chat(ctx: HookContext, config: dict) -> WidgetData:
    """The chat tile's rest state: the last exchange, or an invitation to start one."""
    messages = [message for message in ctx.store.doc.messages
                if message.role in {"user", "assistant"} and message.content.strip()]
    if not messages:
        return widget_data(rows=[], note="ask about your money", messages=0)
    return widget_data(
        rows=[
            Row(label="You" if message.role == "user" else "Assistant",
                value=None,
                detail=_preview(message.content),
                reference={"kind": "chat", "id": message.id})
            for message in messages[-4:]
        ],
        note="ask about your money",
        messages=len(messages),
    )


@hook("notepad")
def notepad(ctx: HookContext, config: dict) -> WidgetData:
    """The notepad's tabs. The tile edits them; the hook only lists them."""
    notes = sorted(ctx.store.doc.notes,
                   key=lambda note: (note.order, note.title.casefold(), note.id))
    return widget_data(
        rows=[
            Row(label=note.title or "Untitled", value=None,
                detail=_preview(note.body) or "(empty)",
                reference={"kind": "note", "id": note.id})
            for note in notes
        ],
        note=f"{len(notes)} tab" if len(notes) == 1 else f"{len(notes)} tabs",
        tabs=len(notes),
    )


@hook("audit_log")
def audit_log(ctx: HookContext, config: dict) -> WidgetData:
    """The most recent changes, newest first — a read of the append-only record."""
    entries = auditlog.recent(ctx.store, limit=20)
    if not entries:
        return widget_data(rows=[], note="no changes logged", entries=0)
    return widget_data(
        rows=[
            Row(label=entry.action or "change", value=None,
                detail=" · ".join(part for part in (entry.actor, entry.target) if part),
                reference={"kind": "audit", "id": entry.id, "actor": entry.actor,
                           "action": entry.action, "target": entry.target})
            for entry in entries
        ],
        note=plural(len(entries), "recent change"),
        entries=len(entries),
    )


@hook("accounts_overview")
def accounts_overview(ctx: HookContext, config: dict) -> WidgetData:
    """Each account's balance and how much is in it, with the total as the figure."""
    accounts = ctx.store.accounts
    counts: dict[str, int] = {}
    for txn in ctx.store.transactions:
        counts[txn.account] = counts.get(txn.account, 0) + 1
    foreign = {a.id for a in ctx.store.foreign_accounts()}
    rows = []
    for account in accounts:
        parts = [part for part in (
            account.masked,
            account.currency,
            f"as of {account.balance_as_of.isoformat()}" if account.balance_as_of else "",
            plural(counts.get(account.id, 0), "transaction"),
        ) if part]
        rows.append(Row(label=account.name or account.id, value=account.balance,
                        detail=" · ".join(parts),
                        reference={"kind": "account", "id": account.id,
                                   "currency": account.currency,
                                   "foreign": account.id in foreign}))
    return widget_data(an.net_worth(ctx.store), rows=rows,
                       note=f"{len(accounts)} account" if len(accounts) == 1
                       else f"{len(accounts)} accounts",
                       accounts=len(accounts))


@hook("top_merchants")
def top_merchants(ctx: HookContext, config: dict) -> WidgetData:
    limit = max(1, min(int(config.get("limit", 8)), 20))
    merchants = an.top_merchants(ctx.store, ctx.span, limit=limit)
    rows = [
        Row(label=merchant.title(), value=spend, detail=f"{count}×",
            reference={"kind": "merchant", "merchant": merchant})
        for merchant, spend, count in merchants
    ]
    return widget_data(sum(spend for _merchant, spend, _count in merchants),
                       rows=rows,
                       note=f"top {len(rows)} merchant" if len(rows) == 1
                       else f"top {len(rows)} merchants",
                       merchants=len(rows))


@hook("transactions_recent")
def transactions_recent(ctx: HookContext, config: dict) -> WidgetData:
    limit = max(1, min(int(config.get("limit", 12)), 100))
    inside = [txn for txn in ctx.store.transactions
              if txn.date is not None and ctx.start <= txn.date <= ctx.end]
    inside.sort(key=lambda txn: (txn.date, txn.id), reverse=True)
    selected = inside[:limit]
    names = {account.id: account.name for account in ctx.store.accounts}
    rows = [
        Row(label=txn.merchant or txn.description, value=txn.amount,
            detail=" · ".join(part for part in (
                txn.date.isoformat() if txn.date else "",
                names.get(txn.account, txn.account),
                txn.category or "Uncategorised",
            ) if part),
            reference={"kind": "transaction", "id": txn.id})
        for txn in selected
    ]
    return widget_data(len(inside), rows=rows,
                       note=f"{len(inside)} transaction" if len(inside) == 1
                       else f"{len(inside)} transactions",
                       shown=len(rows))


@hook("import_history")
def import_history(ctx: HookContext, config: dict) -> WidgetData:
    limit = max(1, min(int(config.get("limit", 10)), 50))
    records = sorted(ctx.store.doc.imports,
                     key=lambda record: (record.imported_at or datetime.min, record.id),
                     reverse=True)
    names = {account.id: account.name for account in ctx.store.accounts}
    rows = []
    for record in records[:limit]:
        parts = [record.source_type, names.get(record.account, record.account),
                 f"{record.rows_new} new", f"{record.rows_duplicate} duplicate"]
        if record.status != "ok":
            parts.append(record.status)
        rows.append(Row(label=record.filename or record.id, value=None,
                        detail=" · ".join(part for part in parts if part),
                        reference={"kind": "import", "id": record.id}))
    failures = sum(1 for record in records if record.status == "error")
    note = f"{len(records)} import" if len(records) == 1 else f"{len(records)} imports"
    if failures:
        note += f" · {failures} failed"
    return widget_data(len(records), rows=rows, note=note, failures=failures)


@hook("rules_overview")
def rules_overview(ctx: HookContext, config: dict) -> WidgetData:
    limit = max(1, min(int(config.get("limit", 12)), 50))
    rules = cat.order_rules(ctx.store.rules)
    rows = []
    for rule in rules[:limit]:
        detail = " · ".join(part for part in (
            rule.category,
            rule.match_type,
            plural(rule.hit_count, "hit"),
            "" if rule.active else "off",
        ) if part)
        rows.append(Row(label=rule.name or rule.match, value=None, detail=detail,
                        reference={"kind": "rule", "id": rule.id}))
    active = sum(1 for rule in rules if rule.active)
    return widget_data(active, rows=rows,
                       note=f"{len(rules)} rule" if len(rules) == 1
                       else f"{len(rules)} rules",
                       active=active)


@hook("spent")
def spent(ctx: HookContext, config: dict) -> WidgetData:
    start, end, label = tile_scope.config_span(ctx, config)
    span = (start, end)
    totals = led.actual_totals(ctx.store, span)
    rows = [
        Row(label=category, value=value,
            detail=f"{value / totals.expenses:.0%}" if totals.expenses else "",
            reference={"kind": "category", "category": category})
        for category, value in an.spend_by_category(ctx.store, span, limit=6)
    ]
    return widget_data(totals.expenses, rows=rows, sign=-1, note=label,
                       period=[start.isoformat(), end.isoformat()])


@hook("gained")
def gained(ctx: HookContext, config: dict) -> WidgetData:
    start, end, label = tile_scope.config_span(ctx, config)
    span = (start, end)
    totals = led.actual_totals(ctx.store, span)
    groups: dict[str, float] = {}
    for txn in ctx.store.transactions:
        if txn.date is None or not (start <= txn.date <= end) or txn.amount <= 0:
            continue
        key = txn.category or "Uncategorised"
        groups[key] = groups.get(key, 0.0) + txn.amount
    rows = [
        Row(label=category, value=value,
            detail=f"{value / totals.income:.0%}" if totals.income else "",
            reference={"kind": "category", "category": category})
        for category, value in sorted(groups.items(), key=lambda item: -item[1])[:6]
    ]
    return widget_data(totals.income, rows=rows, sign=1, note=label,
                       period=[start.isoformat(), end.isoformat()])


@hook("upcoming_expenses")
def upcoming_expenses(ctx: HookContext, config: dict) -> WidgetData:
    days = max(1, min(int(config.get("days", 30)), 365))
    occurrences = det.upcoming_renewals(ctx.store, ctx.today, days=days)
    rows = [
        Row(label=occurrence.name, value=occurrence.amount, sign=-1,
            detail=f"due {occurrence.due.isoformat()}",
            reference={"kind": "item", "id": occurrence.item_id,
                       "date": occurrence.date.isoformat()})
        for occurrence in occurrences
    ]
    total = sum(occurrence.amount for occurrence in occurrences)
    return widget_data(total, rows=rows, sign=-1,
                       note=f"{len(rows)} in the next {plural(days, 'day')}", days=days)


@hook("ai_insight")
def ai_insight(ctx: HookContext, config: dict) -> WidgetData:
    """Three facts worth a look: a mover, a new merchant, a budget that slipped."""
    previous = per.previous_range(ctx.lens, ctx.span)
    now = dict(an.spend_by_category(ctx.store, ctx.span, limit=0))
    before = dict(an.spend_by_category(ctx.store, previous, limit=0))
    rows: list[Row] = []
    seen: set[tuple[str, str]] = set()

    movers = sorted(((category, now.get(category, 0.0) - before.get(category, 0.0))
                     for category in set(now) | set(before)),
                    key=lambda item: -abs(item[1]))
    for category, delta in movers:
        if abs(delta) < 1.0:
            break
        if ("category", category) in seen:
            continue
        seen.add(("category", category))
        rows.append(Row(
            label=category, value=delta,
            sign=-1 if delta > 0 else 1,
            detail=f"{delta:+,.2f} against the previous period",
            reference={"kind": "category", "category": category}))
        break

    current_merchants = {merchant for merchant, _spend, _count
                         in an.top_merchants(ctx.store, ctx.span, limit=0)}
    previous_merchants = {merchant for merchant, _spend, _count
                          in an.top_merchants(ctx.store, previous, limit=0)}
    new_merchants = sorted(current_merchants - previous_merchants)
    if new_merchants:
        merchant = new_merchants[0]
        rows.append(Row(label=merchant.title(), value=None,
                        detail="new this period",
                        reference={"kind": "merchant", "merchant": merchant}))

    slipped = [row for row in led.budget_vs_actual(ctx.store, ctx.span, today=ctx.today)
               if not row.on_track]
    if slipped:
        worst = max(slipped, key=lambda row: row.progress)
        rows.append(Row(
            label=worst.category, value=worst.variance,
            detail=f"{worst.progress:.0%} of the planned amount",
            reference={"kind": "category", "category": worst.category}))

    return widget_data(float(len(rows)), rows=rows,
                       note=f"{len(rows)} thing{'s' if len(rows) != 1 else ''} "
                            "worth a look",
                       facts=len(rows))


@hook("ai_anomalies")
def ai_anomalies(ctx: HookContext, config: dict) -> WidgetData:
    """Duplicate charges, a subscription price jump, and an unusually large payment."""
    inside = [txn for txn in ctx.store.transactions
              if txn.date is not None and ctx.start <= txn.date <= ctx.end
              and txn.amount < 0]
    rows: list[Row] = []
    seen: set[str] = set()

    def add(txn, reason: str) -> None:
        if txn.id in seen:
            return
        seen.add(txn.id)
        rows.append(Row(label=txn.merchant or txn.description, value=txn.amount,
                        detail=reason,
                        reference={"kind": "transaction", "id": txn.id}))

    grouped: dict[tuple[str, float], list] = {}
    for txn in inside:
        key = (det.merchant_key(txn.merchant or txn.description), round(txn.amount, 2))
        grouped.setdefault(key, []).append(txn)
    for (merchant, _amount), matches in grouped.items():
        if merchant and len(matches) > 1:
            dates = sorted(txn.date for txn in matches)
            if (dates[-1] - dates[0]).days <= 3:
                add(matches[-1], f"appears {len(matches)} times in a few days")

    for group in det.recurring_payments(ctx.store):
        paid = sorted(group.transactions, key=lambda txn: (txn.date or date.min, txn.id))
        if len(paid) < 3:
            continue
        previous = [abs(txn.amount) for txn in paid[:-1]]
        typical = sum(previous) / len(previous)
        latest = abs(paid[-1].amount)
        if typical > 0 and latest >= typical * 1.2:
            add(paid[-1], f"{latest / typical - 1:.0%} above the usual "
                          f"{typical:,.2f}")

    if len(inside) >= 5:
        amounts = [abs(txn.amount) for txn in inside]
        threshold = statistics.mean(amounts) + 2 * statistics.pstdev(amounts)
        for txn in sorted(inside, key=lambda txn: abs(txn.amount), reverse=True)[:3]:
            if abs(txn.amount) >= threshold and abs(txn.amount) >= 100:
                add(txn, "unusually large for this account")

    return widget_data(float(len(rows)), rows=rows[:8],
                       note=f"{len(rows)} worth checking" if rows
                       else "nothing unusual this period",
                       anomalies=len(rows))


@hook("ai_goal_coach")
def ai_goal_coach(ctx: HookContext, config: dict) -> WidgetData:
    projections = gl.goal_projections(ctx.store, ctx.today)
    rows = []
    for projection in projections[:8]:
        if projection.complete:
            detail = "complete"
        elif projection.beyond_horizon:
            detail = (f"{projection.saved:,.0f} of {projection.target:,.0f} · "
                      f"{gl.TOO_FAR}")
        elif projection.eta is not None:
            detail = (f"{projection.saved:,.0f} of {projection.target:,.0f} · "
                      f"{projection.eta:%b %Y} · {projection.monthly:,.0f}/mo")
        else:
            detail = (f"{projection.saved:,.0f} of {projection.target:,.0f} · "
                      "not on track")
        rows.append(Row(label=projection.name, value=projection.saved, detail=detail,
                        reference={"kind": "goal", "id": projection.goal_id}))
    off_track = sum(1 for projection in projections if not projection.on_track)
    return widget_data(float(len(projections)), rows=rows,
                       note=f"{off_track} off track" if off_track
                       else "all on track" if projections else "no goals yet",
                       off_track=off_track)


@hook("ai_renewal_advisor")
def ai_renewal_advisor(ctx: HookContext, config: dict) -> WidgetData:
    renewals = det.upcoming_renewals(ctx.store, ctx.today, days=60)
    recurring = det.recurring_payments(ctx.store)
    by_category: dict[str, set[str]] = {}
    for group in recurring:
        latest = max(group.transactions, key=lambda txn: (txn.date or date.min, txn.id))
        if latest.category:
            by_category.setdefault(latest.category, set()).add(group.merchant)
    overlapping = {category for category, merchants in by_category.items()
                   if len(merchants) > 1}
    rows = []
    for occurrence in renewals[:8]:
        category = getattr(occurrence.definition, "category", "") or ""
        detail = f"due {occurrence.due:%d %b}"
        if category:
            detail += f" · {category}"
        if category in overlapping:
            detail += " · overlaps another subscription"
        rows.append(Row(label=occurrence.name, value=occurrence.amount, sign=-1,
                        detail=detail,
                        reference={"kind": "item", "id": occurrence.item_id,
                                   "date": occurrence.date.isoformat()}))
    total = sum(occurrence.amount for occurrence in renewals)
    overlaps = sum(1 for occurrence in renewals
                   if (getattr(occurrence.definition, "category", "") or "")
                   in overlapping)
    return widget_data(total, rows=rows, sign=-1,
                       note=f"{plural(len(renewals), 'renewal')} · {overlaps} overlapping"
                       if renewals else "nothing due in the next 60 days",
                       renewals=len(renewals), overlapping=overlaps)


@hook("ai_canvas")
def ai_canvas(ctx: HookContext, config: dict) -> WidgetData:
    questions = [
        "What changed this period?",
        "Where did most of the money go?",
        "What needs my attention?",
    ]
    return widget_data(
        float(len(ctx.peers)),
        rows=[Row(label=question, value=None, detail="ask about this canvas",
                  reference={"kind": "chat", "prompt": question})
              for question in questions],
        note=(f"{len(ctx.peers)} tile in view" if len(ctx.peers) == 1
              else f"{len(ctx.peers)} tiles in view") if ctx.peers else "no tiles in view",
        peers=list(ctx.peers),
    )


@hook("ai_tile_builder")
def ai_tile_builder(ctx: HookContext, config: dict) -> WidgetData:
    tiles = sorted(ctx.store.doc.custom_tiles,
                   key=lambda tile: (tile.updated_at or datetime.min, tile.id),
                   reverse=True)
    rows = [
        Row(label=tile.title or tile.id, value=None,
            detail=f"{tile.kind} · {' '.join(tile.sql.split())[:80]}",
            reference={"kind": "tile", "id": tile.id})
        for tile in tiles[:8]
    ]
    return widget_data(float(len(tiles)), rows=rows,
                       note=f"{len(tiles)} custom tile" if len(tiles) == 1
                       else f"{len(tiles)} custom tiles" if tiles
                       else "describe a metric to build one",
                       tiles=len(tiles))


@hook("text_tile")
def text_tile(ctx: HookContext, config: dict) -> WidgetData:
    """A free markdown block. The text lives in the placed tile's config, not the store."""
    text = str((config or {}).get("text") or "")
    return widget_data(text=text, editable=True)


@hook("alerts")
def alerts(ctx: HookContext, config: dict) -> WidgetData | None:
    """What the bell counts: open reviews plus imports that failed in the last week."""
    items = rev.open_items(ctx.store)
    cutoff = ctx.today - timedelta(days=7)
    failures = []
    for record in ctx.store.doc.imports:
        if record.status != "error":
            continue
        when = record.imported_at.date() if record.imported_at else None
        if when is None or when >= cutoff:
            failures.append(record)
    failures = failures[-5:]
    due = expiring(ctx.store.files, ctx.today)
    if not items and not failures and not due:
        return None
    rows = [
        Row(label=item.question or "Category needed", value=None,
            detail=f"review · {_REVIEW_REASONS.get(item.reason, item.reason)}",
            reference={"kind": "review", "id": item.id,
                       "transaction_id": item.transaction_id})
        for item in items[:5]
    ]
    rows += [
        Row(label=record.filename, value=None,
            detail=f"import failed · {record.error or 'see import history'}",
            reference={"kind": "import", "id": record.id})
        for record in failures
    ]
    rows += [
        Row(label=record.name, value=None,
            detail="document · " + ("expired" if days < 0 else "expires today" if days == 0
                                    else f"expires in {plural(days, 'day')}"),
            reference={"kind": "document", "id": record.id})
        for days, record in due[:5]
    ]
    total = len(items) + len(failures) + len(due)
    return widget_data(
        total,
        rows=rows,
        note=f"{total} need attention",
        reviews=len(items),
        import_errors=len(failures),
    )

