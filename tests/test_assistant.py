"""The assistant loop, tools and write gate (§24)."""

import json
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from finance_tool.assistant import chat
from finance_tool.assistant.describe import describe
from finance_tool.assistant.tools import TOOL_SPECS, execute_tool
from finance_tool.llm.base import AssistantTurn, LLMError, ToolCall
from finance_tool.store.entities import (
    Goal,
    EXPENSE,
    Account,
    ChatMessage,
    Item,
    Settings,
    StoreDocument,
    Transaction,
)
from finance_tool.store.store import Store

TODAY = date(2026, 11, 5)
NOW = datetime(2026, 11, 5, 12, 0, 0)


class FakeProvider:
    name = "fake"

    def __init__(self, turns):
        self.turns = list(turns)
        self.calls = []

    def complete(self, *, system, messages, tools=None, max_tokens=8192):
        self.calls.append({"system": system, "messages": list(messages), "tools": tools})
        return self.turns.pop(0)

    def classify(self, transactions, categories):
        return []


def _store(tmp_path, **settings):
    # These tests exercise the tools directly; production defaults are covered in
    # test_stage0_entities and ask-first in test_webapp.
    settings.setdefault("ai_writes", True)
    settings.setdefault("ai_confirm", False)
    store = Store(data_dir=tmp_path, doc=StoreDocument(
        accounts=[Account(id="a_1", name="Everyday", kind="transaction",
                          balance=100.0, currency="AUD")],
        transactions=[Transaction(id="t1", date=date(2026, 10, 1), amount=-42.0,
                                  description="MYSTERY SHOP", account="a_1")],
    ), settings=Settings(**settings))
    return store


def test_a_plain_turn_is_persisted_with_its_thinking(tmp_path):
    store = _store(tmp_path)
    provider = FakeProvider([AssistantTurn("You spent **$42.00**.", thinking="checked")])

    result = chat.send(store, "what did I spend?", provider=provider, today=TODAY, now=NOW)

    assert result["reply"] == "You spent **$42.00**."
    assert result["tools_used"] == []
    assert [message.role for message in store.doc.messages] == ["user", "assistant"]
    assert store.doc.messages[1].thinking == "checked"
    assert "Today is 2026-11-05" in provider.calls[0]["system"]
    assert "Accounts:" in provider.calls[0]["system"]
    store.close()


def test_a_tool_round_is_executed_and_recorded(tmp_path):
    store = _store(tmp_path)
    provider = FakeProvider([
        AssistantTurn("", tool_calls=[ToolCall("c1", "get_finance_context", {})]),
        AssistantTurn("Your account has $100.00."),
    ])

    result = chat.send(store, "how much is there?", provider=provider, today=TODAY,
                       now=NOW)

    assert result["tools_used"] == ["get_finance_context"]
    assert result["reply"] == "Your account has $100.00."
    assert [message.role for message in store.doc.messages] == \
        ["user", "assistant", "tool", "assistant"]
    assert "Accounts:" in store.doc.messages[2].content
    store.close()


def test_writes_are_refused_when_the_switch_is_off(tmp_path):
    store = _store(tmp_path, ai_writes=False)
    provider = FakeProvider([
        AssistantTurn("", tool_calls=[ToolCall("c1", "set_category", {
            "transaction_id": "t1", "category": "Housing"})]),
        AssistantTurn("I could not change it."),
    ])

    chat.send(store, "categorise it", provider=provider, today=TODAY, now=NOW)

    assert store.view().transaction("t1").category is None
    assert "read-only" in store.doc.messages[2].content
    store.close()


def test_writes_are_applied_and_snapshotted_when_allowed(tmp_path):
    store = _store(tmp_path, ai_writes=True)
    provider = FakeProvider([
        AssistantTurn("", tool_calls=[ToolCall("c1", "set_category", {
            "transaction_id": "t1", "category": "Housing"})]),
        AssistantTurn("Done."),
    ])

    chat.send(store, "categorise it", provider=provider, today=TODAY, now=NOW)

    assert store.view().transaction("t1").category == "Housing"
    assert store.view().transaction("t1").category_source == "ai"
    assert any("before-ai" in path.name for path in (tmp_path / "backups").iterdir())
    store.close()


def test_an_unknown_transaction_is_an_error_result(tmp_path):
    store = _store(tmp_path, ai_writes=True)

    result = execute_tool(store, "set_category",
                          {"transaction_id": "nope", "category": "Housing"},
                          today=TODAY)

    assert "no transaction" in result
    store.close()


def test_an_unknown_category_is_refused_by_set_category(tmp_path):
    store = _store(tmp_path, ai_writes=True)

    result = execute_tool(store, "set_category",
                          {"transaction_id": "t1", "category": "Not A Category"},
                          today=TODAY)

    assert "unknown category" in result
    assert store.view().transaction("t1").category is None
    store.close()


def test_create_rule_and_retro_apply_through_the_tool(tmp_path):
    store = _store(tmp_path, ai_writes=True)

    result = execute_tool(store, "create_rule",
                          {"pattern": "MYSTERY SHOP", "category": "Shopping"},
                          today=TODAY)

    assert '"ok": true' in result
    assert store.view().transaction("t1").category == "Shopping"
    assert store.doc.rules[0].name.startswith("AI:")
    store.close()


def test_sql_in_the_same_turn_sees_an_earlier_tool_edit(tmp_path):
    store = _store(tmp_path, ai_writes=True)
    provider = FakeProvider([
        AssistantTurn("", tool_calls=[
            ToolCall("c1", "set_category",
                     {"transaction_id": "t1", "category": "Housing"}),
            ToolCall("c2", "query_sql",
                     {"sql": "SELECT category FROM transactions WHERE id = 't1'"}),
        ]),
        AssistantTurn("Housing."),
    ])

    chat.send(store, "categorise and check", provider=provider, today=TODAY, now=NOW)

    tool_results = [message.content for message in store.doc.messages
                    if message.role == "tool"]
    assert '"category": "Housing"' in tool_results[1]
    store.close()


def test_a_note_and_a_summary_are_written(tmp_path):
    store = _store(tmp_path, ai_writes=True)

    assert '"ok": true' in execute_tool(
        store, "add_note", {"transaction_id": "t1", "note": "weekly"},
        today=TODAY)
    assert store.view().transaction("t1").note == "weekly"

    result = execute_tool(store, "write_summaries", {}, today=TODAY)
    assert "FY2026-27" in result
    store.close()


def test_history_drops_an_incomplete_round_and_merges_consecutive_users(tmp_path):
    store = _store(tmp_path)
    store.doc.messages.extend([
        ChatMessage(id="m1", role="assistant", content="orphan"),
        ChatMessage(id="m2", role="user", content="hello"),
        ChatMessage(id="m3", role="user", content="again"),
        ChatMessage(id="m4", role="assistant", content="",
                    tool_calls=[{"id": "c1", "name": "x", "arguments": {}}]),
        ChatMessage(id="m5", role="tool", content="{}",
                    tool_calls=[{"tool_call_id": "c1", "name": "x"}]),
    ])

    history = chat.load_history(store)

    assert history == [{"role": "user", "content": "hello\n\nagain"}]
    store.close()


class BoomProvider:
    name = "boom"

    def complete(self, **kwargs):
        raise RuntimeError("offline")

    def classify(self, transactions, categories):
        return []


def test_a_failed_provider_call_does_not_leave_two_user_turns(tmp_path):
    store = _store(tmp_path)
    with pytest.raises(RuntimeError):
        chat.send(store, "first", provider=BoomProvider(), today=TODAY, now=NOW)

    provider = FakeProvider([AssistantTurn("second answer")])
    chat.send(store, "second", provider=provider, today=TODAY, now=NOW)

    sent = provider.calls[0]["messages"]
    assert [message["role"] for message in sent] == ["user"]
    assert sent[0]["content"] == "first\n\nsecond"
    store.close()


def test_the_last_tool_round_gets_a_final_answer_call(tmp_path):
    store = _store(tmp_path)
    turns = [AssistantTurn("", tool_calls=[ToolCall(f"c{i}", "get_finance_context", {})])
             for i in range(8)]
    turns.append(AssistantTurn("Here is the answer."))
    provider = FakeProvider(turns)

    result = chat.send(store, "go", provider=provider, today=TODAY, now=NOW)

    assert result["reply"] == "Here is the answer."
    assert len(provider.calls) == 9
    assert provider.calls[-1]["tools"] is None
    store.close()


def test_a_mid_turn_query_does_not_leave_a_dangling_tool_call_on_disk(tmp_path):
    store = _store(tmp_path, ai_writes=True)
    provider = FakeProvider([
        AssistantTurn("", tool_calls=[
            ToolCall("c1", "set_category",
                     {"transaction_id": "t1", "category": "Housing"}),
            ToolCall("c2", "query_sql",
                     {"sql": "SELECT category FROM transactions WHERE id = 't1'"}),
        ]),
        AssistantTurn("done"),
    ])

    chat.send(store, "go", provider=provider, today=TODAY, now=NOW)
    store.close()

    reloaded = Store.load(tmp_path)
    assert not any(message.role == "assistant" and message.tool_calls
                   for message in reloaded.doc.messages)
    reloaded.close()


def test_clear_removes_the_transcript(tmp_path):
    store = _store(tmp_path)
    chat.send(store, "hello", provider=FakeProvider([AssistantTurn("hi")]),
              today=TODAY, now=NOW)

    assert chat.clear(store) == 2
    assert store.doc.messages == []
    store.close()


def test_the_tool_catalogue_has_twenty_seven_tools():
    names = {spec.name for spec in TOOL_SPECS}
    assert len(TOOL_SPECS) == 29
    assert names >= {
        "get_finance_context", "search_transactions", "set_category",
        "create_rule", "query_sql", "write_summaries", "list_notes", "read_note",
        "create_note", "append_to_note", "add_expense", "create_custom_tile",
        "list_custom_tiles", "run_custom_tile", "late_payments", "settle_bill",
        "list_audit", "read_tile"}
    # Delegation is an MCP/API entry point, never a tool the finance model can call.
    assert "ask_finance_assistant" not in names


def _bill_store(tmp_path, **settings):
    settings.setdefault("ai_writes", True)
    settings.setdefault("ai_confirm", False)
    store = Store(data_dir=tmp_path, doc=StoreDocument(
        accounts=[Account(id="a_1", name="Everyday", kind="transaction",
                          balance=100.0, currency="AUD")],
        items=[Item(id="d_rent", name="Rent", type=EXPENSE, amount=520.0,
                    start=date(2026, 10, 1), category="Housing",
                    recurrence={"rrule": "FREQ=MONTHLY;BYMONTHDAY=1"})],
        transactions=[
            Transaction(id="t_rent", date=date(2026, 10, 3), amount=-520.0,
                        description="RENT PAYMENT", merchant="Rent", account="a_1"),
        ],
    ), settings=Settings(**settings))
    return store


def test_late_payments_finds_overdue_bills_and_candidates(tmp_path):
    store = _bill_store(tmp_path)

    payload = json.loads(execute_tool(store, "late_payments", {"days": 60},
                                      today=TODAY))

    assert payload["total"] >= 1
    rent = payload["items"][0]
    assert rent["item_id"] == "d_rent"
    assert rent["candidates"][0]["id"] == "t_rent"
    store.close()


def test_settle_bill_marks_the_occurrence_paid_and_audits_it(tmp_path):
    store = _bill_store(tmp_path)

    payload = json.loads(execute_tool(store, "settle_bill", {
        "item_id": "d_rent", "date": "2026-10-01", "action": "paid",
        "transaction_id": "t_rent", "note": "landed late",
    }, today=TODAY, now=NOW))

    item = store.view().item("d_rent")
    assert payload["ok"] is True and payload["paid"] is True
    assert date(2026, 10, 1) in item.paid
    assert item.overrides[date(2026, 10, 1)]["note"] == "landed late"
    assert store.doc.audit[-1].action == "settle_bill"
    store.close()


def test_settle_bill_can_reschedule_or_skip(tmp_path):
    store = _bill_store(tmp_path)

    execute_tool(store, "settle_bill", {
        "item_id": "d_rent", "date": "2026-10-01", "action": "reschedule",
        "new_date": "2026-10-05",
    }, today=TODAY, now=NOW)
    execute_tool(store, "settle_bill", {
        "item_id": "d_rent", "date": "2026-11-01", "action": "skip",
    }, today=TODAY, now=NOW)

    item = store.view().item("d_rent")
    assert item.overrides[date(2026, 10, 1)]["due"] == date(2026, 10, 5)
    assert date(2026, 11, 1) in item.cancelled
    store.close()


def test_settle_bill_respects_the_write_switch(tmp_path):
    store = _bill_store(tmp_path, ai_writes=False)

    payload = json.loads(execute_tool(store, "settle_bill", {
        "item_id": "d_rent", "date": "2026-10-01", "action": "paid",
    }, today=TODAY))

    assert "error" in payload
    assert store.view().item("d_rent").paid == []
    store.close()


def test_settle_bill_refuses_a_date_that_is_not_an_occurrence(tmp_path):
    store = _bill_store(tmp_path)

    payload = json.loads(execute_tool(store, "settle_bill", {
        "item_id": "d_rent", "date": "2026-10-02", "action": "paid",
    }, today=TODAY))

    assert "error" in payload
    store.close()


def test_a_custom_tile_is_validated_saved_and_audited(tmp_path):
    store = _store(tmp_path)
    store.save()

    payload = json.loads(execute_tool(store, "create_custom_tile", {
        "title": "Transaction count",
        "sql": "SELECT COUNT(*) AS n FROM transactions",
        "kind": "metric", "value_column": "n",
    }, today=TODAY, now=NOW))

    assert payload["ok"] is True
    assert payload["preview"] == 1
    tile = store.doc.custom_tiles[0]
    assert tile.title == "Transaction count" and tile.kind == "metric"
    assert store.doc.audit[-1].action == "create_custom_tile"

    listed = json.loads(execute_tool(store, "list_custom_tiles", {}, today=TODAY))
    run = json.loads(execute_tool(store, "run_custom_tile",
                                  {"tile_id": tile.id}, today=TODAY))
    assert listed[0]["id"] == tile.id
    assert run["data"]["value"] == 1.0
    store.close()


def test_a_bad_custom_tile_is_refused_before_it_is_saved(tmp_path):
    store = _store(tmp_path)
    store.save()

    payload = json.loads(execute_tool(store, "create_custom_tile", {
        "title": "Bad", "sql": "SELECT nope FROM nowhere",
    }, today=TODAY))

    assert "error" in payload
    assert store.doc.custom_tiles == []
    store.close()


def test_custom_tiles_respect_the_write_switch(tmp_path):
    store = _store(tmp_path, ai_writes=False)

    payload = json.loads(execute_tool(store, "create_custom_tile", {
        "title": "X", "sql": "SELECT 1 AS n",
    }, today=TODAY))

    assert "error" in payload
    assert store.doc.custom_tiles == []
    store.close()


def test_add_expense_creates_a_plan_item_and_audits_it(tmp_path):
    store = _store(tmp_path)

    payload = json.loads(execute_tool(store, "add_expense", {
        "name": "Rent", "amount": 520.0, "start": "2026-11-01",
        "recurrence": "FREQ=MONTHLY;BYMONTHDAY=1", "category": "Housing",
        "subscription": True,
    }, today=TODAY, now=NOW))

    item = store.doc.items[0]
    assert payload["ok"] is True
    assert item.name == "Rent" and item.amount == 520.0
    assert item.recurrence == {"rrule": "FREQ=MONTHLY;BYMONTHDAY=1"}
    assert item.category == "Housing" and item.subscription is True
    assert store.doc.audit[-1].action == "add_expense"
    store.close()


def test_add_expense_respects_the_write_switch(tmp_path):
    store = _store(tmp_path, ai_writes=False)

    result = json.loads(execute_tool(store, "add_expense",
                                     {"name": "Rent", "amount": 520.0},
                                     today=TODAY))

    assert "error" in result
    assert store.doc.items == []
    store.close()


def test_add_expense_refuses_a_recurrence_without_freq(tmp_path):
    store = _store(tmp_path)

    result = json.loads(execute_tool(store, "add_expense", {
        "name": "Rent", "amount": 520.0, "recurrence": "monthly",
    }, today=TODAY))

    assert "error" in result
    assert store.doc.items == []
    store.close()


def test_notes_can_be_created_appended_and_read(tmp_path):
    store = _store(tmp_path)
    created = json.loads(execute_tool(store, "create_note",
                                      {"title": "Trip", "body": "Day 1"},
                                      today=TODAY, now=NOW))
    note_id = created["note_id"]

    appended = json.loads(execute_tool(store, "append_to_note",
                                       {"note_id": note_id, "text": "**Day 2**"},
                                       today=TODAY, now=NOW))
    read = json.loads(execute_tool(store, "read_note", {"note_id": note_id},
                                   today=TODAY))
    listed = json.loads(execute_tool(store, "list_notes", {}, today=TODAY))

    assert appended["ok"] is True
    assert read["title"] == "Trip"
    assert "Day 1" in read["body"] and "**Day 2**" in read["body"]
    assert listed[0]["id"] == note_id
    store.close()


def test_notes_respect_the_write_switch(tmp_path):
    store = _store(tmp_path, ai_writes=False)

    result = json.loads(execute_tool(store, "create_note", {"title": "x"},
                                     today=TODAY))

    assert "error" in result
    assert store.doc.notes == []
    store.close()


def test_every_write_is_audited(tmp_path):
    store = _store(tmp_path)
    execute_tool(store, "set_category",
                 {"transaction_id": "t1", "category": "Housing"},
                 today=TODAY, now=NOW, actor="ai")
    execute_tool(store, "create_note", {"title": "Note"}, today=TODAY, now=NOW,
                 actor="mcp")

    entries = json.loads(execute_tool(store, "list_audit", {}, today=TODAY))

    assert [(entry["actor"], entry["action"]) for entry in entries] == [
        ("mcp", "create_note"), ("ai", "set_category")]
    store.close()


def test_read_tile_exposes_the_hook_registry_and_data(tmp_path):
    store = _store(tmp_path)

    catalogue = json.loads(execute_tool(store, "read_tile", {}, today=TODAY))
    data = json.loads(execute_tool(store, "read_tile", {"hook_id": "notepad"},
                                   today=TODAY))

    assert "notepad" in catalogue["hooks"] and "audit_log" in catalogue["hooks"]
    assert data["hook"] == "notepad"
    assert data["period"] == ["2026-11-01", "2026-11-30"]
    assert data["data"]["note"] == "0 tabs"
    store.close()


def test_read_tile_applies_account_scope(tmp_path):
    store = Store(data_dir=tmp_path, doc=StoreDocument(accounts=[
        Account(id="a_1", name="Everyday", kind="transaction", balance=100.0,
                currency="AUD"),
        Account(id="a_2", name="Savings", kind="savings", balance=50.0,
                currency="AUD"),
    ]), settings=Settings())

    data = json.loads(execute_tool(store, "read_tile", {
        "hook_id": "net_worth", "config": {"account": "a_2"}}, today=TODAY))

    assert data["data"]["value"] == 50.0
    store.close()


def test_every_table_is_readable_through_query_sql(tmp_path):
    from finance_tool.store import db as dbm

    store = _store(tmp_path)
    store.save()

    every_table = list(dbm.TABLES) + [dbm.SETTINGS_TABLE, dbm.CANVAS_TABLE]
    for table in every_table:
        result = json.loads(execute_tool(store, "query_sql",
                                         {"sql": f'SELECT * FROM "{table}" LIMIT 1'},
                                         today=TODAY))
        assert "error" not in result, (table, result)
    store.close()


def test_a_tool_switched_off_is_rejected_even_with_writes_on(tmp_path):
    store = _store(tmp_path, ai_writes=True, ai_confirm=False)
    store.settings.ai_tools_off = ["set_category"]

    result = json.loads(execute_tool(store, "set_category",
                                     {"transaction_id": "t1", "category": "Housing"},
                                     today=TODAY))

    assert "turned off" in result["error"]
    assert store.doc.transactions[0].category is None
    store.close()


def test_a_catastrophic_regex_rule_is_refused(tmp_path):
    store = _store(tmp_path)

    result = json.loads(execute_tool(store, "create_rule", {
        "pattern": "(a+)+$", "category": "Housing", "match_type": "regex",
    }, today=TODAY))

    assert "unsafe" in result["error"]
    assert store.doc.rules == []
    store.close()


def _auto_store(tmp_path):
    store = _store(tmp_path)
    store.doc.items.append(Item(id="i1", name="Netflix", type=EXPENSE, amount=15.99,
                                start=date(2026, 1, 1), recurrence={"rrule": "FREQ=MONTHLY"}))
    return store


def test_save_goal_creates_then_updates_by_name(tmp_path):
    store = _auto_store(tmp_path)
    first = json.loads(execute_tool(store, "save_goal", {"name": "Japan", "target": 5000}, today=TODAY))
    assert first["saved"] == 0
    second = json.loads(execute_tool(store, "save_goal", {"name": "japan", "saved": 750}, today=TODAY))
    assert second["goal_id"] == first["goal_id"] and second["target"] == 5000 and second["saved"] == 750
    assert len(store.doc.goals) == 1
    for bad in ({"name": "New"}, {"name": "Japan"}, {"name": "Japan", "target": -1},
                {"name": "Japan", "saved": float("nan")}):
        assert "error" in json.loads(execute_tool(store, "save_goal", bad, today=TODAY))


def test_update_bill_changes_a_price_and_refuses_nonsense(tmp_path):
    store = _auto_store(tmp_path)
    out = json.loads(execute_tool(store, "update_bill", {"item_id": "i1", "amount": 22.99}, today=TODAY))
    old, new = store.doc.items
    # What already fell due keeps the old price; the new one starts at the next due date.
    # The live half keeps the id, so the next change still reaches the bill.
    assert out["amount"] == 22.99 and out["item_id"] == new.id == "i1" and old.id != "i1"
    assert old.amount == 15.99 and old.end == new.start - timedelta(days=1) and new.start >= TODAY
    for bad in ({"item_id": "nope", "amount": 1}, {"item_id": "i1"}, {"item_id": "i1", "amount": 0},
                {"item_id": "i1", "end": "2025-01-01"}, {"item_id": "i1", "end": "soon"}):
        assert "error" in json.loads(execute_tool(store, "update_bill", bad, today=TODAY))


def test_stop_discards_what_the_model_asked_for(tmp_path):
    store = _auto_store(tmp_path)
    pressed = []

    class Stopper(FakeProvider):
        def complete(self, **kw):
            pressed.append(True)          # Stop arrives while the model is thinking
            return super().complete(**kw)

    provider = Stopper([AssistantTurn("", tool_calls=[
        ToolCall("c1", "save_goal", {"name": "Japan", "target": 5000})])])
    out = chat.send(store, "make a goal", provider=provider, today=TODAY,
                    should_stop=lambda: bool(pressed))
    assert out["reply"] == chat.STOPPED and not store.doc.goals
    assert [m.role for m in store.doc.messages] == ["user", "assistant"]


def test_a_stop_between_tools_leaves_a_transcript_that_can_be_replayed(tmp_path):
    store = _auto_store(tmp_path)
    calls = [ToolCall("c1", "save_goal", {"name": "A", "target": 1}),
             ToolCall("c2", "save_goal", {"name": "B", "target": 1})]
    chat.send(store, "two goals", provider=FakeProvider([AssistantTurn("", tool_calls=calls)]),
              today=TODAY, should_stop=lambda: bool(store.doc.goals))
    assert [g.name for g in store.doc.goals] == ["A"]
    assert [m.role for m in store.doc.messages] == ["user", "assistant", "tool", "tool", "assistant"]
    assert [m["role"] for m in chat.load_history(store)] == ["user", "assistant", "tool", "tool", "assistant"]


def test_labels_read_as_sentences_and_never_raise(tmp_path):
    view = _auto_store(tmp_path).view()
    assert describe(view, "update_bill", {"item_id": "i1", "amount": 22.99}, old_word="now") == (
        "Change “Netflix”: amount $15.99 → $22.99 from the next due date")
    assert describe(view, "search_transactions", {"query": "uber"}) == "Searched transactions for “uber”"
    assert describe(view, "upcoming_expenses", {"days": "lots"}) == "Upcoming expenses"
    assert describe(view, "brand_new_tool", None) == "Brand new tool"


def test_every_tool_has_a_plain_description_for_the_user():
    parts = (Path(__file__).parents[1] / "frontend/src/assistant/parts.ts").read_text(encoding="utf-8")
    assert not [spec.name for spec in TOOL_SPECS if f"\n  {spec.name}: " not in parts]


def test_the_approval_line_says_what_will_really_happen(tmp_path):
    store = _auto_store(tmp_path)
    view = store.view()
    settle = {"item_id": "i1", "date": "2026-01-01"}
    assert describe(view, "settle_bill", settle | {"action": " Skip "}).startswith("Skip “Netflix”")
    assert "Mark paid" not in describe(view, "settle_bill", settle | {"action": "cancel"})
    assert "error" in json.loads(execute_tool(store, "settle_bill", settle | {"action": "cancel"}, today=TODAY))
    assert "the pattern" in describe(view, "create_rule", {"pattern": "a", "match_type": "REGEX"})
    assert "every day" in describe(view, "add_expense", {"name": "x", "amount": 1, "recurrence": "FREQ=DAILY"})
    assert "every 2 weeks, 6 times" in describe(
        view, "add_expense", {"name": "x", "amount": 1, "recurrence": "FREQ=WEEKLY;INTERVAL=2;COUNT=6"})
    long = "A very long goal name that goes past the forty character cut"
    execute_tool(store, "save_goal", {"name": long, "target": 10000}, today=TODAY)
    assert describe(view := store.view(), "save_goal", {"name": long, "target": 100}, old_word="now").startswith("Update goal")
    execute_tool(store, "save_goal", {"name": "Japan trip", "target": 6000}, today=TODAY)
    execute_tool(store, "save_goal", {"name": "Japan  trip", "target": 100}, today=TODAY)
    assert len(store.doc.goals) == 2


def test_a_price_change_keeps_the_end_of_a_counted_series_and_refuses_the_impossible(tmp_path):
    store = _auto_store(tmp_path)
    plan = Item(id="i2", name="Laptop", type=EXPENSE, amount=100, start=date(TODAY.year, 1, 1),
                recurrence={"rrule": "FREQ=MONTHLY;COUNT=12"})
    ended = Item(id="i3", name="Gym", type=EXPENSE, amount=30, start=date(2025, 1, 1),
                 end=date(2025, 6, 1), recurrence={"rrule": "FREQ=MONTHLY"})
    store.doc.items.extend([plan, ended])
    today = date(TODAY.year, 6, 15)
    execute_tool(store, "update_bill", {"item_id": "i2", "amount": 120}, today=today)
    assert store.doc.items[-1].end == date(TODAY.year, 12, 1)
    assert "error" in json.loads(execute_tool(store, "update_bill", {"item_id": "i3", "amount": 40}, today=today))
    store.doc.items[0].paid = [date(2026, 3, 1)]
    for bad in ({"item_id": "i1", "end": "2026-02-01"}, {"item_id": "i1", "amount": 0.001}):
        assert "error" in json.loads(execute_tool(store, "update_bill", bad, today=today))
    assert "error" in json.loads(execute_tool(store, "add_expense", {"name": "x", "amount": 0.001}, today=today))


def test_a_provider_error_after_a_change_keeps_the_record(tmp_path):
    store = _auto_store(tmp_path)

    class FailsSecond(FakeProvider):
        def complete(self, **kw):
            if not self.turns:
                raise LLMError("rate limited")
            return super().complete(**kw)

    provider = FailsSecond([AssistantTurn("", tool_calls=[
        ToolCall("c1", "save_goal", {"name": "Japan", "target": 5000})])])
    out = chat.send(store, "make a goal", provider=provider, today=TODAY)
    assert "rate limited" in out["reply"] and len(store.doc.goals) == 1
    assert [m.role for m in store.doc.messages] == ["user", "assistant", "tool", "assistant"]
    with pytest.raises(LLMError):          # nothing done yet: the caller offers to resend
        chat.send(store, "again", provider=FailsSecond([]), today=TODAY)


def test_stop_does_not_wait_for_the_provider_or_resend_after_its_error(tmp_path):
    store = _auto_store(tmp_path)
    release, pressed = threading.Event(), threading.Event()

    class Slow(FakeProvider):
        def complete(self, **kw):
            pressed.set()
            release.wait(5)
            raise LLMError("timed out")

    started = time.monotonic()
    out = chat.send(store, "slow one", provider=Slow([]), today=TODAY, should_stop=pressed.is_set)
    release.set()
    assert out["reply"] == chat.STOPPED and time.monotonic() - started < 3
    assert [m.role for m in store.doc.messages] == ["user", "assistant"]


def test_a_stopped_run_leaves_a_cleared_chat_empty(tmp_path):
    store = _auto_store(tmp_path)
    pressed = []

    class Clears(FakeProvider):
        def complete(self, **kw):
            chat.clear(store)
            pressed.append(True)
            return super().complete(**kw)

    chat.send(store, "hi", provider=Clears([AssistantTurn("x")]), today=TODAY,
              should_stop=lambda: bool(pressed))
    assert store.doc.messages == []


def test_only_this_computer_counts_as_local():
    assert chat.is_local("ollama", "") and chat.is_local("ollama", "http://localhost:11434")
    assert chat.is_local("ollama", "127.0.0.1:11434") and chat.is_local("openai", "http://[::1]:8000/v1")
    assert not chat.is_local("ollama", "https://gpu-box.example.ts.net")
    assert not chat.is_local("anthropic", "")


def test_a_price_change_then_a_stop_date_never_counts_a_bill_twice(tmp_path):
    store = _auto_store(tmp_path)
    store.doc.goals.append(Goal(id="g1", name="Trip", target=1000, linked_def_ids=["i1"]))
    today = date(TODAY.year, 6, 15)
    store.doc.items[0].paid = [date(TODAY.year, 7, 1)]          # July paid in advance
    execute_tool(store, "update_bill", {"item_id": "i1", "amount": 20}, today=today)
    execute_tool(store, "update_bill", {"item_id": "i1", "end": f"{TODAY.year}-10-15"}, today=today)
    old = next(item for item in store.doc.items if item.id != "i1")
    live = next(item for item in store.doc.items if item.id == "i1")
    assert (old.amount, old.end) == (15.99, date(TODAY.year, 7, 31))
    assert (live.amount, live.start, live.end) == (20, date(TODAY.year, 8, 1), date(TODAY.year, 10, 15))
    assert sorted(store.doc.goals[0].linked_def_ids) == sorted([old.id, "i1"])
    view = store.view()
    assert "(FREQ=WEEKLY;BYDAY=MO,WE)" in describe(
        view, "add_expense", {"name": "x", "amount": 1, "recurrence": "FREQ=WEEKLY;BYDAY=MO,WE"})
