from types import SimpleNamespace

import pytest

from modules import telegram_lookup


@pytest.mark.parametrize(("code", "payload", "status", "found"), [
    (200, {"ok": True, "result": {"title": "Fixture"}}, "ok", True),
    (400, {"ok": False, "description": "Bad Request: chat not found"}, "ok", False),
    (401, {"ok": False, "description": "Unauthorized"}, "error", False),
    (429, {}, "rate_limited", False),
    (200, [], "error", False),
    (200, {"ok": True, "result": {}}, "error", False),
])
def test_telegram_id_status(monkeypatch, code, payload, status, found):
    response = SimpleNamespace(status_code=code, json=lambda: payload)
    monkeypatch.setattr(telegram_lookup, "get_with_retry", lambda *a, **k: response)
    result = telegram_lookup.TelegramLookup().lookup_id("42", "fixture")
    assert result["status"] == status
    assert result["found"] is found
    assert bool(result["error"]) == (status == "error")
    if not found:
        assert result["status_reason"]


def test_transport_failure_hides_the_bot_url(monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("https://example.test/botfixture/getChat")

    monkeypatch.setattr(telegram_lookup, "get_with_retry", fail)
    result = telegram_lookup.TelegramLookup().lookup_id("42", "fixture")
    assert result["status"] == "error"
    assert "fixture" not in str(result)
