"""An append-only record of who changed what (§10.13).

The store is the ledger; a log file beside it would be a second source of truth that
backups, migrations and restores forget. Entries live in the document, so they travel with
the data. Details are short summaries — never a credential, never a whole document.
"""

from __future__ import annotations

from datetime import datetime

from finance_tool.store.entities import AuditEntry
from finance_tool.store.store import Store, StoreView, new_id

ACTORS = ("user", "ai", "mcp")

# A personal ledger does not need an unbounded history; the oldest entries go first.
MAX_ENTRIES = 5000


def record(store: Store, actor: str, action: str, *, target: str = "",
           detail: str = "", now: datetime | None = None) -> AuditEntry:
    """Append one entry and bump the version. The caller decides when to save."""
    entry = AuditEntry(
        id=new_id("audit"),
        at=now or datetime.now(),
        actor=(actor or "user").strip().lower(),
        action=(action or "").strip(),
        target=str(target or ""),
        detail=str(detail or ""),
    )
    store.doc.audit.append(entry)
    overflow = len(store.doc.audit) - MAX_ENTRIES
    if overflow > 0:
        del store.doc.audit[:overflow]
    store.version += 1
    return entry


def recent(view: StoreView, *, limit: int = 50) -> list[AuditEntry]:
    """Newest first; a read, so it never writes.

    The sort is stable and keyed only on time, so entries written in the same instant keep
    insertion order when reversed — a later write is still "newer" than an earlier one.
    """
    entries = list(view.doc.audit)
    entries.sort(key=lambda entry: entry.at or datetime.min)
    return list(reversed(entries))[: max(0, limit)]
