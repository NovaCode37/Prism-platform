import asyncio
import json

import pytest
import requests

import cli
from modules import extra_tools
from modules.diagnostics import clean_diagnostics
from modules.module_status import ERROR, annotate, classify
from web import app


PROXY_FAILURE = (
    "HTTPSConnectionPool(host='provider.test'): Max retries exceeded with url: "
    "/json?token=sample-secret (Caused by ProxyError('Tunnel connection failed: 503'))"
)


def test_ipinfo_transport_error_is_safe_before_serialization(monkeypatch):
    def fail(*args, **kwargs):
        raise requests.exceptions.ProxyError(PROXY_FAILURE)

    monkeypatch.setattr(extra_tools, "get_with_retry", fail)
    monkeypatch.setattr(extra_tools.socket, "gethostbyname", lambda host: "192.0.2.1")
    result = extra_tools.GeoIPLookup().lookup("example.test")
    assert result["status"] == ERROR
    assert "proxy" in result["status_reason"]
    assert "sample-secret" not in json.dumps(result)


@pytest.mark.parametrize("raises", [True, False])
def test_failures_are_safe_for_live_progress_storage_and_cli(tmp_path, monkeypatch, raises):
    def provider():
        if raises:
            raise requests.exceptions.ProxyError(PROXY_FAILURE)
        return {"error": PROXY_FAILURE, "children": [{"lookup_error": "api_key=sample-secret"}]}

    monkeypatch.setattr(app, "_SCANS_DIR", str(tmp_path))
    monkeypatch.setitem(app._scans, "offline", {"progress": []})
    result = asyncio.run(app._run_module("offline", "fixture", provider))
    saved = (tmp_path / "offline.json").read_text(encoding="utf-8")
    assert "sample-secret" not in saved
    assert "sample-secret" not in json.dumps([result, asyncio.run(cli._invoke(provider))])
    assert json.loads(saved)["progress"][-1]["status"] == ERROR
    assert "proxy" in result["error"]
    assert classify({"error": PROXY_FAILURE}) == ERROR


def test_legacy_diagnostics_only_are_filtered(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "_SCANS_DIR", str(tmp_path))
    data = {"progress": [{"reason": PROXY_FAILURE}], "results": {
        "provider": {"status_reason": "access_key=sample-secret", "url": "https://example.test/"}
    }}
    (tmp_path / "legacy.json").write_text(json.dumps(data), encoding="utf-8")
    clean = app._load_scan("legacy")
    assert "sample-secret" not in json.dumps(clean)
    assert clean["results"]["provider"]["url"] == "https://example.test/"
    assert clean_diagnostics(clean) == clean
    assert annotate({}, ERROR, "HTTP 403")["status_reason"] == "HTTP 403"
