"""Fixes from the review of the tile, assistant and Documents changes."""

import json
from datetime import date, datetime

from finance_tool import tiles
from finance_tool.assistant import chat
from finance_tool.assistant.tools import reads_documents
from finance_tool.hooks import library
from finance_tool.hooks.types import HookContext
from finance_tool.llm.base import AssistantTurn, ToolCall
from finance_tool.store import documents
from finance_tool.store.entities import Account, CustomTile, Item, Settings, StoreDocument
from finance_tool.store.store import Store

TODAY = date(2026, 10, 7)
NOW = datetime(2026, 10, 7, 12, 0)


def _ctx(store):
    return HookContext(store=store.view(), lens="month", start=date(2026, 10, 1),
                       end=date(2026, 10, 31), label="October 2026", today=TODAY)


def _store(tmp_path, **doc):
    return Store(data_dir=tmp_path, doc=StoreDocument(**doc), settings=Settings())


def test_due_dates_are_sent_beside_the_occurrence_dates(tmp_path):
    store = _store(tmp_path, items=[Item(id="i1", name="Card bill", amount=300, start=date(2026, 9, 20),
                                         recurrence={"rrule": "FREQ=MONTHLY;BYMONTHDAY=20"}, due="10")])
    row = library.due_soon(_ctx(store), {}).rows[0]
    assert (row.reference["date"], row.reference["due"]) == (date(2026, 9, 20), date(2026, 10, 10))
    first = library.renewal_timeline(_ctx(store), {}).extra["renewals"][0]
    assert first["date"] == first["occurrence"].replace(day=10, month=first["occurrence"].month + 1)


def test_a_foreign_balance_says_so(tmp_path):
    store = _store(tmp_path, accounts=[Account(id="a", name="Euro", balance=1000.0, currency="EUR"),
                                       Account(id="b", name="Home", balance=5.0, currency="AUD")])
    refs = {r.label: r.reference for r in library.accounts_overview(_ctx(store), {}).rows}
    assert (refs["Euro"]["currency"], refs["Euro"]["foreign"], refs["Home"]["foreign"]) == ("EUR", True, False)


def test_a_custom_tile_carries_its_unit(tmp_path):
    store = _store(tmp_path)
    store.save()
    for kind in ("metric", "table"):
        data = tiles.run_tile(store, CustomTile(id="c", title="n", sql="select 'a' as k, 14 as n",
                                                kind=kind))
        assert data.extra["unit"] == ""


def test_meta_and_a_padded_tile_id_count_as_reading_documents(tmp_path):
    store = _store(tmp_path)
    documents.add(store, "a.pdf", b"%PDF", kept=True, now=NOW).expires = TODAY
    assert reads_documents(store, "query_sql", {"sql": "select value from meta"}, "[]", TODAY)
    assert reads_documents(store, "read_tile", {"hook_id": "alerts "}, "{}", TODAY)


def test_a_padded_device_name_never_reaches_the_disk(tmp_path):
    store = _store(tmp_path)
    for index, name in enumerate(("NUL .txt", "con.tar .txt", "COM1 .csv")):
        record = documents.add(store, name, b"x%d" % index, kept=True, now=NOW)
        assert record.path.split("/")[-1].startswith("upload-")


class _Script:
    name = "fake"

    def __init__(self, *turns, before=None):
        self.turns, self.seen, self.before = list(turns), [], before

    def complete(self, *, system, messages, tools=None, max_tokens=8192):
        self.seen.append([dict(m) for m in messages])
        if self.before:
            self.before()
        return self.turns.pop(0)


def test_a_mislabelled_picture_is_sent_as_what_it_is(tmp_path):
    store = _store(tmp_path)
    record = documents.add(store, "photo.png", b"\xff\xd8\xff\xe0jpeg", kept=False, now=NOW)
    provider = _Script(AssistantTurn("ok"))
    chat.send(store, "look", provider=provider, today=TODAY, files=[record.id])
    assert provider.seen[0][-1]["attachments"][0]["mime"] == "image/jpeg"


def test_clearing_the_chat_mid_reply_leaves_nothing_behind_and_runs_nothing(tmp_path):
    store = _store(tmp_path)
    provider = _Script(AssistantTurn("", tool_calls=[ToolCall("c1", "get_finance_context", {})]),
                       before=lambda: chat.clear(store))
    out = chat.send(store, "hello", provider=provider, today=TODAY)
    assert store.doc.messages == [] and out["tools_used"] == []
    json.dumps(out)


def test_a_device_name_with_a_space_before_the_extension_is_renamed_on_upload():
    from finance_tool.webapp import _safe_upload_name

    assert _safe_upload_name("NUL .csv") == "upload-NUL .csv"
