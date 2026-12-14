"""Upgrading a store written by the previous schema (§12).

The promise is narrow and testable: an old database gains the columns its entities now
have, keeps every row, and is copied before anything is changed. A read-only open must
not migrate at all.
"""

import sqlite3

import pytest

from finance_tool.store import db as dbm
from finance_tool.store.entities import Canvas
from finance_tool.store.store import Store

# What later stages added. The fixture writes today's schema and then removes exactly
# these, so it is a real previous-version store rather than a hand-copied guess at one.
STAGE0_COLUMNS = {
    # `canvases` lives outside TABLES because it carries `position`, which is not a field on
    # Canvas. That is why the schema upgrade skipped it, and why a store written before
    # Canvas.updated_at existed failed on its first save.
    "canvases": ("updated_at",),
    "accounts": ("provider", "masked", "balance_as_of"),
    "transactions": (
        "merchant", "note", "category_source", "category_confidence",
        "needs_review", "import_id", "status", "value_date", "currency",
        "provenance",
    ),
    "rules": ("name", "match_type", "amount_min", "amount_max", "active", "hit_count"),
}
STAGE0_TABLES = ("reviews", "imports", "messages", "notes", "audit", "custom_tiles",
                 "proposals")


def _old_store(directory):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / dbm.DB_NAME
    conn = sqlite3.connect(path)
    try:
        dbm.ensure_schema(conn)
        for table, columns in STAGE0_COLUMNS.items():
            for column in columns:
                conn.execute(f'ALTER TABLE "{table}" DROP COLUMN "{column}"')
        for table in STAGE0_TABLES:
            conn.execute(f'DROP TABLE "{table}"')
        conn.execute(
            "INSERT INTO transactions "
            "(id, date, amount, description, account, category, tags, fingerprint, source) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("t_old", "2026-09-01", -12.5, "Old row", "a_1", "Groceries", "[]", "fp",
             "csv"),
        )
        conn.execute("PRAGMA user_version = 1")
        conn.commit()
    finally:
        conn.close()
    return path


def test_an_old_store_gains_its_columns_and_keeps_its_rows(tmp_path):
    _old_store(tmp_path)

    store = Store.load(tmp_path)

    assert [t.description for t in store.doc.transactions] == ["Old row"]
    row = store.doc.transactions[0]
    assert row.merchant is None            # absence stays absence
    assert row.status == "posted"          # a required field takes its dataclass default
    assert row.needs_review is False
    assert row.category_confidence is None
    assert any("upgraded" in note for note in store.notes)
    store.close()


def test_the_old_database_is_copied_before_it_is_changed(tmp_path):
    _old_store(tmp_path)

    Store.load(tmp_path).close()

    backups = list((tmp_path / "backups").iterdir())
    assert backups, "a migration must leave the previous state behind"
    assert any("pre-migration" in path.name for path in backups)


def test_migrating_twice_does_nothing_the_second_time(tmp_path):
    path = _old_store(tmp_path)

    Store.load(tmp_path).close()
    first = {p.name for p in (tmp_path / "backups").iterdir()}

    again = Store.load(tmp_path)
    again.close()

    assert {p.name for p in (tmp_path / "backups").iterdir()} == first
    assert not any("upgraded" in note for note in again.notes)
    conn = sqlite3.connect(path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == dbm.SCHEMA_VERSION
    finally:
        conn.close()


def test_a_new_store_is_stamped_with_the_current_version(tmp_path):
    store = Store.load(tmp_path)
    store.close()

    conn = sqlite3.connect(tmp_path / dbm.DB_NAME)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == dbm.SCHEMA_VERSION
        columns = {row[1] for row in conn.execute('PRAGMA table_info("transactions")')}
        assert {"merchant", "status", "value_date", "category_source"} <= columns
    finally:
        conn.close()


def test_a_failed_migration_is_not_treated_as_corruption(tmp_path, monkeypatch):
    """A failed upgrade must stop, loudly, without moving the user's store aside."""
    path = _old_store(tmp_path)
    before = path.read_bytes()

    def explode(connection):
        raise sqlite3.OperationalError("boom")

    monkeypatch.setattr(dbm, "upgrade_schema", explode)

    with pytest.raises(dbm.StoreDatabaseError, match="could not be upgraded"):
        Store.load(tmp_path)

    assert path.exists()
    assert path.read_bytes() == before
    assert list((tmp_path / "backups").glob("corrupt-store-*")) == []


def test_a_read_only_open_of_an_old_store_leaves_it_alone(tmp_path):
    path = _old_store(tmp_path)
    before = path.read_bytes()

    store = Store.load(tmp_path, create=False)

    assert any("older" in note for note in store.notes)
    assert path.read_bytes() == before
    assert not (tmp_path / "backups").exists()
    assert store.doc.transactions[0].status == "posted"   # defaults still apply
    store.close()


def test_an_old_store_gains_a_column_on_canvases(tmp_path):
    """Guarded: `upgrade_schema` walked TABLES only, and canvases is kept outside it
    because of its extra `position` column. So a store written before `Canvas.updated_at`
    existed never gained the column, and the first save blew up with
    "table canvases has no column named updated_at" — a crash, not a degraded screen."""
    path = _old_store(tmp_path)
    assert "updated_at" not in dbm.existing_columns(dbm.connect(path), "canvases")

    store = Store.load(tmp_path)

    try:
        assert "updated_at" in dbm.existing_columns(store._conn, "canvases")
    finally:
        store.close()


def test_an_upgraded_store_can_save_its_settings(tmp_path):
    """The failure the upgrade exists to prevent, exercised through the write that hit it.

    A schema upgrade that leaves the table still missing a column is worse than none: the
    app opens, looks fine, and fails the moment anything is written.

    The store has to contain a canvas, or `write_canvases` inserts nothing and the test
    passes without exercising the column at all.
    """
    path = _old_store(tmp_path)
    conn = dbm.connect(path)
    try:
        # A settings row *and* a canvas: `read_settings` returns None without the former,
        # and then the canvas would never reach memory, never be written back, and this
        # test would pass without touching the column.
        conn.execute('INSERT OR REPLACE INTO "settings" (id, data) VALUES (1, ?)',
                     ('{"schema_version": 1, "currency": "AUD", "lens": "month"}',))
        conn.execute('INSERT INTO "canvases" (id, name, widgets, position) '
                     "VALUES ('c_old', 'Dashboard', '[]', 0)")
        conn.commit()
    finally:
        conn.close()

    store = Store.load(tmp_path)
    assert store.settings.canvases, "the fixture canvas must survive the upgrade"

    store.save_settings()          # this is what raised OperationalError before
    store.close()


def test_missing_columns_sees_every_entity_table():
    """No entity table can be invisible to the upgrade — that invisibility is the bug."""
    tables = {name for name, _cls in dbm.entity_tables()}

    assert set(dbm.TABLES) <= tables
    assert dbm.CANVAS_TABLE in tables
    assert any(cls is Canvas for _name, cls in dbm.entity_tables())
