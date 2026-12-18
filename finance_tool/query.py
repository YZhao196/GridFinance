"""Read-only SQL over the store, for the console and the assistant's last resort (§24).

The guarantee is SQLite's, not ours: the database is opened with ``mode=ro``, so a
statement that tried to write would be refused by the engine even if the text checks
missed it. The checks exist to give a clear answer instead of an engine error.
"""

from __future__ import annotations

import re
import sqlite3
import time
from pathlib import Path
from typing import Any

from finance_tool import paths
from finance_tool.store import db as dbm

READ_START = re.compile(r"^(select|with)\b", re.IGNORECASE)

# The SQLite authorizer is what actually enforces read-only: the text checks cannot tell
# "delete" the keyword from 'delete' inside a description the user is searching for.
_DENY_ACTIONS = {
    getattr(sqlite3, name) for name in (
        "SQLITE_INSERT", "SQLITE_UPDATE", "SQLITE_DELETE",
        "SQLITE_CREATE_INDEX", "SQLITE_CREATE_TABLE", "SQLITE_CREATE_TEMP_INDEX",
        "SQLITE_CREATE_TEMP_TABLE", "SQLITE_CREATE_TEMP_TRIGGER",
        "SQLITE_CREATE_TEMP_VIEW", "SQLITE_CREATE_TRIGGER", "SQLITE_CREATE_VIEW",
        "SQLITE_DROP_INDEX", "SQLITE_DROP_TABLE", "SQLITE_DROP_TEMP_INDEX",
        "SQLITE_DROP_TEMP_TABLE", "SQLITE_DROP_TEMP_TRIGGER", "SQLITE_DROP_TEMP_VIEW",
        "SQLITE_DROP_TRIGGER", "SQLITE_DROP_VIEW", "SQLITE_ALTER_TABLE",
        "SQLITE_REINDEX", "SQLITE_ANALYZE", "SQLITE_ATTACH", "SQLITE_DETACH",
        "SQLITE_TRANSACTION", "SQLITE_SAVEPOINT",
    ) if hasattr(sqlite3, name)
}
_DENY_FUNCTIONS = {"load_extension", "readfile", "writefile"}


def _authorizer(action, arg1, arg2, dbname, source):
    if action in _DENY_ACTIONS:
        return sqlite3.SQLITE_DENY
    if (action == sqlite3.SQLITE_FUNCTION
            and str(arg2 or "").lower() in _DENY_FUNCTIONS):
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def _strip_comments(text: str) -> str:
    """Remove SQL comments outside string literals, so a trailing comment cannot swallow
    the closing parenthesis the LIMIT wrapper adds."""
    out: list[str] = []
    quote: str | None = None
    index = 0
    while index < len(text):
        char = text[index]
        if quote:
            out.append(char)
            if char == quote:
                if index + 1 < len(text) and text[index + 1] == quote:
                    out.append(text[index + 1])
                    index += 2
                    continue
                quote = None
        elif char in "'\"":
            quote = char
            out.append(char)
        elif text.startswith("--", index):
            end = text.find("\n", index)
            index = len(text) if end == -1 else end
            continue
        elif text.startswith("/*", index):
            end = text.find("*/", index + 2)
            index = len(text) if end == -1 else end + 2
            continue
        else:
            out.append(char)
        index += 1
    return "".join(out)


def _has_separator(text: str) -> bool:
    quote: str | None = None
    index = 0
    while index < len(text):
        char = text[index]
        if quote:
            if char == quote:
                if index + 1 < len(text) and text[index + 1] == quote:
                    index += 2
                    continue
                quote = None
        elif char in "'\"":
            quote = char
        elif char == ";":
            return True
        index += 1
    return False

def _schema_doc() -> str:
    """Every table the store writes, with its columns taken from the entity itself.

    Built from ``db.TABLES`` rather than typed by hand, so a new field or collection is
    readable by the assistant the moment it exists.
    """
    lines = [
        f"{table}({', '.join(name for name, _kind in dbm.columns_for(cls))})"
        for table, (cls, _key) in dbm.TABLES.items()
    ]
    lines.append(f"{dbm.CANVAS_TABLE}(id, name, widgets, position)")
    lines.append(f"{dbm.SETTINGS_TABLE}(id, data)")
    return "\n".join(lines) + """

Amounts are decimal dollars: transactions are negative for money out, positive for money
in. Dates are ISO strings (YYYY-MM-DD), so they compare lexicographically.
""".strip()


SCHEMA_DOC = _schema_doc()
QUERY_SECONDS = 3.0


def run_query(sql: str, *, path: Path | None = None, limit: int = 200) -> dict[str, Any]:
    text = _strip_comments((sql or "").strip()).strip()
    while text.endswith(";"):
        text = text[:-1].rstrip()
    if not text:
        raise ValueError("Empty query.")
    if _has_separator(text):
        raise ValueError("Run one statement at a time.")
    if not READ_START.match(text):
        raise ValueError("Only SELECT and WITH queries are allowed.")

    target = Path(path) if path is not None else paths.DATA_DIR / dbm.DB_NAME
    if not target.exists():
        raise ValueError(f"there is no store at {target}")
    connection = dbm.connect(target, create=False)
    try:
        connection.set_authorizer(_authorizer)
        deadline = time.monotonic() + QUERY_SECONDS
        # A non-zero return aborts the statement, so a runaway CTE cannot hold the worker.
        connection.set_progress_handler(lambda: int(time.monotonic() > deadline), 10000)
        cap = max(1, min(int(limit), 5000))
        cursor = connection.execute(f"SELECT * FROM ({text}) LIMIT {cap}")
        columns = [description[0] for description in cursor.description]
        rows = [dict(row) for row in cursor.fetchall()]
    except sqlite3.DatabaseError as exc:
        if time.monotonic() > deadline:
            raise ValueError(f"The query took longer than {QUERY_SECONDS:g} seconds and was stopped.") from exc
        raise ValueError(str(exc)) from exc
    finally:
        connection.close()
    return {"columns": columns, "rows": rows, "count": len(rows)}
