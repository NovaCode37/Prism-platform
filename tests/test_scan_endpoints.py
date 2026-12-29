"""Tests for the scan-result endpoints.

Covers the six GET endpoints that serve a finished scan:

    GET /api/scan/{scan_id}
    GET /api/scan/{scan_id}/graph
    GET /api/scan/{scan_id}/graph/export
    GET /api/scan/{scan_id}/map
    GET /api/scan/{scan_id}/report
    GET /api/scan/{scan_id}/report/pdf

For each endpoint we exercise three paths:

* 200 with the right content type for a known id owned by the caller.
* 404 for an unknown but valid (uuid-shaped) id.
* 400 for a malformed id that `validate_scan_id` rejects.

Plus one access-control test: a scan whose ``owner`` is principal A
must 404 for principal B, never leaking the data. That check
(``_scan_visible_to``) is the only thing keeping one user's scans
away from another's, and until this file existed it had no test.

The ``/report/pdf`` endpoint needs ``xhtml2pdf`` (a heavy import that
CI installs but a local checkout may not have). That one test is
skipped cleanly via :func:`pytest.importorskip` rather than letting it
error out.

The fixture is shaped like the dict ``start_scan`` builds in
``web/app.py`` and is seeded directly into ``_scans`` (the in-memory
dict the endpoints read from) so the test does not need to run any
module or hit the network.
"""

from __future__ import annotations

import importlib
import json
import os
import sys
import uuid

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# Keys we wipe before each test so the app loads with a known, minimal
# config: two API keys (so we can test the access-control path), CORS
# disabled, anonymous access off, and no cached proxy headers from a
# previous test module.
ENV_KEYS = (
    "ALLOWED_ORIGINS",
    "ALLOW_ANON_API",
    "API_KEY",
    "API_KEYS",
    "TRUSTED_HOSTS",
    "TRUST_PROXY_HEADERS",
    "ALLOW_PRIVATE_TARGETS",
    "SCAN_QUOTA_PER_DAY",
)

# Two real, distinct API keys. They are never sent over the wire in
# production; the test client uses them only as X-API-Key values so
# require_api_key populates request.state.principal with two different
# sha256 hashes (one per principal).
KEY_A = "test-key-a-446-aaaaaaaaaaaaaaaaaaaaaaaa"
KEY_B = "test-key-b-446-bbbbbbbbbbbbbbbbbbbbbbbb"


def _load_app(monkeypatch):
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("API_KEYS", f"{KEY_A},{KEY_B}")
    monkeypatch.setenv("ALLOW_ANON_API", "false")
    # The endpoints validate that domain/ip targets are public; we don't
    # exercise that path here, but enabling private targets keeps the
    # app from raising on a stray validation in unrelated code paths.
    monkeypatch.setenv("ALLOW_PRIVATE_TARGETS", "true")
    for module in ("web.app", "web.security"):
        sys.modules.pop(module, None)
    return importlib.import_module("web.app")


def _seed_finished_scan(app_module, owner_key: str) -> str:
    """Insert a completed scan owned by ``owner_key`` into ``_scans``.

    Mirrors the dict shape that ``start_scan`` builds in
    ``web/app.py`` (around line 857), with ``status="completed"`` and a
    small ``results`` payload that includes a graph so the
    ``/graph`` family of endpoints has something to return.

    Returns the new scan_id (a uuid string).
    """
    scan_id = str(uuid.uuid4())
    # The principal stored on a scan is the sha256(key)[:16] computed
    # by _principal_from_key in web/security.py — recompute it the
    # same way so _scan_visible_to matches.
    import hashlib

    principal = hashlib.sha256(owner_key.encode("utf-8")).hexdigest()[:16]

    app_module._scans[scan_id] = {
        "scan_id": scan_id,
        "target": "example.com",
        "scan_type": "domain",
        "status": "completed",
        "started_at": "2026-10-13T00:00:00.000000",
        "owner": principal,
        "results": {
            "graph": {
                "nodes": [
                    {"id": "example.com", "label": "example.com", "type": "domain"},
                    {"id": "93.184.216.34", "label": "93.184.216.34", "type": "ip"},
                ],
                "edges": [
                    {"source": "example.com", "target": "93.184.216.34", "type": "resolves_to"},
                ],
            },
            "geoip": {
                "ip": "93.184.216.34",
                "city": "Norwell",
                "region": "Massachusetts",
                "country_name": "United States",
                "country": "US",
                "loc": "42.1509,-70.8483",
                "org": "EDGX-NET",
                "timezone": "America/New_York",
            },
            "opsec_score": {
                "score": 42,
                "risk_level": "HIGH",
                "categories": {
                    "data_exposure": {"score": 18, "max": 35, "percent": 51, "findings": []},
                    "identity_opsec": {"score": 12, "max": 25, "percent": 48, "findings": []},
                    "infrastructure": {"score": 20, "max": 25, "percent": 80, "findings": []},
                    "web_security": {"score": 8, "max": 15, "percent": 53, "findings": []},
                },
                "all_findings": [],
            },
        },
        "progress": [],
        "modules": [],
        "force_refresh": False,
    }
    return scan_id


def _headers(key: str) -> dict:
    return {"X-API-Key": key}


def test_clear_history_removes_only_owned_finished_scans(monkeypatch, tmp_path):
    module = _load_app(monkeypatch)
    monkeypatch.setattr(module, "_SCANS_DIR", str(tmp_path))
    client = TestClient(module.app)
    mine, other, running = [_seed_finished_scan(module, key) for key in (KEY_A, KEY_B, KEY_A)]
    module._scans[running]["status"] = "running"
    for scan_id in (mine, other, running):
        module._save_scan(scan_id, module._scans[scan_id])
    (tmp_path / "unrelated.json").write_text("[]", encoding="utf-8")
    assert len(client.get("/api/scans", headers=_headers(KEY_A)).json()) == 2
    response = client.delete("/api/scans", headers=_headers(KEY_A))
    assert response.json() == {"deleted": 1}
    assert client.get(f"/api/scan/{mine}", headers=_headers(KEY_A)).status_code == 404
    assert (tmp_path / "unrelated.json").exists()
    assert set(module._scans) == {other, running}
    assert module._load_scan(other)["status"] == "completed"


def test_websocket_replays_progress_after_reconnecting(monkeypatch, tmp_path):
    module = _load_app(monkeypatch)
    monkeypatch.setattr(module, "_SCANS_DIR", str(tmp_path))
    client = TestClient(module.app)
    scan_id = _seed_finished_scan(module, KEY_A)
    scan = module._scans[scan_id]
    scan.update(status="running", progress=[{"type": "module_start", "module": "fixture"}])
    url = f"/ws/{scan_id}?api_key={KEY_A}"
    with client.websocket_connect(url) as first, client.websocket_connect(url) as second:
        assert first.receive_json() == second.receive_json() == scan["progress"][0]
        scan["progress"].extend([{"type": "scan_error", "error": "fixture"}, {"type": "_done"}])
        scan["status"] = "error"
        for socket in (first, second):
            assert socket.receive_json()["type"] == "scan_error"
            assert socket.receive_json()["type"] == "_done"
    with client.websocket_connect(url) as reconnected:
        assert [reconnected.receive_json() for _ in range(3)] == scan["progress"]


def test_invalid_stored_results_remain_readable_as_errors(monkeypatch, tmp_path):
    module = _load_app(monkeypatch)
    monkeypatch.setattr(module, "_SCANS_DIR", str(tmp_path))
    scan_id = _seed_finished_scan(module, KEY_A)
    stored = module._scans.pop(scan_id)
    stored.update(results=["invalid"], progress=None)
    module._save_scan(scan_id, stored)
    client = TestClient(module.app)
    scan = client.get(f"/api/scan/{scan_id}", headers=_headers(KEY_A)).json()
    history = client.get("/api/scans", headers=_headers(KEY_A)).json()
    assert history[0]["status"] == scan["status"] == "error"
    assert "results" not in scan and scan["progress"] == []


def test_unfinished_scan_from_previous_process_is_interrupted(monkeypatch, tmp_path):
    module = _load_app(monkeypatch)
    monkeypatch.setattr(module, "_SCANS_DIR", str(tmp_path))
    scan_id = _seed_finished_scan(module, KEY_A)
    stored = module._scans.pop(scan_id)
    stored.update(status="running", results=None)
    module._save_scan(scan_id, stored)
    history = TestClient(module.app).get("/api/scans", headers=_headers(KEY_A)).json()
    assert [(item["scan_id"], item["status"]) for item in history] == [(scan_id, "error")]
    scan = module._load_scan(scan_id)
    assert scan["status"] == "error"
    assert "interrupted" in scan["error"]


@pytest.mark.parametrize("final_write_fails", [True, False])
def test_completed_scan_warns_when_its_final_write_fails(monkeypatch, tmp_path, final_write_fails):
    import asyncio

    module = _load_app(monkeypatch)
    monkeypatch.setattr(module, "_SCANS_DIR", str(tmp_path))
    scan_id = _seed_finished_scan(module, KEY_A)
    module._scans[scan_id].update(status="running", results=None)
    module._save_scan(scan_id, module._scans[scan_id])
    replace = os.replace

    def fail_final_write(src, dst):
        with open(src, encoding="utf-8") as f:
            if final_write_fails and json.load(f)["status"] == "completed":
                raise OSError(f"No space left on device: {dst}")
        replace(src, dst)

    monkeypatch.setattr(module.os, "replace", fail_final_write)
    asyncio.run(module._execute_scan(scan_id, "example.com", "domain", ["offline_fixture"]))
    body = TestClient(module.app).get(f"/api/scan/{scan_id}", headers=_headers(KEY_A)).json()
    assert body["status"] == "completed" and "opsec_score" in body["results"]
    assert body.get("save_failed", False) is final_write_fails
    assert str(tmp_path) not in json.dumps(body) and "No space" not in json.dumps(body)

    module._scans.pop(scan_id)
    with open(tmp_path / f"{scan_id}.json", encoding="utf-8") as f:
        stored = json.load(f)
    assert stored["status"] == ("running" if final_write_fails else "completed")
    assert "save_failed" not in stored


# ---------------------------------------------------------------------------
# /api/scan/{scan_id}
# ---------------------------------------------------------------------------

def test_get_scan_returns_200_for_owner(monkeypatch):
    app = _load_app(monkeypatch).app
    app_module = sys.modules["web.app"]
    scan_id = _seed_finished_scan(app_module, KEY_A)
    client = TestClient(app)

    r = client.get(f"/api/scan/{scan_id}", headers=_headers(KEY_A))
    assert r.status_code == 200
    body = r.json()
    assert body["scan_id"] == scan_id
    assert body["target"] == "example.com"
    assert body["status"] == "completed"
    # The endpoint strips "results" sub-keys graph/report_path but keeps
    # the rest. We seeded a geoip entry, so that should survive.
    assert "results" in body and "geoip" in body["results"]
    assert "graph" not in body.get("results", {})
    # And owner is never echoed back.
    assert "owner" not in body


def test_get_scan_returns_404_for_unknown_valid_id(monkeypatch):
    app = _load_app(monkeypatch).app
    client = TestClient(app)
    unknown = str(uuid.uuid4())  # well-formed uuid that simply doesn't exist
    r = client.get(f"/api/scan/{unknown}", headers=_headers(KEY_A))
    assert r.status_code == 404
    assert r.json() == {"error": "Scan not found"}


def test_get_scan_returns_400_for_malformed_id(monkeypatch):
    app = _load_app(monkeypatch).app
    client = TestClient(app)
    # validate_scan_id parses with uuid.UUID — anything that fails raises
    # HTTPException(400) before _load_scan is reached.
    r = client.get("/api/scan/not-a-uuid", headers=_headers(KEY_A))
    assert r.status_code == 400
    assert "Invalid scan ID format" in r.json()["detail"]


def test_get_scan_returns_401_without_api_key(monkeypatch):
    app = _load_app(monkeypatch).app
    client = TestClient(app)
    r = client.get(f"/api/scan/{uuid.uuid4()}")
    # When API_KEYS is configured and ALLOW_ANON_API is false, a missing
    # key is rejected at the dependency layer before the route body runs.
    assert r.status_code == 401


def test_get_scan_returns_404_for_other_owners_scan(monkeypatch):
    """The single access-control check this file exists to cover.

    A scan owned by principal A (KEY_A) must 404 — not 200, not 403 —
    for principal B (KEY_B), so an attacker cannot even probe whether
    a given scan_id exists. ``_scan_visible_to`` is the only thing
    enforcing this; without a test it could silently regress.
    """
    app = _load_app(monkeypatch).app
    app_module = sys.modules["web.app"]
    scan_id = _seed_finished_scan(app_module, KEY_A)
    client = TestClient(app)

    r = client.get(f"/api/scan/{scan_id}", headers=_headers(KEY_B))
    assert r.status_code == 404
    assert r.json() == {"error": "Scan not found"}


# ---------------------------------------------------------------------------
# /api/scan/{scan_id}/graph
# ---------------------------------------------------------------------------

def test_get_graph_returns_200_for_owner(monkeypatch):
    app = _load_app(monkeypatch).app
    app_module = sys.modules["web.app"]
    scan_id = _seed_finished_scan(app_module, KEY_A)
    client = TestClient(app)

    r = client.get(f"/api/scan/{scan_id}/graph", headers=_headers(KEY_A))
    assert r.status_code == 200
    g = r.json()
    assert "nodes" in g and "edges" in g
    assert any(n["id"] == "example.com" for n in g["nodes"])


def test_get_graph_returns_404_for_unknown_valid_id(monkeypatch):
    app = _load_app(monkeypatch).app
    client = TestClient(app)
    r = client.get(f"/api/scan/{uuid.uuid4()}/graph", headers=_headers(KEY_A))
    assert r.status_code == 404


def test_get_graph_returns_400_for_malformed_id(monkeypatch):
    app = _load_app(monkeypatch).app
    client = TestClient(app)
    r = client.get("/api/scan/totally-bogus/graph", headers=_headers(KEY_A))
    assert r.status_code == 400


def test_get_graph_returns_404_for_other_owner(monkeypatch):
    app = _load_app(monkeypatch).app
    app_module = sys.modules["web.app"]
    scan_id = _seed_finished_scan(app_module, KEY_A)
    client = TestClient(app)
    r = client.get(f"/api/scan/{scan_id}/graph", headers=_headers(KEY_B))
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# /api/scan/{scan_id}/graph/export
# ---------------------------------------------------------------------------

def test_export_graph_returns_graphml_for_owner(monkeypatch):
    app = _load_app(monkeypatch).app
    app_module = sys.modules["web.app"]
    scan_id = _seed_finished_scan(app_module, KEY_A)
    client = TestClient(app)

    r = client.get(f"/api/scan/{scan_id}/graph/export?fmt=graphml", headers=_headers(KEY_A))
    assert r.status_code == 200
    # graphml is XML; check both content-type and a sentinel substring.
    assert "graphml" in r.headers.get("content-type", "").lower()
    assert b"<graph" in r.content or b"graphml" in r.content
    assert "attachment" in r.headers.get("content-disposition", "")
    assert r.headers["content-disposition"].endswith('.graphml"')


def test_export_graph_returns_gexf_for_owner(monkeypatch):
    app = _load_app(monkeypatch).app
    app_module = sys.modules["web.app"]
    scan_id = _seed_finished_scan(app_module, KEY_A)
    client = TestClient(app)

    r = client.get(f"/api/scan/{scan_id}/graph/export?fmt=gexf", headers=_headers(KEY_A))
    assert r.status_code == 200
    assert "gexf" in r.headers.get("content-type", "").lower()
    assert r.headers["content-disposition"].endswith('.gexf"')


def test_export_graph_returns_400_for_unsupported_format(monkeypatch):
    app = _load_app(monkeypatch).app
    app_module = sys.modules["web.app"]
    scan_id = _seed_finished_scan(app_module, KEY_A)
    client = TestClient(app)
    r = client.get(f"/api/scan/{scan_id}/graph/export?fmt=csv", headers=_headers(KEY_A))
    assert r.status_code == 400
    assert "Unsupported format" in r.json()["error"]


def test_export_graph_returns_404_for_unknown_valid_id(monkeypatch):
    app = _load_app(monkeypatch).app
    client = TestClient(app)
    r = client.get(f"/api/scan/{uuid.uuid4()}/graph/export", headers=_headers(KEY_A))
    assert r.status_code == 404


def test_export_graph_returns_400_for_malformed_id(monkeypatch):
    app = _load_app(monkeypatch).app
    client = TestClient(app)
    r = client.get("/api/scan/xxx/graph/export", headers=_headers(KEY_A))
    assert r.status_code == 400


def test_export_graph_returns_404_for_other_owner(monkeypatch):
    app = _load_app(monkeypatch).app
    app_module = sys.modules["web.app"]
    scan_id = _seed_finished_scan(app_module, KEY_A)
    client = TestClient(app)
    r = client.get(f"/api/scan/{scan_id}/graph/export", headers=_headers(KEY_B))
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# /api/scan/{scan_id}/map
# ---------------------------------------------------------------------------

def test_get_map_returns_200_with_markers_for_owner(monkeypatch):
    app = _load_app(monkeypatch).app
    app_module = sys.modules["web.app"]
    scan_id = _seed_finished_scan(app_module, KEY_A)
    client = TestClient(app)

    r = client.get(f"/api/scan/{scan_id}/map", headers=_headers(KEY_A))
    assert r.status_code == 200
    body = r.json()
    assert "markers" in body
    # The seeded geoip entry has loc="42.1509,-70.8483" so at least
    # one marker should be derived from it.
    assert len(body["markers"]) >= 1
    assert body["markers"][0]["type"] == "host"
    assert body["markers"][0]["ip"] == "93.184.216.34"


def test_get_map_returns_404_for_unknown_valid_id(monkeypatch):
    app = _load_app(monkeypatch).app
    client = TestClient(app)
    r = client.get(f"/api/scan/{uuid.uuid4()}/map", headers=_headers(KEY_A))
    assert r.status_code == 404


def test_get_map_returns_400_for_malformed_id(monkeypatch):
    app = _load_app(monkeypatch).app
    client = TestClient(app)
    r = client.get("/api/scan/no-such-uuid/map", headers=_headers(KEY_A))
    assert r.status_code == 400


def test_get_map_returns_404_for_other_owner(monkeypatch):
    app = _load_app(monkeypatch).app
    app_module = sys.modules["web.app"]
    scan_id = _seed_finished_scan(app_module, KEY_A)
    client = TestClient(app)
    r = client.get(f"/api/scan/{scan_id}/map", headers=_headers(KEY_B))
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# /api/scan/{scan_id}/report  (HTML)
# ---------------------------------------------------------------------------

def test_get_report_returns_200_html_for_owner(monkeypatch):
    app = _load_app(monkeypatch).app
    app_module = sys.modules["web.app"]
    scan_id = _seed_finished_scan(app_module, KEY_A)
    client = TestClient(app)

    r = client.get(f"/api/scan/{scan_id}/report", headers=_headers(KEY_A))
    assert r.status_code == 200
    ct = r.headers.get("content-type", "").lower()
    assert "text/html" in ct
    # The HTML report is generated by modules.report_generator.generate_html_report;
    # we don't assert on its full contents (that's its own test), but
    # a non-empty response is the contract.
    assert len(r.content) > 0


def test_get_report_returns_404_for_unknown_valid_id(monkeypatch):
    app = _load_app(monkeypatch).app
    client = TestClient(app)
    r = client.get(f"/api/scan/{uuid.uuid4()}/report", headers=_headers(KEY_A))
    assert r.status_code == 404


def test_get_report_returns_400_for_malformed_id(monkeypatch):
    app = _load_app(monkeypatch).app
    client = TestClient(app)
    r = client.get("/api/scan/bad/report", headers=_headers(KEY_A))
    assert r.status_code == 400


def test_get_report_returns_404_for_other_owner(monkeypatch):
    app = _load_app(monkeypatch).app
    app_module = sys.modules["web.app"]
    scan_id = _seed_finished_scan(app_module, KEY_A)
    client = TestClient(app)
    r = client.get(f"/api/scan/{scan_id}/report", headers=_headers(KEY_B))
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# /api/scan/{scan_id}/report/pdf
# ---------------------------------------------------------------------------

def test_get_report_pdf_returns_200_pdf_for_owner(monkeypatch):
    # xhtml2pdf is a heavy dep that CI installs but a local checkout
    # may not have. Skip cleanly instead of erroring.
    pytest.importorskip("xhtml2pdf")
    app = _load_app(monkeypatch).app
    app_module = sys.modules["web.app"]
    scan_id = _seed_finished_scan(app_module, KEY_A)
    client = TestClient(app)

    r = client.get(f"/api/scan/{scan_id}/report/pdf", headers=_headers(KEY_A))
    assert r.status_code == 200
    assert "application/pdf" in r.headers.get("content-type", "").lower()
    # PDFs start with %PDF.
    assert r.content[:4] == b"%PDF"


def test_get_report_pdf_returns_404_for_unknown_valid_id(monkeypatch):
    pytest.importorskip("xhtml2pdf")
    app = _load_app(monkeypatch).app
    client = TestClient(app)
    r = client.get(f"/api/scan/{uuid.uuid4()}/report/pdf", headers=_headers(KEY_A))
    assert r.status_code == 404


def test_get_report_pdf_returns_400_for_malformed_id(monkeypatch):
    pytest.importorskip("xhtml2pdf")
    app = _load_app(monkeypatch).app
    client = TestClient(app)
    r = client.get("/api/scan/zzz/report/pdf", headers=_headers(KEY_A))
    assert r.status_code == 400


def test_get_report_pdf_returns_404_for_other_owner(monkeypatch):
    pytest.importorskip("xhtml2pdf")
    app = _load_app(monkeypatch).app
    app_module = sys.modules["web.app"]
    scan_id = _seed_finished_scan(app_module, KEY_A)
    client = TestClient(app)
    r = client.get(f"/api/scan/{scan_id}/report/pdf", headers=_headers(KEY_B))
    assert r.status_code == 404
