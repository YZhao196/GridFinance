"""The in-app update check.

Asks GitHub for this repository's latest published release and compares its tag with the
running version. It never downloads or executes anything: the app offers a link to the
release page, and the user decides whether to install it.

Publishing a GitHub Release is what makes an update visible — a push to main alone is not
an installable build and is deliberately not treated as one.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

REPO = "YZhao196/GridFinance"
RELEASES_API = f"https://api.github.com/repos/{REPO}/releases/latest"
REPO_URL = f"https://github.com/{REPO}/"
MAX_BODY = 1024 * 1024
_VERSION = re.compile(r"^v?(\d+(?:\.\d+)*)")


class UpdateError(Exception):
    def __init__(self, message: str, *, status: int | None = None):
        super().__init__(message)
        self.status = status


class Transport(Protocol):
    def get(self, url: str) -> bytes: ...


class UrllibTransport:
    def get(self, url: str) -> bytes:
        request = Request(url, headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "gridfinance",
            "X-GitHub-Api-Version": "2022-11-28",
        })
        try:
            with build_opener().open(request, timeout=15) as handle:
                body = handle.read(MAX_BODY + 1)
                if len(body) > MAX_BODY:
                    raise UpdateError("GitHub's response was too large")
                return body
        except HTTPError as exc:
            if exc.code == 404:
                raise UpdateError("no releases yet", status=404) from exc
            if exc.code in (403, 429):
                raise UpdateError("GitHub rate limit reached; try again later",
                                  status=exc.code) from exc
            raise UpdateError(f"GitHub returned HTTP {exc.code}", status=exc.code) from exc
        except URLError as exc:
            raise UpdateError(f"could not reach GitHub: {exc.reason}") from exc
        except OSError as exc:
            raise UpdateError(f"could not reach GitHub: {exc}") from exc


def version(text: str) -> tuple[int, ...]:
    match = _VERSION.match(str(text or "").strip())
    return tuple(int(part) for part in match.group(1).split(".")) if match else ()


def is_newer(latest: str, current: str) -> bool:
    newer, running = version(latest), version(current)
    if not newer or not running:
        return False
    width = max(len(newer), len(running))
    return (newer + (0,) * (width - len(newer))
            > running + (0,) * (width - len(running)))


@dataclass(frozen=True)
class UpdateInfo:
    available: bool
    current: str
    latest: str = ""
    tag: str = ""
    url: str = ""
    download_url: str = ""
    published_at: str = ""
    reason: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def check(current: str, *, transport: Transport | None = None) -> UpdateInfo:
    try:
        body = (transport or UrllibTransport()).get(RELEASES_API)
    except UpdateError as exc:
        if exc.status == 404:
            return UpdateInfo(False, current)
        return UpdateInfo(False, current, reason=str(exc))
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return UpdateInfo(False, current,
                          reason="GitHub returned something that is not JSON")
    if not isinstance(payload, dict):
        return UpdateInfo(False, current, reason="GitHub returned an unexpected response")

    tag = str(payload.get("tag_name") or "").strip()
    latest = tag[1:] if tag.lower().startswith("v") else tag
    url = str(payload.get("html_url") or "")
    if not url.startswith(REPO_URL + "releases/"):
        url = ""
    download = ""
    assets = payload.get("assets")
    if isinstance(assets, list):
        for asset in assets:
            candidate = str((asset or {}).get("browser_download_url") or "")
            if (candidate.startswith(REPO_URL + "releases/download/")
                    and candidate.lower().endswith(".exe")):
                download = candidate
                break
    return UpdateInfo(
        available=is_newer(latest, current),
        current=current,
        latest=latest,
        tag=tag,
        url=url,
        download_url=download,
        published_at=str(payload.get("published_at") or ""),
    )
