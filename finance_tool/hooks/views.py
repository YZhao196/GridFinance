"""Named views for the tiles that absorbed a merge (§28).

A merged tile carries the union of both tiles' data; the view switcher changes only which
presentation is shown. The hook does not change, and neither does the store — `config.view`
is presentation state on the placed tile.
"""

from __future__ import annotations

# hook id -> ordered (view id, label) pairs; the first is the default.
MERGED_VIEWS: dict[str, tuple[tuple[str, str], ...]] = {
    "hero_pl": (("net", "Net"), ("in_out", "In / Out"), ("trend", "Trend")),
    "savings_goals": (("bars", "Bars"), ("rows", "Rows")),
    "people_roster": (("rollup", "Rollup"), ("roster", "Roster")),
    "consumables": (("rates", "Rates"), ("grid", "Grid")),
}


def views_for(hook_id: str) -> tuple[tuple[str, str], ...]:
    """The switcher's options, empty for a tile that was never merged."""
    return MERGED_VIEWS.get(hook_id, ())


def default_view(hook_id: str) -> str:
    options = views_for(hook_id)
    return options[0][0] if options else ""


def labels_for(hook_id: str) -> dict[str, str]:
    return dict(views_for(hook_id))
