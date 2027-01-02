import os
import sys
from unittest.mock import patch

import pytest
import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from modules.netapi import NetAPILookup, is_enabled
from modules.opsec_score import score_from_results


class FakeResponse:
    def __init__(self, status_code=200, payload=None, raise_json=False):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self._raise_json = raise_json

    def json(self):
        if self._raise_json:
            raise ValueError("not json")
        return self._payload


LISTED_DOMAIN = {
    "value": "example.com",
    "type": "domain",
    "listed_now": True,
    "listed_ever": True,
    "matched_value": "example.com",
    "first_seen": "2026-06-19",
    "last_seen": "2026-12-17 01:05:41 UTC",
    "block_reason": "hole.cert.pl",
    "threat_type": "cert-polska",
    "registrar": {"id": 3824, "name": "Example Registrar LLC"},
}

CLEAN_DOMAIN = {
    "value": "example.org",
    "type": "domain",
    "listed_now": False,
    "listed_ever": False,
    "matched_value": None,
    "first_seen": None,
    "last_seen": None,
    "block_reason": None,
    "threat_type": None,
    "registrar": None,
}

LISTED_IP = {
    "value": "203.0.113.7",
    "type": "ip",
    "listed_now": True,
    "listed_ever": True,
    "matched_value": "203.0.113.7",
    "first_seen": "2026-11-18",
    "last_seen": "2026-12-16 14:44:18 UTC",
    "block_reason": "NetAPI network sensors: service exploit",
    "threat_type": None,
    "registrar": None,
}

RANK = {"domain": "example.com", "in_top_1m": True, "rank": 11, "rank_in_tld": 10, "snapshot_date": "2026-12-17"}
NO_RANK = {"domain": "example.org", "in_top_1m": False, "rank": None, "rank_in_tld": None, "snapshot_date": "2026-12-17"}

LOOKUP_DOMAIN = {
    "domain": "example.com",
    "found": True,
    "dns": ["ns1.example.net", "ns2.example.net"],
    "dns_provider": {"name": "Example DNS"},
    "ip": "203.0.113.10",
    "ip_country": "US",
    "network": {"asn": 64500, "name": "EXAMPLE-NET"},
    "ip_domains": 7964,
    "registered_on": "2007-10-09",
    "expires_on": "2027-10-09",
    "registrar": {"id": 292, "name": "Example Registrar LLC", "brand_name": "Example", "page": None},
}

LOOKUP_IP = {
    "found": True,
    "total": 2,
    "network": {"asn": 64500, "name": "EXAMPLE-NET"},
    "country": "US",
    "domains": [
        {"domain": "example.com", "registrar": "Example Registrar LLC", "top1m_rank": 11, "in_compromised_feed": False},
        {"domain": "example.net", "registrar": None, "top1m_rank": None, "in_compromised_feed": True},
        {"domain": "example.org", "registrar": None, "top1m_rank": None, "in_compromised_feed": "false"},
        {"registrar": "no domain"},
    ],
}

MISSING_TOKEN = {"error": {"code": "missing_token", "message": "This method needs a NetAPI account."}}
RATE_LIMITED = {"error": {"code": "rate_limited", "message": "Too many requests.", "retry_after": 60}}


def _by_method(answers):
    calls = []

    def fake_get(url, params=None, headers=None, timeout=None, proxies=None):
        calls.append({"url": url, "params": params, "headers": headers, "proxies": proxies})
        return answers[params["method"]]

    return fake_get, calls


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setenv("NETAPI_ENABLED", "true")
    monkeypatch.setattr("modules.netapi.NETAPI_API_KEY", "")


@pytest.fixture
def with_key(monkeypatch):
    monkeypatch.delenv("NETAPI_ENABLED", raising=False)
    monkeypatch.setattr("modules.netapi.NETAPI_API_KEY", "test-token")


def test_disabled_by_default(monkeypatch):
    monkeypatch.delenv("NETAPI_ENABLED", raising=False)
    monkeypatch.setattr("modules.netapi.NETAPI_API_KEY", "")
    assert is_enabled() is False
    with patch("modules.netapi.requests.get") as mock_get:
        domain = NetAPILookup().search_domain("example.com")
        ip = NetAPILookup().search_ip("203.0.113.7")
        mock_get.assert_not_called()
    for result in (domain, ip):
        assert result["status"] == "skipped"
        assert "NETAPI_ENABLED" in result["status_reason"]


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes", "on"])
def test_enabled_flag_values(monkeypatch, value):
    monkeypatch.setattr("modules.netapi.NETAPI_API_KEY", "")
    monkeypatch.setenv("NETAPI_ENABLED", value)
    assert is_enabled() is True


def test_key_alone_enables(with_key):
    assert is_enabled() is True


def test_domain_listed_with_rank(enabled):
    fake_get, calls = _by_method({
        "compromised-check": FakeResponse(200, LISTED_DOMAIN),
        "domain-rank": FakeResponse(200, RANK),
    })
    with patch("modules.netapi.requests.get", side_effect=fake_get):
        result = NetAPILookup().search_domain("example.com")

    assert result["status"] == "ok"
    assert result["listed_now"] is True
    assert result["listed_ever"] is True
    assert result["block_reason"] == "hole.cert.pl"
    assert result["threat_type"] == "cert-polska"
    assert result["registrar"] == "Example Registrar LLC"
    assert result["first_seen"] == "2026-06-19"
    assert result["rank"] == 11
    assert result["rank_in_tld"] == 10
    assert result["lookup"] is None
    assert [c["params"]["method"] for c in calls] == ["compromised-check", "domain-rank"]
    assert calls[0]["params"]["value"] == "example.com"
    assert calls[1]["params"]["domain"] == "example.com"
    assert calls[0]["url"] == "https://netapi.com/api-json/"
    assert "Authorization" not in calls[0]["headers"]


def test_domain_clean_and_unranked(enabled):
    fake_get, _ = _by_method({
        "compromised-check": FakeResponse(200, CLEAN_DOMAIN),
        "domain-rank": FakeResponse(200, NO_RANK),
    })
    with patch("modules.netapi.requests.get", side_effect=fake_get):
        result = NetAPILookup().search_domain("example.org")

    assert result["status"] == "ok"
    assert result["listed_now"] is False
    assert result["listed_ever"] is False
    assert result["in_top_1m"] is False
    assert result["rank"] is None
    assert result["rank_error"] is None


@pytest.mark.parametrize("payload", [
    {},
    {"listed_now": False},
    {"listed_ever": False},
    {"listed_now": None, "listed_ever": None},
    {"listed_now": "false", "listed_ever": "false"},
    {"listed_now": "true", "listed_ever": "true"},
    {"listed_now": 0, "listed_ever": 0},
    {"listed_now": 1, "listed_ever": 1},
    {"listed_now": True, "listed_ever": False},
])
def test_invalid_listing_flags_are_no_verdict(enabled, capsys, payload):
    fake_get, calls = _by_method({"compromised-check": FakeResponse(200, payload)})
    with patch("modules.netapi.requests.get", side_effect=fake_get):
        lookup = NetAPILookup()
        results = [lookup.search_domain("example.com"), lookup.search_ip("203.0.113.7")]

    for result in results:
        assert result["status"] == "error"
        assert "no valid listing flags" in result["error"]
        assert result["listed_now"] is None
        assert result["listed_ever"] is None
        score = score_from_results({"netapi": result, "smtp": {"exists": False}})
        assert score["categories"]["data_exposure"]["score"] == 35
        assert not [f for f in score["all_findings"] if "NetAPI" in f["message"]]
        lookup.print_result(result)
    assert len(calls) == 2
    out = capsys.readouterr().out
    assert "Not in the compromised feed" not in out
    assert "Listed in the compromised feed" not in out


@pytest.mark.parametrize("payload", [
    {},
    {"in_top_1m": "false", "rank": None},
    {"in_top_1m": False, "rank": 11},
    {"in_top_1m": True, "rank": None},
    {"in_top_1m": True, "rank": "11"},
    {"in_top_1m": True, "rank": True},
])
def test_invalid_rank_is_unknown_not_unranked(enabled, capsys, payload):
    fake_get, _ = _by_method({
        "compromised-check": FakeResponse(200, CLEAN_DOMAIN),
        "domain-rank": FakeResponse(200, payload),
    })
    with patch("modules.netapi.requests.get", side_effect=fake_get):
        lookup = NetAPILookup()
        result = lookup.search_domain("example.org")

    assert result["status"] == "ok"
    assert result["listed_now"] is False
    assert result["in_top_1m"] is None
    assert result["rank"] is None
    assert "no valid rank" in result["rank_error"]
    lookup.print_result(result)
    out = capsys.readouterr().out
    assert "Top 1M rank: unknown" in out
    assert "not in the Top 1M" not in out


def test_rank_failure_keeps_the_feed_check(enabled):
    fake_get, _ = _by_method({
        "compromised-check": FakeResponse(200, CLEAN_DOMAIN),
        "domain-rank": FakeResponse(429, RATE_LIMITED),
    })
    with patch("modules.netapi.requests.get", side_effect=fake_get):
        result = NetAPILookup().search_domain("example.org")

    assert result["status"] == "ok"
    assert result["listed_now"] is False
    assert "rate limit" in result["rank_error"]
    assert "retry in 60s" in result["rank_error"]


def test_ip_listed_without_key_makes_one_call(enabled):
    fake_get, calls = _by_method({"compromised-check": FakeResponse(200, LISTED_IP)})
    with patch("modules.netapi.requests.get", side_effect=fake_get):
        result = NetAPILookup().search_ip("203.0.113.7")

    assert result["status"] == "ok"
    assert result["target_type"] == "ip"
    assert result["listed_now"] is True
    assert result["block_reason"] == "NetAPI network sensors: service exploit"
    assert result["lookup"] is None
    assert len(calls) == 1


def test_domain_lookup_with_key(with_key):
    fake_get, calls = _by_method({
        "compromised-check": FakeResponse(200, CLEAN_DOMAIN),
        "domain-rank": FakeResponse(200, RANK),
        "lookup-domain": FakeResponse(200, LOOKUP_DOMAIN),
    })
    with patch("modules.netapi.requests.get", side_effect=fake_get):
        result = NetAPILookup().search_domain("example.com")

    assert result["status"] == "ok"
    assert [c["params"]["method"] for c in calls] == ["compromised-check", "domain-rank", "lookup-domain"]
    assert all(c["headers"]["Authorization"] == "Bearer test-token" for c in calls)
    lookup = result["lookup"]
    assert lookup["registrar"] == "Example Registrar LLC"
    assert lookup["registered_on"] == "2007-10-09"
    assert lookup["expires_on"] == "2027-10-09"
    assert lookup["ip"] == "203.0.113.10"
    assert lookup["asn"] == 64500
    assert lookup["network"] == "EXAMPLE-NET"
    assert lookup["dns_provider"] == "Example DNS"
    assert lookup["dns"] == ["ns1.example.net", "ns2.example.net"]
    assert lookup["ip_domains"] == 7964


def test_ip_lookup_with_key(with_key):
    fake_get, calls = _by_method({
        "compromised-check": FakeResponse(200, LISTED_IP),
        "lookup-ip": FakeResponse(200, LOOKUP_IP),
    })
    with patch("modules.netapi.requests.get", side_effect=fake_get):
        result = NetAPILookup().search_ip("203.0.113.7")

    assert result["status"] == "ok"
    assert calls[1]["params"] == {"method": "lookup-ip", "ip": "203.0.113.7"}
    lookup = result["lookup"]
    assert lookup["total"] == 2
    assert lookup["network"] == "EXAMPLE-NET"
    assert [d["domain"] for d in lookup["domains"]] == ["example.com", "example.net", "example.org"]
    assert [d["in_compromised_feed"] for d in lookup["domains"]] == [False, True, None]


@pytest.mark.parametrize("domains", [
    4, "example.com", True, None, {"domain": "example.com"},
    [{"domain": {"name": "synthetic.invalid"}}], [{"domain": ""}, {"domain": "  "}, {}, "example.com", None],
])
def test_malformed_ip_lookup_keeps_the_feed_check(with_key, capsys, domains):
    fake_get, _ = _by_method({
        "compromised-check": FakeResponse(200, LISTED_IP),
        "lookup-ip": FakeResponse(200, {**LOOKUP_IP, "domains": domains}),
    })
    with patch("modules.netapi.requests.get", side_effect=fake_get):
        result = NetAPILookup().search_ip("203.0.113.7")

    assert result["status"] == "ok"
    assert result["listed_now"] is True
    assert result["lookup"] is None
    assert result["lookup_error"] == "NetAPI lookup-ip returned no valid domain list"
    NetAPILookup().print_result(result)
    assert "Listed in the compromised feed now" in capsys.readouterr().out


def test_ip_lookup_without_domains_is_no_error(with_key):
    fake_get, _ = _by_method({
        "compromised-check": FakeResponse(200, LISTED_IP),
        "lookup-ip": FakeResponse(200, {"found": False, "total": 0, "network": None, "domains": []}),
    })
    with patch("modules.netapi.requests.get", side_effect=fake_get):
        result = NetAPILookup().search_ip("203.0.113.7")

    assert result["lookup"]["domains"] == []
    assert result["lookup_error"] is None


def test_ip_lookup_keeps_the_valid_rows(with_key):
    rows = [{"domain": {"name": "synthetic.invalid"}}, {"domain": "example.com", "registrar": {"name": "x"}},
            7, {"domain": None}, {"domain": "example.net", "in_compromised_feed": "false"}]
    fake_get, _ = _by_method({
        "compromised-check": FakeResponse(200, LISTED_IP),
        "lookup-ip": FakeResponse(200, {**LOOKUP_IP, "domains": rows}),
    })
    with patch("modules.netapi.requests.get", side_effect=fake_get):
        result = NetAPILookup().search_ip("203.0.113.7")

    assert result["lookup_error"] is None
    assert result["lookup"]["domains"] == [
        {"domain": "example.com", "registrar": None, "top1m_rank": None, "in_compromised_feed": None},
        {"domain": "example.net", "registrar": None, "top1m_rank": None, "in_compromised_feed": None},
    ]


def test_nested_objects_never_reach_the_card(with_key):
    nested = {"name": "synthetic.invalid"}
    fake_get, _ = _by_method({
        "compromised-check": FakeResponse(200, {
            **LISTED_DOMAIN, "matched_value": nested, "first_seen": nested, "last_seen": [nested],
            "block_reason": nested, "threat_type": nested, "registrar": {"name": nested},
        }),
        "domain-rank": FakeResponse(200, {**RANK, "rank_in_tld": nested, "snapshot_date": nested}),
        "lookup-domain": FakeResponse(200, {
            "found": True, "registrar": {"name": nested}, "registered_on": nested, "expires_on": nested,
            "ip": nested, "ip_country": nested, "network": {"asn": nested, "name": nested},
            "dns": [nested, "ns1.example.net"], "dns_provider": {"name": nested}, "ip_domains": nested,
        }),
    })
    with patch("modules.netapi.requests.get", side_effect=fake_get):
        result = NetAPILookup().search_domain("example.com")

    assert result["status"] == "ok"
    assert result["listed_now"] is True
    assert result["rank"] == 11
    assert result["lookup"]["dns"] == ["ns1.example.net"]
    assert "synthetic.invalid" not in repr(result)


def test_ipv6_skips_the_ipv4_only_lookup(with_key):
    fake_get, calls = _by_method({"compromised-check": FakeResponse(200, CLEAN_DOMAIN)})
    with patch("modules.netapi.requests.get", side_effect=fake_get):
        result = NetAPILookup().search_ip("2001:db8::1")

    assert result["status"] == "ok"
    assert len(calls) == 1
    assert result["lookup"] is None


@pytest.mark.parametrize("status_code", [401, 403])
def test_rejected_key_keeps_the_free_part(with_key, status_code):
    fake_get, _ = _by_method({
        "compromised-check": FakeResponse(200, LISTED_DOMAIN),
        "domain-rank": FakeResponse(200, RANK),
        "lookup-domain": FakeResponse(status_code, MISSING_TOKEN),
    })
    with patch("modules.netapi.requests.get", side_effect=fake_get):
        result = NetAPILookup().search_domain("example.com")

    assert result["status"] == "ok"
    assert result["listed_now"] is True
    assert result["lookup"] is None
    assert f"returned {status_code} missing_token" in result["lookup_error"]


def test_rejected_key_retries_free_methods_without_it(with_key):
    invalid = {"error": {"code": "invalid_token", "message": "Incorrect token."}}
    calls = []

    def fake_get(url, params=None, headers=None, timeout=None, proxies=None):
        calls.append((params["method"], "Authorization" in headers))
        if "Authorization" in headers:
            return FakeResponse(403, invalid)
        return {"compromised-check": FakeResponse(200, LISTED_DOMAIN), "domain-rank": FakeResponse(200, RANK)}[params["method"]]

    with patch("modules.netapi.requests.get", side_effect=fake_get):
        result = NetAPILookup().search_domain("example.com")

    assert result["status"] == "ok"
    assert result["listed_now"] is True
    assert result["rank"] == 11
    assert "403 invalid_token" in result["lookup_error"]
    assert calls == [
        ("compromised-check", True), ("compromised-check", False),
        ("domain-rank", True), ("domain-rank", False),
        ("lookup-domain", True),
    ]


def test_feed_check_rate_limited(enabled):
    fake_get, calls = _by_method({"compromised-check": FakeResponse(429, RATE_LIMITED)})
    with patch("modules.netapi.requests.get", side_effect=fake_get):
        result = NetAPILookup().search_domain("example.com")

    assert result["status"] == "rate_limited"
    assert "retry in 60s" in result["status_reason"]
    assert result["error"] is None
    assert len(calls) == 1


def test_feed_check_server_error(enabled):
    fake_get, _ = _by_method({"compromised-check": FakeResponse(500, raise_json=True)})
    with patch("modules.netapi.requests.get", side_effect=fake_get):
        result = NetAPILookup().search_ip("203.0.113.7")

    assert result["status"] == "error"
    assert result["error"] == "NetAPI compromised-check returned 500"


def test_feed_check_json_error_body(enabled):
    body = {"error": {"code": "invalid_value", "message": "Not a domain, URL or IP."}}
    fake_get, _ = _by_method({"compromised-check": FakeResponse(400, body)})
    with patch("modules.netapi.requests.get", side_effect=fake_get):
        result = NetAPILookup().search_domain("example.com")

    assert result["status"] == "error"
    assert "400 invalid_value" in result["error"]


def test_non_json_answer(enabled):
    fake_get, _ = _by_method({"compromised-check": FakeResponse(200, raise_json=True)})
    with patch("modules.netapi.requests.get", side_effect=fake_get):
        result = NetAPILookup().search_domain("example.com")

    assert result["status"] == "error"
    assert "non-JSON" in result["error"]


def test_timeout(enabled):
    with patch("modules.netapi.requests.get", side_effect=requests.Timeout()):
        result = NetAPILookup().search_domain("example.com")

    assert result["status"] == "error"
    assert "did not respond" in result["error"]


def test_invalid_ip_makes_no_request(enabled):
    with patch("modules.netapi.requests.get") as mock_get:
        result = NetAPILookup().search_ip("not-an-ip")
        mock_get.assert_not_called()
    assert result["status"] == "error"


def test_empty_domain(enabled):
    with patch("modules.netapi.requests.get") as mock_get:
        result = NetAPILookup().search_domain("")
        mock_get.assert_not_called()
    assert result["status"] == "error"


def test_module_proxy_is_used(enabled, monkeypatch):
    monkeypatch.setenv("MODULE_PROXY", "socks5://127.0.0.1:9050")
    fake_get, calls = _by_method({
        "compromised-check": FakeResponse(200, CLEAN_DOMAIN),
        "domain-rank": FakeResponse(200, NO_RANK),
    })
    with patch("modules.netapi.requests.get", side_effect=fake_get):
        NetAPILookup().search_domain("example.org")

    assert calls[0]["proxies"] == {"http": "socks5://127.0.0.1:9050", "https": "socks5://127.0.0.1:9050"}


def test_print_result_lines(enabled, capsys):
    fake_get, _ = _by_method({
        "compromised-check": FakeResponse(200, LISTED_DOMAIN),
        "domain-rank": FakeResponse(200, RANK),
    })
    with patch("modules.netapi.requests.get", side_effect=fake_get):
        lookup = NetAPILookup()
        lookup.print_result(lookup.search_domain("example.com"))

    out = capsys.readouterr().out
    assert "Listed in the compromised feed now" in out
    assert "hole.cert.pl" in out
    assert "Top 1M rank: 11" in out
