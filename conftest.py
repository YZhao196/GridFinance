"""Pytest discovers the repo root from this file and puts it on ``sys.path``.

The suite is headless: ``store``, ``engine`` and ``hooks`` are Qt-free, and the web app,
the MCP server and the assistant bridges are tested through their routes and tools with
fake providers. No display or window is needed.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
