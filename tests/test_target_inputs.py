import pytest
from fastapi import HTTPException

from modules.targets import prepare_target
from web import app


@pytest.mark.parametrize(("raw", "kind", "expected"), [
    (" https://www.Example.test:8443/path?private=1#fragment ", "domain", ("www.example.test", "domain")),
    ("https://WWW.Example.test", "auto", ("www.example.test", "domain")),
    ("Example.TEST.:443", "auto", ("example.test", "domain")),
    ("https://[2001:db8::1]:443/path", "auto", ("2001:db8::1", "ip")),
    ("@Mixed.Case", "auto", ("Mixed.Case", "username")),
    ("Mixed.Case", "username", ("Mixed.Case", "username")),
    ("@Name", "username", ("Name", "username")),
    ("mailto:NAME@Example.test?subject=private", "auto", ("name@example.test", "email")),
    ("https://t.me/SomeName", "auto", ("t.me/SomeName", "telegram")),
])
def test_inputs_are_canonical_before_public_address_check(monkeypatch, raw, kind, expected):
    seen = []
    monkeypatch.setattr(app, "validate_public_target", lambda host, typ: seen.append((host, typ)))
    assert app._validated_target(raw, kind) == expected
    assert seen == [expected]
    assert prepare_target(raw, kind) == expected


@pytest.mark.parametrize("value", [
    "https://", "https://name:password@example.test/", "http://example.test:99999/",
    "ftp://example.test", "http://[bad", "@", "mailto:?subject=empty",
])
def test_invalid_input_returns_400(value):
    with pytest.raises(HTTPException) as error:
        app._validated_target(value, "auto")
    assert error.value.status_code == 400


def test_private_url_is_checked_as_an_address(monkeypatch):
    monkeypatch.delenv("ALLOW_PRIVATE_TARGETS", raising=False)
    with pytest.raises(HTTPException) as error:
        app._validated_target("https://127.0.0.1:8080/a", "domain")
    assert error.value.status_code == 400
