"""The link-shared Google Sheets feed: link handling, CSV mapping and the sync route."""

import pytest

from finance_tool import webapp
from finance_tool.demo import TODAY, demo_store
from finance_tool.engine import sheets

CSV = (
    "Transaction ID,Date,Description,Amount,Currency,Direction,Category,Merchant,Account,Status\n"
    "t1,2026-03-05,Harbour Cafe,45.50,aud,debit,FOOD_AND_DRINK,Harbour Cafe,Everyday,posted\n"
    "t2,06/03/2026,Salary,2500.00,aud,credit,,,Everyday,posted\n"
    "t3,2026-03-07,Pending thing,10.00,aud,debit,,,Everyday,pending\n"
    "t4,not-a-date,Broken,1.00,aud,debit,,,Everyday,posted\n"
)


class FakeTransport:
    def __init__(self, text: str = CSV):
        self.text = text
        self.calls = 0

    def fetch(self, url: str) -> sheets.SheetResponse:
        self.calls += 1
        return sheets.SheetResponse(200, self.text.encode("utf-8"))


@pytest.fixture
def store(tmp_path):
    made = demo_store(TODAY, data_dir=tmp_path)
    made.save()
    yield made
    made.close()


# ------------------------------------------------------------------------- links


def test_a_sheet_link_becomes_a_csv_export_with_its_tab():
    assert sheets.export_url(
        "https://docs.google.com/spreadsheets/d/abc123/edit#gid=456"
    ) == "https://docs.google.com/spreadsheets/d/abc123/export?format=csv&gid=456"


def test_a_link_without_a_tab_reads_the_first_sheet():
    assert sheets.export_url(
        "https://docs.google.com/spreadsheets/d/abc123/edit"
    ).endswith("/export?format=csv&gid=0")


def test_plain_http_and_other_hosts_are_refused():
    for bad in ("http://docs.google.com/spreadsheets/d/x/edit",
                "https://example.com/spreadsheets/d/x/edit",
                "not a link"):
        with pytest.raises(sheets.SheetError):
            sheets.export_url(bad)


# ---------------------------------------------------------------------- parsing


def test_redbark_s_columns_map_to_rows():
    rows, unreadable = sheets.parse_csv(CSV)

    assert unreadable == 1                       # t4 has no readable date
    assert [row.transaction_id for row in rows] == ["t1", "t2", "t3"]
    assert rows[0].amount == -45.5               # debit direction applies the sign
    assert rows[0].posted.isoformat() == "2026-03-05"
    assert rows[0].merchant == "Harbour Cafe"
    assert rows[1].amount == 2500.0
    assert rows[1].posted.isoformat() == "2026-03-06"
    assert rows[2].pending


def test_a_sheet_without_the_required_columns_is_refused():
    with pytest.raises(sheets.SheetError, match="Date, Amount and Account"):
        sheets.parse_csv("When,What\n2026-03-05,Coffee\n")


def test_an_empty_sheet_is_a_clear_error():
    with pytest.raises(sheets.SheetError, match="empty"):
        sheets.parse_csv("")


# ------------------------------------------------------------------------ fetch


def test_pending_rows_are_skipped_unless_enabled(store):
    rows, _ = sheets.parse_csv(CSV)

    without = sheets.build_fetch(store, rows, include_pending=False)
    kept = sheets.build_fetch(store, rows, include_pending=True)

    assert without.skipped_pending == 1
    assert len(without.accounts[0].transactions) == 2
    assert len(kept.accounts[0].transactions) == 3


def test_an_existing_account_is_reused_not_duplicated(store):
    before = len(store.view().accounts)
    rows, _ = sheets.parse_csv(CSV)

    fetched = sheets.build_fetch(store, rows, include_pending=False)
    outcome = sheets.run_sheet_sync(
        store, url="https://docs.google.com/spreadsheets/d/abc/edit",
        today=TODAY, include_pending=False, transport=FakeTransport())

    assert outcome.result.ok
    assert outcome.changed
    assert len(store.view().accounts) == before
    assert fetched.accounts[0].name == "Everyday"


def test_a_refresh_imports_once_and_an_unchanged_sheet_is_a_no_op(store):
    transport = FakeTransport()
    first = sheets.run_sheet_sync(
        store, url="https://docs.google.com/spreadsheets/d/abc/edit",
        today=TODAY, include_pending=False, transport=transport)
    assert first.result.imported == 2
    assert first.digest

    second = sheets.run_sheet_sync(
        store, url="https://docs.google.com/spreadsheets/d/abc/edit",
        today=TODAY, include_pending=False, digest=first.digest, transport=transport)
    assert second.changed is False
    assert second.result.imported == 0
    assert transport.calls == 2            # it still fetched and hashed the sheet

    # Even when the sheet is re-imported, the rows must not duplicate.
    third = sheets.run_sheet_sync(
        store, url="https://docs.google.com/spreadsheets/d/abc/edit",
        today=TODAY, include_pending=False, transport=transport)
    assert third.result.imported == 0


# ----------------------------------------------------------------------- the route


@pytest.fixture
def server(tmp_path):
    def factory():
        made = demo_store(TODAY, data_dir=tmp_path)
        made.save()
        return made

    srv = webapp.Server(tmp_path, port=0, today=TODAY, store_factory=factory)
    yield srv
    srv.close()


def test_a_bad_sheet_link_is_refused_by_settings(server):
    status, out = server.dispatch("PATCH", "/api/settings", {
        "sheets_url": "http://example.com/sheet"})
    assert status == 400
    assert "https://docs.google.com" in out["error"]


def test_the_sync_route_refreshes_an_enabled_sheet(server, monkeypatch):
    transport = FakeTransport()
    monkeypatch.setattr(sheets, "UrllibSheetTransport", lambda: transport)
    server.dispatch("PATCH", "/api/settings", {
        "sheets_enabled": True,
        "sheets_url": "https://docs.google.com/spreadsheets/d/abc/edit"})

    status, out = server.dispatch("POST", "/api/sync", None)

    assert status == 200, out
    assert out["ok"] is True
    assert out["imported"] == 2
    assert out["at"]

    status, out = server.dispatch("POST", "/api/sync", None)
    assert status == 200, out
    assert out["imported"] == 0
    assert "no changes" in out["text"]

    status, boot = server.dispatch("GET", "/api/bootstrap", None)
    assert boot["settings"]["feed_last_sync"]


def test_the_sync_route_says_when_nothing_is_enabled(server):
    status, out = server.dispatch("POST", "/api/sync", None)

    assert status == 200
    assert out["ok"] is False
    assert "No feed is enabled" in out["text"]
