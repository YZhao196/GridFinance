"""The in-app update check: version comparison, release payloads and the route."""

import json

import pytest

from finance_tool import webapp
from finance_tool import update_check as updates
from finance_tool.demo import TODAY, demo_store

TAG_URL = "https://github.com/YZhao196/GridFinance/releases/tag/v0.4.0"
ASSET_URL = ("https://github.com/YZhao196/GridFinance/releases/download/"
             "v0.4.0/GridFinance-0.4.0-setup.exe")


class FakeTransport:
    def __init__(self, payload=None, *, error: Exception | None = None):
        self.payload = payload
        self.error = error

    def get(self, url: str) -> bytes:
        if self.error is not None:
            raise self.error
        return json.dumps(self.payload).encode()


def release(tag: str = "v0.4.0", *, url: str = TAG_URL,
            asset: str = ASSET_URL) -> dict:
    return {
        "tag_name": tag,
        "html_url": url,
        "published_at": "2026-12-08T00:00:00Z",
        "assets": [{"name": "GridFinance-0.4.0-setup.exe",
                    "browser_download_url": asset}] if asset else [],
    }


@pytest.fixture
def server(tmp_path):
    def factory():
        made = demo_store(TODAY, data_dir=tmp_path)
        made.save()
        return made

    srv = webapp.Server(tmp_path, port=0, today=TODAY, store_factory=factory)
    yield srv
    srv.close()


def test_a_newer_release_is_offered():
    info = updates.check("0.3.2", transport=FakeTransport(release()))

    assert info.available
    assert info.latest == "0.4.0"
    assert info.tag == "v0.4.0"
    assert info.url == TAG_URL
    assert info.download_url == ASSET_URL
    assert info.reason == ""


def test_the_running_release_is_not_an_update():
    info = updates.check("0.4.0", transport=FakeTransport(release()))

    assert not info.available


def test_version_comparison_is_numeric_not_lexical():
    assert updates.is_newer("0.3.10", "0.3.9")
    assert updates.is_newer("0.4", "0.3.99")
    assert not updates.is_newer("v0.3.2", "0.3.2")
    assert not updates.is_newer("nonsense", "0.3.2")


def test_urls_not_on_this_repository_are_ignored():
    info = updates.check("0.3.2", transport=FakeTransport(release(
        url="https://evil.example/release", asset="https://evil.example/setup.exe")))

    assert info.available
    assert info.url == ""
    assert info.download_url == ""


def test_no_releases_yet_is_not_an_error():
    info = updates.check(
        "0.3.2", transport=FakeTransport(error=updates.UpdateError("none", status=404)))

    assert not info.available
    assert info.reason == ""


def test_a_rate_limit_is_reported_without_breaking_the_app():
    info = updates.check(
        "0.3.2", transport=FakeTransport(error=updates.UpdateError(
            "GitHub rate limit reached; try again later", status=429)))

    assert not info.available
    assert "rate limit" in info.reason


def test_malformed_json_is_a_reason_not_a_crash():
    info = updates.check("0.3.2", transport=FakeTransport(error=updates.UpdateError("x")))
    broken = updates.check("0.3.2", transport=FakeTransport(["not", "a", "release"]))
    text = updates.check("0.3.2", transport=_TextTransport(b"not json"))

    assert info.reason
    assert broken.reason
    assert "JSON" in text.reason


class _TextTransport:
    def __init__(self, body: bytes):
        self.body = body

    def get(self, url: str) -> bytes:
        return self.body


def test_the_update_route_returns_the_check(server, monkeypatch):
    from finance_tool import __version__

    expected = updates.UpdateInfo(True, __version__, latest="0.4.0", tag="v0.4.0",
                                  url=TAG_URL, download_url=ASSET_URL)
    seen: list[str] = []

    def fake(current: str) -> updates.UpdateInfo:
        seen.append(current)
        return expected

    monkeypatch.setattr(webapp.updates, "check", fake)
    status, out = server.dispatch("GET", "/api/update", None)

    assert status == 200
    assert out["available"] is True
    assert out["latest"] == "0.4.0"
    assert out["url"] == TAG_URL
    assert seen == [__version__]
