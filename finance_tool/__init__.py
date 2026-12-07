"""GridFinance: a local-first personal budgeting app.

The app is served by ``finance_tool.webapp`` from the built Preact frontend in ``static/``.
``store``, ``engine`` and ``hooks`` stay UI-free: the HTTP routes, the MCP server and the
assistant bridges all read the same model. ``BACKEND.md`` is the contract, ``FRONTEND.md``
the screen's specification and ``CHANGELOG.md`` the release history.
"""

__version__ = "0.3.1"
