"""Running a custom tile: one saved SELECT, drawn as a tile (§28).

The assistant may write the *definition* — a read-only query and column names — but never
code. Execution reuses `query.run_query`, so the same `mode=ro` connection and authorizer
that protect the SQL console protect every custom tile.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from finance_tool import query as sqlquery
from finance_tool.hooks.types import Row, WidgetData, widget_data
from finance_tool.store.entities import CustomTile
from finance_tool.store.store import Store

KINDS = ("metric", "series", "table")


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _first_numeric(columns: list[str], rows: list[dict]) -> str:
    for column in columns:
        if any(_number(row.get(column)) is not None for row in rows):
            return column
    return ""


def _first_text(columns: list[str], rows: list[dict]) -> str:
    for column in columns:
        if any(_number(row.get(column)) is None and row.get(column) is not None
               for row in rows):
            return column
    return columns[0] if columns else ""


def run_tile(store: Store, tile: CustomTile, *, limit: int = 200) -> WidgetData:
    """Execute the tile's query and shape the result, or raise ``ValueError``."""
    if store.db_path is None:
        raise ValueError("this store has no database file to query")
    result = sqlquery.run_query(tile.sql, path=store.db_path, limit=limit)
    columns = result["columns"]
    rows = result["rows"]
    for given in (tile.value_column, tile.label_column, tile.x_column, tile.y_column):
        if given and given not in columns:
            raise ValueError(f"the query has no column {given!r}; "
                             f"its columns are {', '.join(columns) or 'none'}")
    if not rows:
        return widget_data(None, rows=[], note="the query returned no rows")

    if tile.kind == "series":
        x_column = tile.x_column or _first_text(columns, rows)
        y_column = tile.y_column or _first_numeric(columns, rows)
        points = [(day, amount) for row in rows
                  if (day := _day(row.get(x_column))) is not None
                  and (amount := _number(row.get(y_column))) is not None]
        if not points:
            return widget_data(None, rows=[], note="no readable dates in the x column")
        return widget_data(None, series=points, note=tile.unit or None)

    if tile.kind == "table":
        label_column = tile.label_column or _first_text(columns, rows)
        value_column = tile.value_column or _first_numeric(columns, rows)
        extras = [column for column in columns
                  if column not in {label_column, value_column}]
        return widget_data(
            None,
            rows=[
                Row(label=str(row.get(label_column) or ""),
                    value=_number(row.get(value_column)),
                    detail=" · ".join(f"{column}: {row.get(column)}" for column in extras))
                for row in rows
            ],
            note=tile.unit or None,
            unit=tile.unit,
        )

    value_column = tile.value_column or _first_numeric(columns, rows)
    value = _number(rows[0].get(value_column)) if value_column else None
    return widget_data(value, note=tile.unit or None, unit=tile.unit)
