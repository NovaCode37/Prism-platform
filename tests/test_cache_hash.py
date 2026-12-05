import hashlib
import importlib
import os
from web.app import _CACHE_DIR, _cache_key


def test_cache_key_uses_sha256_prefix():
    module = "example_module"
    target = " Example.com "
    expected_hash = hashlib.sha256(
        f"{module}:{target.lower().strip()}".encode()
    ).hexdigest()[:32]

    assert _cache_key(module, target) == os.path.join(
        _CACHE_DIR, f"{module}_{expected_hash}.json"
    )


def test_cache_key_normalizes_target():
    assert _cache_key("example_module", " Example.com ") == _cache_key(
        "example_module", "example.com"
    )


def test_module_cache_reuses_normalized_target(tmp_path, monkeypatch):
    app = importlib.import_module("web.app")
    monkeypatch.setattr(app, "_CACHE_DIR", str(tmp_path))
    data = {"domain": "example.com", "status": "ok"}
    app._set_cache("whois", " Example.com ", data)
    assert app._get_cached("whois", "example.com") == data
    assert len(list(tmp_path.glob("whois_*.json"))) == 1


def test_geocode_cache_avoids_a_second_request(tmp_path, monkeypatch):
    from types import SimpleNamespace

    app = importlib.import_module("web.app")
    monkeypatch.setattr(app, "_CACHE_DIR", str(tmp_path))
    calls = []

    def get(*args, **kwargs):
        calls.append(args)
        return SimpleNamespace(json=lambda: [{"lat": "51.5", "lon": "-0.1"}])

    monkeypatch.setattr(app._requests, "get", get)
    assert app._geocode_place("London") == {"lat": 51.5, "lng": -0.1, "bbox": None}
    assert app._geocode_place("london") == {"lat": 51.5, "lng": -0.1, "bbox": None}
    assert len(calls) == 1
