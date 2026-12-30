import os
import sys
from unittest.mock import patch

import pytest
import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from modules.darkeye import DarkEyeLookup


class FakeResponse:
    def __init__(self, status_code=200, payload=None, raise_json=False):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self._raise_json = raise_json

    def json(self):
        if self._raise_json:
            raise ValueError("not json")
        return self._payload


HIBR_RANSOMWARE = {
    "success": True,
    "results": [
        {
            "id": "a1",
            "post_title": "Example Corp",
            "website": "example.com",
            "group_name": "akira",
            "country": "US",
            "discovered": "2026-11-02 10:00:00",
            "post_url": "http://leak.example/a1",
            "Identities Found": 12,
        }
    ],
    "pagination": {"current_page": 1, "total_pages": 1, "has_next": False},
}

HIBR_BREACH = {
    "success": True,
    "results": [{"id": "b1", "post_title": "Example customer database", "website": "example.com"}],
    "pagination": {"current_page": 1, "total_pages": 1, "has_next": False},
}

BREACH_HOUSE = {
    "ransomware": {"total": 1, "results": [{"id": 77, "victim_id": 77, "post_title": "Example Corp", "group_name": "akira"}]},
    "breaches": {"total": 3, "results": [{"id": "br-1", "post_title": "Example leak"}]},
    "leads": {"total": 0, "results": []},
    "stealers": {"total": 1, "results": [{"id": "st-1", "website": "example.com"}]},
}


def respond(routes):
    def fake_get(url, params=None, headers=None, **kwargs):
        if "breach.house" in url:
            return routes["breach_house"]
        return routes[(params or {}).get("dataset")]
    return fake_get


@pytest.fixture
def keys(monkeypatch):
    monkeypatch.setenv("DARKEYE_HIBR_API_KEY", "hibr-key")
    monkeypatch.setenv("DARKEYE_BREACHHOUSE_API_KEY", "bh-key")


def test_skipped_without_keys(monkeypatch):
    monkeypatch.delenv("DARKEYE_HIBR_API_KEY", raising=False)
    monkeypatch.delenv("DARKEYE_BREACHHOUSE_API_KEY", raising=False)
    with patch("modules.darkeye.get_with_retry") as mock_get:
        result = DarkEyeLookup().search_domain("example.com")
    assert result["status"] == "skipped"
    assert result["records"] == []
    mock_get.assert_not_called()


def test_domain_search_tags_product_and_category(keys):
    routes = {
        "ransomware": FakeResponse(payload=HIBR_RANSOMWARE),
        "breach": FakeResponse(payload=HIBR_BREACH),
        "breach_house": FakeResponse(payload=BREACH_HOUSE),
    }
    with patch("modules.darkeye.get_with_retry", side_effect=respond(routes)) as mock_get:
        result = DarkEyeLookup().search_domain("Example.com.")

    assert result["status"] == "ok"
    assert result["target"] == "example.com"
    assert result["total"] == 5
    tags = [(r["product"], r["category"], r["id"]) for r in result["records"]]
    assert tags == [
        ("HaveIBeenRansom", "ransomware", "a1"),
        ("HaveIBeenRansom", "breach", "b1"),
        ("Breach House", "ransomware", "77"),
        ("Breach House", "breach", "br-1"),
        ("Breach House", "stealer", "st-1"),
    ]
    first = result["records"][0]
    assert first["group"] == "akira"
    assert first["identities_found"] == 12

    urls = [c.args[0] for c in mock_get.call_args_list]
    assert urls[0] == "https://haveibeenransom.com/api/metadata/domain/example.com/1"
    assert urls[-1] == "https://breach.house/api/v1/search"
    for call in mock_get.call_args_list:
        assert call.kwargs["headers"]["Authorization"].startswith("Bearer ")
    assert mock_get.call_args_list[-1].kwargs["params"] == {"q": "example.com", "limit": 25}

    products = {p["product"]: p for p in result["products"]}
    assert products["HaveIBeenRansom"]["status"] == "ok"
    assert products["Breach House"]["truncated"] is True


def test_email_with_only_breach_house_key(monkeypatch):
    monkeypatch.delenv("DARKEYE_HIBR_API_KEY", raising=False)
    monkeypatch.setenv("DARKEYE_BREACHHOUSE_API_KEY", "bh-key")
    with patch("modules.darkeye.get_with_retry", return_value=FakeResponse(payload=BREACH_HOUSE)) as mock_get:
        result = DarkEyeLookup().search_email("User@Example.com")

    assert result["status"] == "ok"
    assert result["target_type"] == "email"
    assert mock_get.call_count == 1
    assert mock_get.call_args.kwargs["params"]["q"] == "user@example.com"
    products = {p["product"]: p["status"] for p in result["products"]}
    assert products == {"HaveIBeenRansom": "skipped", "Breach House": "ok"}


def test_hibr_pages_until_has_next_is_false(monkeypatch):
    monkeypatch.setenv("DARKEYE_HIBR_API_KEY", "hibr-key")
    monkeypatch.delenv("DARKEYE_BREACHHOUSE_API_KEY", raising=False)
    page1 = {"results": [{"id": "p1"}], "pagination": {"has_next": True}}
    page2 = {"results": [{"id": "p2"}, {"id": "p1"}], "pagination": {"has_next": False}}
    empty = {"results": [], "pagination": {"has_next": False}}
    responses = [FakeResponse(payload=page1), FakeResponse(payload=page2), FakeResponse(payload=empty)]
    with patch("modules.darkeye.get_with_retry", side_effect=responses) as mock_get:
        result = DarkEyeLookup().search_email("user@example.com")

    urls = [c.args[0] for c in mock_get.call_args_list]
    assert urls[0].endswith("/metadata/email/user%40example.com/1")
    assert urls[1].endswith("/metadata/email/user%40example.com/2")
    assert [r["id"] for r in result["records"]] == ["p1", "p2"]
    assert result["products"][0]["truncated"] is False


def test_hibr_marks_truncated_at_max_pages(monkeypatch):
    monkeypatch.setenv("DARKEYE_HIBR_API_KEY", "hibr-key")
    monkeypatch.delenv("DARKEYE_BREACHHOUSE_API_KEY", raising=False)
    more = {"results": [{"id": "x"}], "pagination": {"has_next": True}}
    with patch("modules.darkeye.get_with_retry", return_value=FakeResponse(payload=more)) as mock_get:
        result = DarkEyeLookup(max_pages=1).search_domain("example.com")

    assert mock_get.call_count == 2
    assert result["products"][0]["truncated"] is True


def test_one_product_failing_keeps_the_other(keys):
    routes = {
        "ransomware": FakeResponse(payload={"success": False, "message": "Plan does not include API access"}),
        "breach": FakeResponse(payload=HIBR_BREACH),
        "breach_house": FakeResponse(payload=BREACH_HOUSE),
    }
    with patch("modules.darkeye.get_with_retry", side_effect=respond(routes)):
        result = DarkEyeLookup().search_domain("example.com")

    assert result["status"] == "ok"
    products = {p["product"]: p for p in result["products"]}
    assert products["HaveIBeenRansom"]["status"] == "error"
    assert products["HaveIBeenRansom"]["error"] == "Plan does not include API access"
    assert all(r["product"] == "Breach House" for r in result["records"])


@pytest.mark.parametrize("pagination", [["bad"], "bad", 1, True])
def test_malformed_hibr_pagination_keeps_breach_house(keys, pagination):
    routes = {
        "ransomware": FakeResponse(payload={"results": [], "pagination": pagination}),
        "breach": FakeResponse(payload=HIBR_BREACH),
        "breach_house": FakeResponse(payload=BREACH_HOUSE),
    }
    with patch("modules.darkeye.get_with_retry", side_effect=respond(routes)):
        result = DarkEyeLookup().search_domain("example.com")

    assert result["status"] == "ok"
    products = {p["product"]: p for p in result["products"]}
    assert products["HaveIBeenRansom"]["status"] == "error"
    assert "pagination" in products["HaveIBeenRansom"]["error"]
    assert products["Breach House"]["status"] == "ok"
    assert result["records"]
    assert all(r["product"] == "Breach House" for r in result["records"])


@pytest.mark.parametrize("bad", [1762077600, 1.5, True, {"en": "Example"}, ["Example"]])
def test_malformed_record_fields_become_null_and_keep_valid_siblings(keys, bad):
    malformed = {
        "id": {"oid": "a0"},
        "post_title": bad,
        "website": bad,
        "group_name": bad,
        "country": bad,
        "discovered": bad,
        "post_url": bad,
        "Identities Found": [bad],
    }
    ransomware = {**HIBR_RANSOMWARE, "results": [malformed, *HIBR_RANSOMWARE["results"]]}
    breach_house = {**BREACH_HOUSE, "breaches": {"total": 2, "results": [malformed, *BREACH_HOUSE["breaches"]["results"]]}}
    routes = {
        "ransomware": FakeResponse(payload=ransomware),
        "breach": FakeResponse(payload=HIBR_BREACH),
        "breach_house": FakeResponse(payload=breach_house),
    }
    with patch("modules.darkeye.get_with_retry", side_effect=respond(routes)):
        result = DarkEyeLookup().search_domain("example.com")

    assert result["status"] == "ok"
    assert all(p["status"] == "ok" for p in result["products"])
    fields = ("id", "title", "website", "group", "country", "discovered", "post_url")
    assert all(r[f] is None or isinstance(r[f], str) for r in result["records"] for f in fields)
    blank = [r for r in result["records"] if r["id"] is None]
    assert [r["product"] for r in blank] == ["HaveIBeenRansom", "Breach House"]
    assert all(r[f] is None for r in blank for f in (*fields, "identities_found"))
    kept = {(r["product"], r["id"]): r for r in result["records"] if r["id"] is not None}
    assert kept[("HaveIBeenRansom", "a1")]["title"] == "Example Corp"
    assert kept[("HaveIBeenRansom", "a1")]["discovered"] == "2026-11-02 10:00:00"
    assert kept[("HaveIBeenRansom", "a1")]["identities_found"] == 12
    assert kept[("Breach House", "br-1")]["title"] == "Example leak"
    assert kept[("Breach House", "77")]["group"] == "akira"


@pytest.mark.parametrize("message", [["bad"], {"detail": "bad"}, 7])
def test_malformed_hibr_error_message_is_replaced(keys, message):
    routes = {
        "ransomware": FakeResponse(payload={"success": False, "message": message}),
        "breach_house": FakeResponse(payload=BREACH_HOUSE),
    }
    with patch("modules.darkeye.get_with_retry", side_effect=respond(routes)):
        result = DarkEyeLookup().search_domain("example.com")
    assert result["products"][0]["error"] == "HaveIBeenRansom reported an error"
    assert result["products"][1]["status"] == "ok"


def test_request_exception_text_is_not_returned(keys):
    secret = "HTTPSConnectionPool(host='proxy.internal', port=3128): user:pass@proxy.internal"
    with patch("modules.darkeye.get_with_retry", side_effect=requests.ConnectionError(secret)):
        result = DarkEyeLookup().search_domain("example.com")
    assert result["status"] == "error"
    assert [p["error"] for p in result["products"]] == [
        "HaveIBeenRansom could not be reached",
        "Breach House could not be reached",
    ]
    assert "proxy.internal" not in str(result)


def test_rate_limited_when_every_product_is(keys):
    with patch("modules.darkeye.get_with_retry", return_value=FakeResponse(status_code=429)):
        result = DarkEyeLookup().search_domain("example.com")
    assert result["status"] == "rate_limited"


def test_invalid_key_is_an_error(monkeypatch):
    monkeypatch.setenv("DARKEYE_HIBR_API_KEY", "bad")
    monkeypatch.delenv("DARKEYE_BREACHHOUSE_API_KEY", raising=False)
    with patch("modules.darkeye.get_with_retry", return_value=FakeResponse(status_code=401)):
        result = DarkEyeLookup().search_domain("example.com")
    assert result["status"] == "error"
    assert "Invalid HaveIBeenRansom API key" in result["status_reason"]


def test_unexpected_breach_house_shape_is_an_error(monkeypatch):
    monkeypatch.delenv("DARKEYE_HIBR_API_KEY", raising=False)
    monkeypatch.setenv("DARKEYE_BREACHHOUSE_API_KEY", "bh-key")
    with patch("modules.darkeye.get_with_retry", return_value=FakeResponse(payload={"ransomware": []})):
        result = DarkEyeLookup().search_domain("example.com")
    assert result["status"] == "error"


def test_non_json_is_an_error(monkeypatch):
    monkeypatch.delenv("DARKEYE_HIBR_API_KEY", raising=False)
    monkeypatch.setenv("DARKEYE_BREACHHOUSE_API_KEY", "bh-key")
    with patch("modules.darkeye.get_with_retry", return_value=FakeResponse(raise_json=True)):
        result = DarkEyeLookup().search_domain("example.com")
    assert result["status"] == "error"


def test_empty_target_is_an_error(keys):
    with patch("modules.darkeye.get_with_retry") as mock_get:
        result = DarkEyeLookup().search_email("  ")
    assert result["status"] == "error"
    mock_get.assert_not_called()
