"""MCP server so Claude Desktop / Claude Code can query the ledger directly (§24).

Run:  python -m finance_tool.mcp_server
Register it in Claude Desktop's config as a stdio server with that command.

The server needs the optional ``mcp`` extra. Writes go through the same tools and the
same ``ai_writes`` switch as the in-app assistant, and are saved immediately because an
MCP client cannot see the app's in-memory store.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from finance_tool import query as sqlquery
from finance_tool.assistant import chat
from finance_tool.assistant.tools import WRITE_TOOLS, execute_tool
from finance_tool.llm.factory import get_provider, provider_status
from finance_tool.store.secrets import load_secrets
from finance_tool.store.store import Store


def create_server(store: Store | None = None, *, today: date | None = None,
                  data_dir=None):
    try:
        # mcp 1.x ships FastMCP; the 2.x line moved it to mcp.server.mcpserver.
        from mcp.server.fastmcp import FastMCP as MCPServer
    except ImportError:
        try:
            from mcp.server.mcpserver import MCPServer
        except ImportError as exc:  # pragma: no cover - depends on the optional extra
            raise ImportError(
                "the MCP server needs the 'mcp' extra: pip install gridfinance[mcp]"
            ) from exc

    # A Store is bound to the thread that opened its SQLite connection, and mcp 2.x runs
    # handlers on worker threads. With no injected store, each call opens and closes its
    # own — the DB is the shared state.
    active = store
    day = today or date.today()
    server = MCPServer("gridfinance")

    def run(tool: str, **arguments) -> str:
        write = tool in WRITE_TOOLS
        target = active if active is not None else Store.load(data_dir, create=write)
        try:
            # Snapshot only a write that will apply now; a queued proposal changes nothing,
            # and a looping client must not fill backups/ with identical revisions.
            if (write and target.settings.ai_writes and not target.settings.ai_confirm
                    and target.data_dir is not None):
                try:
                    target.revision("before-ai")
                except Exception:
                    pass             # a scratch or read-only store has no history
            result = execute_tool(target, tool, arguments, today=day, actor="mcp")
            if write:
                try:
                    payload = json.loads(result)
                except ValueError:
                    payload = {}
                if payload.get("ok") or payload.get("pending_approval"):
                    # A queued proposal is durable too; a restart must not lose it.
                    target.save()
            return result
        except Exception as exc:
            return json.dumps({"error": str(exc)})
        finally:
            if active is None:
                target.close()

    @server.tool()
    def get_finance_context() -> str:
        """Balances, recent spending, top merchants and outstanding review items."""
        return run("get_finance_context")

    @server.tool()
    def search_transactions(query: str | None = None, start: str | None = None,
                            end: str | None = None, category: str | None = None,
                            account: str | None = None, limit: int = 50) -> str:
        """Find transactions. Dates are ISO YYYY-MM-DD. Returns JSON."""
        arguments = {key: value for key, value in {
            "query": query, "start": start, "end": end,
            "category": category, "account": account}.items() if value}
        arguments["limit"] = limit
        return run("search_transactions", **arguments)

    @server.tool()
    def get_spending_summary(start: str | None = None, end: str | None = None) -> str:
        """Totals by category, merchant and month for a date range."""
        return run("get_spending_summary", start=start, end=end)

    @server.tool()
    def list_uncategorised(limit: int = 40) -> str:
        """Transactions that have no category yet."""
        return run("list_uncategorised", limit=limit)

    @server.tool()
    def list_review_items() -> str:
        """Questions waiting for the user about ambiguous transactions."""
        return run("list_review_items")

    @server.tool()
    def list_categories() -> str:
        """All available category names."""
        return run("list_categories")

    @server.tool()
    def set_category(transaction_id: str, category: str) -> str:
        """Assign a category to one transaction."""
        return run("set_category", transaction_id=transaction_id, category=category)

    @server.tool()
    def create_rule(pattern: str, category: str, match_type: str = "contains") -> str:
        """Create a categorisation rule; also applies it to matching history."""
        return run("create_rule", pattern=pattern, category=category,
                   match_type=match_type)

    @server.tool()
    def add_note(transaction_id: str, note: str) -> str:
        """Attach a note to a transaction."""
        return run("add_note", transaction_id=transaction_id, note=note)

    @server.tool(description="Run a read-only SQL SELECT against the ledger. Schema:\n\n"
                 + sqlquery.SCHEMA_DOC)
    def query_sql(sql: str, limit: int = 200) -> str:
        return run("query_sql", sql=sql, limit=limit)

    @server.tool()
    def list_recurring() -> str:
        """Detected subscriptions and recurring payments."""
        return run("list_recurring")

    @server.tool()
    def upcoming_expenses(days: int = 30) -> str:
        """Recurring payments due within the next N days."""
        return run("upcoming_expenses", days=days)

    @server.tool()
    def write_summaries() -> str:
        """Write the markdown summary for each financial year that has transactions."""
        return run("write_summaries")

    @server.tool()
    def read_profile() -> str:
        """The user's life/finance profile notes."""
        return run("read_profile")

    @server.tool()
    def append_to_profile(text: str) -> str:
        """Add a durable fact about the user's finances to their profile."""
        return run("append_to_profile", text=text)

    @server.tool()
    def list_notes() -> str:
        """The notepad tabs, with ids and previews."""
        return run("list_notes")

    @server.tool()
    def read_note(note_id: str) -> str:
        """One notepad tab in full, as markdown."""
        return run("read_note", note_id=note_id)

    @server.tool()
    def create_note(title: str | None = None, body: str | None = None) -> str:
        """Create a notepad tab; the body is markdown."""
        return run("create_note", title=title, body=body)

    @server.tool()
    def append_to_note(note_id: str, text: str) -> str:
        """Append markdown to a notepad tab, keeping what is there."""
        return run("append_to_note", note_id=note_id, text=text)

    @server.tool()
    def add_expense(name: str, amount: float, start: str | None = None,
                    recurrence: str | None = None, category: str = "",
                    due: str | None = None, subscription: bool = False) -> str:
        """Add an upcoming expense to the plan; amount is a positive magnitude."""
        return run("add_expense", name=name, amount=amount, start=start,
                   recurrence=recurrence, category=category, due=due,
                   subscription=subscription)

    @server.tool()
    def create_custom_tile(title: str, sql: str, kind: str = "metric",
                           value_column: str = "", label_column: str = "",
                           x_column: str = "", y_column: str = "",
                           unit: str = "") -> str:
        """Define a tile from one read-only SELECT; the definition is validated."""
        return run("create_custom_tile", title=title, sql=sql, kind=kind,
                   value_column=value_column, label_column=label_column,
                   x_column=x_column, y_column=y_column, unit=unit)

    @server.tool()
    def list_custom_tiles() -> str:
        """The custom tiles and the query each one runs."""
        return run("list_custom_tiles")

    @server.tool()
    def run_custom_tile(tile_id: str) -> str:
        """Run one custom tile's query and return its tile data."""
        return run("run_custom_tile", tile_id=tile_id)

    @server.tool()
    def late_payments(days: int = 30, limit: int = 20) -> str:
        """Overdue plan expenses and candidate transactions that may have settled them."""
        return run("late_payments", days=days, limit=limit)

    @server.tool()
    def settle_bill(item_id: str, date: str, action: str = "paid",
                    new_date: str | None = None, note: str | None = None,
                    transaction_id: str | None = None) -> str:
        """Mark one occurrence paid/unpaid, reschedule it, or skip/unskip it."""
        return run("settle_bill", item_id=item_id, date=date, action=action,
                   new_date=new_date, note=note, transaction_id=transaction_id)

    @server.tool()
    def save_goal(name: str, target: float | None = None,
                  saved: float | None = None) -> str:
        """Create a savings goal, or update the one with the same name."""
        return run("save_goal", name=name, target=target, saved=saved)

    @server.tool()
    def update_bill(item_id: str, amount: float | None = None, name: str | None = None,
                    end: str | None = None) -> str:
        """Change a plan item's amount or name, or set the last date it applies."""
        return run("update_bill", item_id=item_id, amount=amount, name=name, end=end)

    @server.tool()
    def list_documents(category: str | None = None, query: str | None = None) -> str:
        """Documents the user keeps: names, categories and dates, not their contents."""
        return run("list_documents", category=category, query=query)

    @server.tool()
    def save_document(file_id: str, name: str | None = None, category: str | None = None,
                      date: str | None = None, expires: str | None = None,
                      note: str | None = None) -> str:
        """File or update a document: name, category, date, expiry date and note."""
        return run("save_document", file_id=file_id, name=name, category=category, date=date,
                   expires=expires, note=note)

    @server.tool()
    def list_audit(limit: int = 50) -> str:
        """Recent changes by the user, the assistant or MCP, newest first."""
        return run("list_audit", limit=limit)

    @server.tool()
    def ask_finance_assistant(message: str, context: str = "") -> str:
        """Ask the in-app finance assistant a question and return its reply.

        This is the delegation path: use the read tools for data, and this when the
        question benefits from the finance assistant's own context and reasoning. Its
        writes remain gated by Settings.ai_writes and are audited; this tool cannot
        elevate them.
        """
        target = active if active is not None else Store.load(data_dir, create=True)
        try:
            secret_path = (Path(data_dir) / "secrets.json"
                           if data_dir is not None else None)
            loaded = load_secrets(secret_path)
            provider = get_provider(target, loaded)
            if provider is None:
                return json.dumps({
                    "error": "no AI provider is configured",
                    "status": provider_status(target, loaded),
                })
            result = chat.send(target, message, provider=provider, today=day,
                               save=True, context=context)
            return json.dumps({"ok": True, **result}, default=str)
        except Exception as exc:  # a failed delegation is a message, not a dropped call
            return json.dumps({"error": str(exc)})
        finally:
            if active is None:
                target.close()

    @server.tool()
    def read_tile(hook_id: str | None = None, lens: str = "month",
                  anchor: str | None = None, config: dict | None = None) -> str:
        """Any tile's computed data by hook id; omit hook_id to list the tile ids."""
        arguments = {"lens": lens}
        if hook_id:
            arguments["hook_id"] = hook_id
        if anchor:
            arguments["anchor"] = anchor
        if config:
            arguments["config"] = config
        return run("read_tile", **arguments)

    @server.resource("finance://context")
    def context_resource() -> str:
        return run("get_finance_context")

    @server.resource("finance://accounts")
    def accounts_resource() -> str:
        target = active if active is not None else Store.load(data_dir, create=False)
        try:
            return json.dumps([{
                "id": account.id,
                "name": account.name,
                "kind": account.kind,
                "currency": account.currency,
                "balance": account.balance,
            } for account in target.view().accounts], indent=2)
        finally:
            if active is None:
                target.close()

    return server


def main() -> None:
    create_server().run()


if __name__ == "__main__":
    main()
