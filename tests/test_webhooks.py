"""Redbark's signed webhook: signature, payload mapping and the local endpoint."""

import hashlib
import hmac
import json
import threading
import time
import urllib.request

import pytest

from finance_tool import webapp
from finance_tool.demo import TODAY, demo_store
from finance_tool.engine import webhooks

SECRET = "whsec_test"


def _sign(body: bytes, timestamp: str | None = None) -> tuple[str, str]:
    stamp = timestamp or str(int(time.time()))
    digest = hmac.new(SECRET.encode(), stamp.encode() + b"." + body,
                      hashlib.sha256).hexdigest()
    return stamp, f"sha256={digest}"


def _payload(*, pending: bool = False, public_id: str = "acct_test") -> dict:
    return {
        "id": "evt_1",
        "object": "event",
        "type": "transactions.synced",
        "api_version": "2026-03-15",
        "created": 1770000000,
        "data": {
            "new": [{
                "id": "txn_1",
                "object": "transaction",
                "amount": -4550,
                "currency": "aud",
                "status": "pending" if pending else "posted",
                "description": "Webhook Harbour Cafe",
                "direction": "debit",
                "account_public_id": public_id,
                "account_name": "Webhook Test",
                "local_date": "2026-03-05",
                "merchant_name": "Webhook Cafe",
                "category": "FOOD_AND_DRINK",
            }],
            "updated": [],
        },
        "metadata": {"new_count": 1, "updated_count": 0, "chunk": 1, "total_chunks": 1},
    }


@pytest.fixture
def server(tmp_path):
    def factory():
        store = demo_store(TODAY, data_dir=tmp_path)
        store.save()
        return store

    srv = webapp.Server(tmp_path, port=0, today=TODAY, store_factory=factory)
    yield srv
    srv.close()


def _enable(server, *, pending: bool = False) -> None:
    server.dispatch("PATCH", "/api/settings",
                    {"feed_webhook_enabled": True, "feed_include_pending": pending})
    server.dispatch("PUT", "/api/secrets/feed_webhook_secret", {"value": SECRET})


def _deliver(server, payload: dict) -> tuple[int, dict]:
    body = json.dumps(payload).encode()
    stamp, signature = _sign(body)
    return server.handle_webhook(body, stamp, signature)


def _delivered(server) -> dict:
    status, out = server.dispatch("GET", "/api/transactions?q=Webhook", None)
    assert status == 200, out
    return out


# ------------------------------------------------------------------------ signature


def test_a_fresh_signature_is_accepted():
    body = b'{"type":"transactions.synced"}'
    stamp, signature = _sign(body, "1700000000")

    assert webhooks.verify_signature(SECRET, stamp, signature, body, now=1700000000)


def test_a_stale_or_wrong_signature_is_refused():
    body = b'{"type":"transactions.synced"}'
    stamp, signature = _sign(body, "1700000000")

    assert not webhooks.verify_signature(SECRET, stamp, signature, body, now=1700000301)
    assert not webhooks.verify_signature("other", stamp, signature, body, now=1700000000)
    assert not webhooks.verify_signature(SECRET, stamp, "sha256=00", body, now=1700000000)
    assert not webhooks.verify_signature(SECRET, "not-a-time", signature, body,
                                         now=1700000000)


# --------------------------------------------------------------------------- payload


def test_amounts_are_read_in_the_currency_s_minor_units():
    fetched, event = webhooks.fetch_from_payload(_payload(), include_pending=False)

    assert event == "transactions.synced"
    assert fetched.accounts[0].id == "acct_test"
    txn = fetched.accounts[0].transactions[0]
    assert txn.amount == -45.5
    assert txn.posted.isoformat() == "2026-03-05"
    assert txn.merchant == "Webhook Cafe"
    assert txn.category == "FOOD_AND_DRINK"


def test_zero_and_three_decimal_currencies_keep_their_scale():
    assert webhooks.minor_units("AUD") == 2
    assert webhooks.minor_units("JPY") == 0
    assert webhooks.minor_units("KWD") == 3


def test_pending_rows_are_skipped_unless_the_setting_is_on():
    skipped, _ = webhooks.fetch_from_payload(_payload(pending=True),
                                             include_pending=False)
    kept, _ = webhooks.fetch_from_payload(_payload(pending=True), include_pending=True)

    assert skipped.accounts == []
    assert skipped.skipped_pending == 1
    assert len(kept.accounts[0].transactions) == 1


def test_an_unknown_event_is_ignored_not_rejected():
    fetched, event = webhooks.fetch_from_payload({"type": "trades.synced"}, include_pending=True)

    assert event == "trades.synced"
    assert fetched.accounts == []


# -------------------------------------------------------------------------- endpoint


def test_webhooks_are_off_until_enabled_and_configured(server):
    status, out = _deliver(server, _payload())
    assert status == 503

    server.dispatch("PATCH", "/api/settings", {"feed_webhook_enabled": True})
    status, out = _deliver(server, _payload())
    assert status == 503
    assert "signing secret" in out["error"]


def test_a_signed_delivery_imports_and_redelivery_does_not_duplicate(server):
    _enable(server)

    status, out = _deliver(server, _payload())
    assert status == 200, out
    assert out["imported"] == 1
    assert _delivered(server)["total"] == 1

    status, out = _deliver(server, _payload())
    assert status == 200, out
    assert out["imported"] == 0
    assert _delivered(server)["total"] == 1


def test_a_bad_signature_writes_nothing(server):
    _enable(server)
    body = json.dumps(_payload()).encode()
    stamp, _ = _sign(body)

    status, out = server.handle_webhook(body, stamp, "sha256=deadbeef")

    assert status == 401
    assert _delivered(server)["total"] == 0


def test_a_malformed_body_is_a_bad_request(server):
    _enable(server)
    body = b"not json"
    stamp, signature = _sign(body)

    status, out = server.handle_webhook(body, stamp, signature)

    assert status == 400
    assert "JSON" in out["error"]


def test_the_last_delivery_is_recorded(server):
    _enable(server)
    _deliver(server, _payload())

    status, boot = server.dispatch("GET", "/api/bootstrap", None)
    assert status == 200
    assert boot["settings"]["feed_webhook_last"]


def test_the_public_webhook_url_must_be_https(server):
    status, out = server.dispatch("PATCH", "/api/settings", {
        "feed_webhook_url": "http://example.com/webhooks/redbark"})
    assert status == 400
    assert "https" in out["error"].lower()

    status, out = server.dispatch("PATCH", "/api/settings", {
        "feed_webhook_url": "https://example.com/webhooks/redbark"})
    assert status == 200
    assert out["feed_webhook_url"] == "https://example.com/webhooks/redbark"


def test_the_http_route_needs_the_signature_not_the_launch_token(server):
    _enable(server)
    body = json.dumps(_payload()).encode()
    stamp, signature = _sign(body)
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.port}/webhooks/redbark", data=body, method="POST",
        headers={"Content-Type": "application/json",
                 "X-Redbark-Timestamp": stamp,
                 "X-Redbark-Signature": signature})
    thread = threading.Thread(target=server.httpd.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            assert response.status == 200
            assert json.loads(response.read())["imported"] == 1
    finally:
        server.httpd.shutdown()
        thread.join(timeout=5)
    assert _delivered(server)["total"] == 1
