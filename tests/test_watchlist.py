import importlib

import pytest


@pytest.fixture
def wl(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHLIST_SCHEDULER", "false")
    import web.watchlist as watchlist
    importlib.reload(watchlist)
    monkeypatch.setattr(watchlist, "_WATCHLIST_DIR", str(tmp_path))
    return watchlist


def test_create_and_list_scoped_by_owner(wl):
    wl.create_watchlist("alice", "example.com", "domain", ["dns"], 24)
    wl.create_watchlist("bob", "other.com", "domain", ["dns"], 24)
    assert len(wl.list_watchlists("alice")) == 1
    assert len(wl.list_watchlists("bob")) == 1
    assert "owner" not in wl.list_watchlists("alice")[0]
    assert "fingerprint" not in wl.list_watchlists("alice")[0]


def test_baseline_run_has_no_alert(wl):
    entry = wl.create_watchlist("alice", "example.com", "domain", ["shodan"], 24)
    alert = wl.record_run(entry["id"], {"shodan": {"open_ports": [80, 443]}})
    assert alert is None


def test_change_produces_alert(wl):
    entry = wl.create_watchlist("alice", "example.com", "domain", ["shodan"], 24)
    wl.record_run(entry["id"], {"shodan": {"open_ports": [80, 443]}})
    alert = wl.record_run(entry["id"], {"shodan": {"open_ports": [80, 443, 22]}})
    assert alert is not None
    assert any("22" in a for a in alert["added"])
    assert alert["removed"] == []


def test_error_and_late_result_keep_last_successful_run(wl):
    wid = wl.create_watchlist("alice", "example.com", "domain", [], 24)["id"]
    wl.record_run(wid, {"value": "a"})
    wl.mark_error(wid)
    wl.set_paused(wid, "alice", True)
    assert wl.record_run(wid, {"value": "b"}) is None
    entry = wl.get_watchlist(wid)
    assert entry["paused"] and entry["last_status"] == "error"
    assert entry["run_count"] == 1 and not entry["alerts"]
    wl.set_paused(wid, "alice", False)
    assert wl.record_run(wid, {"value": "c"})["removed"] == ["value=a"]


TIMEOUT_SHAPES = [
    {"status": "error", "error": "timeout"},
    {"error": "The provider timed out. Try again later."},
    {"target": "example.com", "data": None, "error": "timeout"},
]


@pytest.mark.parametrize("timeout", TIMEOUT_SHAPES)
def test_module_timeout_and_recovery_keep_its_values(wl, timeout):
    wid = wl.create_watchlist("alice", "example.com", "domain", [], 24)["id"]
    wl.record_run(wid, {"a": {"label": "alpha"}, "b": {"ports": [80]}})
    during = wl.record_run(wid, {"a": timeout, "b": {"ports": [80, 443]}})
    assert (during["added"], during["removed"]) == (["b.ports[]=443"], [])
    assert wl.record_run(wid, {"a": {"label": "alpha"}, "b": {"ports": [80, 443]}}) is None
    assert wl.get_watchlist(wid)["run_count"] == 3


def test_module_recovery_that_removed_a_field_still_alerts(wl):
    wid = wl.create_watchlist("alice", "example.com", "domain", [], 24)["id"]
    wl.record_run(wid, {"a": {"label": "alpha", "kind": "x"}, "b": {"ports": [80]}})
    assert wl.record_run(wid, {"a": TIMEOUT_SHAPES[0], "b": {"ports": [80]}}) is None
    after = wl.record_run(wid, {"a": {"kind": "x"}, "b": {"ports": [80]}})
    assert (after["added"], after["removed"]) == ([], ["a.label=alpha"])


def test_module_error_with_data_is_still_compared(wl):
    wid = wl.create_watchlist("alice", "example.com", "domain", [], 24)["id"]
    wl.record_run(wid, {"a": {"label": "alpha"}})
    partial = wl.record_run(wid, {"a": {"label": "beta", "error": "one source failed"}})
    assert partial["added"] == ["a.error=one source failed", "a.label=beta"]
    assert partial["removed"] == ["a.label=alpha"]


def test_failed_write_preserves_previous_snapshot(wl, tmp_path, monkeypatch):
    wid = wl.create_watchlist("alice", "example.com", "domain", [], 24)["id"]

    def fail(*args):
        raise OSError("disk unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(wl.os, "replace", fail)
        with pytest.raises(OSError):
            wl.set_paused(wid, "alice", True)
    assert not wl.get_watchlist(wid)["paused"]
    assert [path.name for path in tmp_path.iterdir()] == [f"{wid}.json"]


def test_no_change_no_alert(wl):
    entry = wl.create_watchlist("alice", "example.com", "domain", ["shodan"], 24)
    payload = {"shodan": {"open_ports": [80, 443]}}
    wl.record_run(entry["id"], payload)
    assert wl.record_run(entry["id"], payload) is None


def test_volatile_fields_ignored_in_diff(wl):
    entry = wl.create_watchlist("alice", "example.com", "domain", ["dns"], 24)
    wl.record_run(entry["id"], {"dns": {"records": {"A": ["1.2.3.4"]}}, "started_at": "t1"})
    alert = wl.record_run(entry["id"], {"dns": {"records": {"A": ["1.2.3.4"]}}, "started_at": "t2"})
    assert alert is None


def test_delete_requires_owner(wl):
    entry = wl.create_watchlist("alice", "example.com", "domain", ["dns"], 24)
    assert wl.delete_watchlist(entry["id"], "bob") is False
    assert wl.delete_watchlist(entry["id"], "alice") is True


def test_mark_error_keeps_fingerprint(wl):
    entry = wl.create_watchlist("alice", "example.com", "domain", ["shodan"], 24)
    wl.record_run(entry["id"], {"shodan": {"open_ports": [80]}})
    wl.mark_error(entry["id"])
    stored = wl.get_watchlist(entry["id"])
    assert stored["last_status"] == "error"
    assert stored["fingerprint"] is not None


def test_new_watchlist_is_not_paused(wl):
    entry = wl.create_watchlist("alice", "example.com", "domain", ["dns"], 24)
    assert entry["paused"] is False


def test_set_paused_requires_owner(wl):
    entry = wl.create_watchlist("alice", "example.com", "domain", ["dns"], 24)
    assert wl.set_paused(entry["id"], "bob", True) is None
    updated = wl.set_paused(entry["id"], "alice", True)
    assert updated is not None
    assert updated["paused"] is True


def test_set_paused_missing_watchlist(wl):
    assert wl.set_paused("does-not-exist", "alice", True) is None


def test_set_paused_preserves_history_and_baseline(wl):
    entry = wl.create_watchlist("alice", "example.com", "domain", ["shodan"], 24)
    wl.record_run(entry["id"], {"shodan": {"open_ports": [80, 443]}})
    wl.set_paused(entry["id"], "alice", True)
    stored = wl.get_watchlist(entry["id"])
    assert stored["paused"] is True
    assert stored["fingerprint"] is not None
    assert stored["run_count"] == 1

    wl.set_paused(entry["id"], "alice", False)
    stored = wl.get_watchlist(entry["id"])
    assert stored["paused"] is False
    assert stored["run_count"] == 1


def test_due_watchlists_skips_paused(wl):
    entry = wl.create_watchlist("alice", "example.com", "domain", ["dns"], 24)
    other = wl.create_watchlist("alice", "other.com", "domain", ["dns"], 24)
    wl.set_paused(entry["id"], "alice", True)
    due_ids = {e["id"] for e in wl.due_watchlists()}
    assert entry["id"] not in due_ids
    assert other["id"] in due_ids


class TestWatchlistIdValidation:
    @pytest.mark.parametrize(
        ("method", "path", "kwargs"),
        [
            ("get", "/api/watchlist/not-a-uuid/alerts", {}),
            ("delete", "/api/watchlist/not-a-uuid", {}),
            ("patch", "/api/watchlist/not-a-uuid", {"json": {"paused": True}}),
        ],
    )
    def test_rejects_invalid_watchlist_id_with_404(
        self, monkeypatch, method, path, kwargs
    ):
        from web import app as app_mod
        from web import security
        from fastapi.testclient import TestClient

        monkeypatch.setattr(security, "_API_KEYS", ["test-key"])

        client = TestClient(app_mod.app, raise_server_exceptions=True)
        resp = getattr(client, method)(
            path,
            headers={"X-API-Key": "test-key"},
            **kwargs,
        )

        assert resp.status_code == 404
