"""Expired cache files are removed by a sweep, without being read again (#559)."""

import asyncio
import importlib
import logging
import os
import time

import pytest
from fastapi.testclient import TestClient

DAY = 86400


@pytest.fixture
def app_mod(tmp_path, monkeypatch):
    app_mod = importlib.import_module("web.app")
    monkeypatch.setattr(app_mod, "_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(app_mod, "_CACHE_TTL", DAY)
    return app_mod


def _make_file(directory, name, age_days, content="{}"):
    path = directory / name
    path.write_text(content, encoding="utf-8")
    mtime = time.time() - age_days * DAY
    os.utime(path, (mtime, mtime))
    return path


def _digest(char="a"):
    return char * 32


@pytest.mark.parametrize("module", ["shodan", "hlr", "virustotal", "abuseipdb", "geoip", "mac"])
def test_expired_module_file_is_removed_and_fresh_one_stays(app_mod, tmp_path, module):
    expired = _make_file(tmp_path, f"{module}_{_digest('a')}.json", age_days=2)
    fresh = _make_file(tmp_path, f"{module}_{_digest('b')}.json", age_days=0.5)

    app_mod._purge_expired_cache()

    assert not expired.exists()
    assert fresh.exists()


def test_geocode_files_keep_their_own_30_day_ttl(app_mod, tmp_path):
    ten_days = _make_file(tmp_path, f"geocode_{_digest('a')}.json", age_days=10)
    forty_days = _make_file(tmp_path, f"geocode_{_digest('b')}.json", age_days=40)

    app_mod._purge_expired_cache()

    assert ten_days.exists()
    assert not forty_days.exists()


@pytest.mark.parametrize(
    "name",
    [
        "notes.json",
        "shodan_notes.json",
        "unknown_" + "a" * 32 + ".json",
        "shodan_" + "a" * 32 + ".json.bak",
        ".gitkeep",
    ],
)
def test_unrelated_files_are_left_alone(app_mod, tmp_path, name):
    unrelated = _make_file(tmp_path, name, age_days=400)

    app_mod._purge_expired_cache()

    assert unrelated.exists()


def test_files_written_by_the_app_are_recognised(app_mod, tmp_path):
    for module in app_mod._CACHED_MODULES | {"mac"}:
        app_mod._set_cache(module, "example.com", {"status": "ok"})
    old = time.time() - 2 * DAY
    for path in tmp_path.iterdir():
        os.utime(path, (old, old))

    app_mod._purge_expired_cache()

    assert list(tmp_path.iterdir()) == []


def test_a_file_that_cannot_be_removed_does_not_stop_the_sweep(app_mod, tmp_path, monkeypatch):
    locked = _make_file(tmp_path, f"shodan_{_digest('a')}.json", age_days=2)
    other = _make_file(tmp_path, f"shodan_{_digest('b')}.json", age_days=2)
    real_remove = os.remove

    def remove(path):
        if os.path.basename(path) == locked.name:
            raise PermissionError(path)
        real_remove(path)

    monkeypatch.setattr(app_mod.os, "remove", remove)
    app_mod._purge_expired_cache()

    assert locked.exists()
    assert not other.exists()


def test_missing_cache_dir_is_ignored(app_mod, tmp_path, monkeypatch):
    monkeypatch.setattr(app_mod, "_CACHE_DIR", str(tmp_path / "gone"))

    app_mod._purge_expired_cache()


def test_sweep_logs_removed_count_and_bytes(app_mod, tmp_path, caplog):
    _make_file(tmp_path, f"shodan_{_digest('a')}.json", age_days=2, content="x" * 10)
    _make_file(tmp_path, f"geocode_{_digest('b')}.json", age_days=40, content="x" * 5)

    with caplog.at_level(logging.INFO, logger="prism"):
        app_mod._purge_expired_cache()

    assert "removed 2 expired files (15 bytes)" in caplog.text


def test_startup_removes_expired_files(app_mod, tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHLIST_SCHEDULER", "false")
    expired = _make_file(tmp_path, f"shodan_{_digest()}.json", age_days=2)

    with TestClient(app_mod.app):
        deadline = time.time() + 5
        while expired.exists() and time.time() < deadline:
            time.sleep(0.01)
        assert not expired.exists()


def test_sweep_repeats_and_survives_an_error(app_mod, monkeypatch):
    calls = []

    def purge():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("boom")

    monkeypatch.setattr(app_mod, "_purge_expired_cache", purge)
    monkeypatch.setattr(app_mod, "_CACHE_PURGE_INTERVAL", 0)

    async def run():
        task = asyncio.create_task(app_mod._cache_purge_loop())
        while len(calls) < 3:
            await asyncio.sleep(0.01)
        task.cancel()

    asyncio.run(asyncio.wait_for(run(), timeout=5))
    assert len(calls) >= 3
