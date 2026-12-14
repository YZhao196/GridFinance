"""Where things live on disk (§8).

One ``data/`` directory, created on first run:

- **From a checkout**, beside the package (the repository root).
- **From a built app**, beside the executable. A one-file build unpacks the program into a
  temporary directory, so deriving the store from ``__file__`` would throw the user's data
  away on exit; the executable's own folder is the writable one. The exception is a macOS
  ``.app``: its executable lives inside the bundle, which the next install replaces, so
  data goes to Application Support like an installed wheel.
- **From an installed wheel**, never inside ``site-packages``. A pip upgrade or uninstall
  owns that directory, so the store lives in the user's data folder instead:
  ``%LOCALAPPDATA%\\GridFinance`` on Windows, ``~/Library/Application Support/GridFinance``
  on macOS and ``$XDG_DATA_HOME`` (or ``~/.local/share``) on Linux.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def is_frozen() -> bool:
    """Whether this is a built executable rather than a checkout run from source."""
    return bool(getattr(sys, "frozen", False))


def _user_data_root() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return Path(base) / "GridFinance"


def _source_or_user_root(package_dir: Path) -> Path:
    """The repository root for a checkout; the user data folder for an installed wheel."""
    root = package_dir.parent
    if (root / "pyproject.toml").is_file() or (root / ".git").exists():
        return root
    return _user_data_root()


def _writable_root() -> Path:
    """Where the store lives: beside the executable when built, else beside the checkout."""
    override = os.environ.get("GRIDFINANCE_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    if is_frozen():
        # A .app bundle is replaced on install and may sit in /Applications where a
        # standard user cannot write. The store belongs in Application Support.
        if sys.platform == "darwin":
            return _user_data_root()
        return Path(sys.executable).resolve().parent
    return _source_or_user_root(Path(__file__).resolve().parent)


def _read_only_root() -> Path:
    """Where files that ship *with* the program live — the bundled fonts.

    A one-file build unpacks these somewhere temporary, which is fine: they are read, never
    written. From source they sit beside the package.
    """
    unpacked = getattr(sys, "_MEIPASS", None)
    return Path(unpacked) if unpacked else Path(__file__).resolve().parent.parent


APP_ROOT = _writable_root()
RESOURCE_ROOT = _read_only_root()

DATA_DIR = APP_ROOT / "data"
SECRETS_PATH = DATA_DIR / "secrets.json"
SHOTS_DIR = APP_ROOT / "shots"


def data_warning(path: Path | None = None) -> str:
    """A plain sentence when the store sits in a cloud-synced folder.

    Running from a checkout inside OneDrive is convenient for development, but it uploads
    the ledger, statements and exports. Installed builds keep data beside the executable
    under LocalAppData; this is only a warning, never a path change.
    """
    parts = [part.lower() for part in Path(path or DATA_DIR).parts]
    if any("onedrive" in part or "dropbox" in part or "google drive" in part
           for part in parts):
        return ("This data folder is inside a cloud-synced directory. Its database, "
                "statements and exports may be uploaded by that service.")
    return ""

# Where statement files arrive, and where the importer moves them once read. The inbox is
# polled by the app shell; the backend only provides the scan.
INBOX_DIR = DATA_DIR / "statements" / "inbox"
PROCESSED_DIR = DATA_DIR / "statements" / "processed"

# Generated markdown summaries and the assistant's profile notes. Both are disposable —
# the database is the source of truth — so they sit beside it rather than inside it.
EXPORTS_DIR = DATA_DIR / "exports"
PROFILE_PATH = DATA_DIR / "profile.md"

# Where to look for a bundled face, in order. Absolute, because a built app's working
# directory is wherever the user happened to launch it from.
FONT_DIRS = tuple(RESOURCE_ROOT / part for part in ("assets/fonts", "assets", "fonts"))
