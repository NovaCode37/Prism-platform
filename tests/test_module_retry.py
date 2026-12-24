import os
import sys
from collections import Counter

import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import modules as modules_pkg
from modules.cert_transparency import CertTransparency
from modules.censys_lookup import CensysLookup
from modules.crypto_lookup import CryptoLookup
from modules.darkweb_search import DarkWebSearch
from modules.email_header_analyzer import _geoip
from modules.extra_tools import GeoIPLookup, WebsiteAnalyzer
from modules.github_recon import GitHubRecon
from modules.gravatar import GravatarRecon
from modules.hlr_lookup import HLRLookup
from modules.hudsonrock import HudsonRockLookup
from modules.hunter import EmailRepLookup
from modules.leak_lookup import LeakLookup
from modules.lunar import LunarLookup
from modules.onion_checker import OnionChecker
from modules.rdap import RDAPLookup
from modules.shodan_lookup import ShodanLookup
from modules.telegram_lookup import TelegramLookup
from modules.threat_intel import AbuseIPDB, VirusTotal
from modules.url_scanner import URLScanner
from modules.wayback import WaybackMachine
from modules.module_status import ERROR, OK, RATE_LIMITED, classify


class FakeResponse:
    def __init__(self, status_code=200, data=None):
        self.status_code = status_code
        self._data = [] if data is None else data

    def json(self):
        return self._data


CERTS = [
    {
        "id": 1,
        "entry_timestamp": "2024-01-01T00:00:00",
        "not_before": "2024-01-01",
        "not_after": "2025-01-01",
        "common_name": "example.com",
        "issuer_name": "O=Test CA",
        "name_value": "example.com\nwww.example.com",
    }
]

CDX_ROWS = [
    ["timestamp", "statuscode", "mimetype", "length"],
    ["20200101120000", "200", "text/html", "12000"],
]

CDX_URL_ROWS = [
    ["original"],
    ["https://example.com/admin"],
]


def stub(monkeypatch, *outcomes, fallback=None):
    """Answer each request with the next outcome: a FakeResponse or an exception.

    `fallback` answers the certspotter request the CT module makes when crt.sh
    has failed (#379). It is not part of the outcome sequence, so a test about
    retries stays about retries: use `crt_sh_calls(calls)` to count the attempts
    against crt.sh itself.
    """
    calls = []

    def fake_get(url, **kwargs):
        calls.append({"url": url, "kwargs": kwargs})
        if fallback is not None and "certspotter" in url:
            if isinstance(fallback, Exception):
                raise fallback
            return fallback
        outcome = outcomes[len(crt_sh_calls(calls)) - 1]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(requests, "get", fake_get)
    return calls


def crt_sh_calls(calls) -> list:
    """The calls that went to the retried source, without the CT fallback."""
    return [call for call in calls if "certspotter" not in call["url"]]


def test_crt_sh_503_is_retried_and_the_result_is_parsed(monkeypatch):
    calls = stub(monkeypatch, FakeResponse(503), FakeResponse(200, CERTS))

    result = CertTransparency().search("example.com")

    assert len(calls) == 2
    assert result["error"] is None
    assert result["total_certs"] == 1
    assert "www.example.com" in result["subdomains"]


def test_a_source_that_stays_down_still_reports_the_failure(monkeypatch):
    calls = stub(
        monkeypatch,
        *[FakeResponse(503)] * modules_pkg.RETRY_ATTEMPTS,
        fallback=FakeResponse(503),
    )

    result = CertTransparency().search("example.com")

    assert len(crt_sh_calls(calls)) == modules_pkg.RETRY_ATTEMPTS
    assert result["status"] == RATE_LIMITED
    assert "503" in result["status_reason"]
    assert "try again later" in result["status_reason"].lower()


def test_crtsh_429_after_retries_reports_rate_limit_if_fallback_fails(monkeypatch):
    calls = stub(
        monkeypatch,
        *[FakeResponse(429)] * modules_pkg.RETRY_ATTEMPTS,
        fallback=FakeResponse(503),
    )

    result = CertTransparency().search("example.com")

    assert len(crt_sh_calls(calls)) == modules_pkg.RETRY_ATTEMPTS
    assert result["status"] == RATE_LIMITED
    assert "try again later" in result["status_reason"].lower()


def test_an_answer_is_not_retried(monkeypatch):
    calls = stub(monkeypatch, FakeResponse(404), fallback=FakeResponse(404))

    result = CertTransparency().search("example.com")

    assert len(crt_sh_calls(calls)) == 1
    assert "404" in result["error"]


def test_a_timeout_is_retried(monkeypatch):
    calls = stub(monkeypatch, requests.Timeout("read timed out"), FakeResponse(200, CERTS))

    result = CertTransparency().search("example.com")

    assert len(calls) == 2
    assert result["error"] is None
    assert result["total_certs"] == 1


def test_timeouts_that_outlive_the_retries_keep_the_timeout_error(monkeypatch):
    calls = stub(
        monkeypatch,
        *[requests.Timeout("read timed out")] * modules_pkg.RETRY_ATTEMPTS,
        fallback=requests.Timeout("read timed out"),
    )

    result = CertTransparency().search("example.com")

    assert len(crt_sh_calls(calls)) == modules_pkg.RETRY_ATTEMPTS
    assert "timed out" in result["error"]
    assert result["status"] == ERROR


def test_empty_crtsh_answer_is_ok(monkeypatch):
    calls = stub(monkeypatch, FakeResponse(200, []))

    result = CertTransparency().search("example.com")

    assert len(crt_sh_calls(calls)) == 1
    assert result["status"] == OK
    assert result["error"] is None
    assert result["certificates"] == []


def test_cdx_snapshots_retry_a_transient_503(monkeypatch):
    calls = stub(monkeypatch, FakeResponse(503), FakeResponse(200, CDX_ROWS))

    result = WaybackMachine().get_snapshots("example.com")

    assert len(calls) == 2
    assert result["error"] is None
    assert result["total_snapshots"] == 1
    assert "web.archive.org" in result["snapshots"][0]["wayback_url"]


def test_cdx_url_harvest_retries_a_transient_504(monkeypatch):
    calls = stub(monkeypatch, FakeResponse(504), FakeResponse(200, CDX_URL_ROWS))

    result = WaybackMachine().get_all_urls("example.com")

    assert len(calls) == 2
    assert result["error"] is None
    assert result["urls"] == ["https://example.com/admin"]


def test_a_staying_down_cdx_api_still_reports_the_failure(monkeypatch):
    calls = stub(monkeypatch, *[FakeResponse(503)] * modules_pkg.RETRY_ATTEMPTS)

    result = WaybackMachine().get_snapshots("example.com")

    assert len(calls) == modules_pkg.RETRY_ATTEMPTS
    assert result["status"] == RATE_LIMITED
    assert "503" in result["status_reason"]
    assert "try again later" in result["status_reason"].lower()


def test_cdx_429_after_retries_reports_rate_limit(monkeypatch):
    calls = stub(monkeypatch, *[FakeResponse(429)] * modules_pkg.RETRY_ATTEMPTS)

    result = WaybackMachine().get_snapshots("example.com")

    assert len(calls) == modules_pkg.RETRY_ATTEMPTS
    assert result["status"] == RATE_LIMITED
    assert "try again later" in result["status_reason"].lower()


def test_cdx_timeout_after_retries_is_error(monkeypatch):
    calls = stub(
        monkeypatch,
        *[requests.Timeout("read timed out")] * modules_pkg.RETRY_ATTEMPTS,
    )

    result = WaybackMachine().get_snapshots("example.com")

    assert len(calls) == modules_pkg.RETRY_ATTEMPTS
    assert result["status"] == ERROR
    assert "timed out" in result["error"]


def test_empty_cdx_answers_are_ok(monkeypatch):
    stub(monkeypatch, FakeResponse(200, []))

    result = WaybackMachine().get_snapshots("example.com")

    assert result["status"] == OK
    assert result["error"] is None
    assert result["snapshots"] == []


def test_empty_cdx_url_harvest_is_ok(monkeypatch):
    stub(monkeypatch, FakeResponse(200, []))

    result = WaybackMachine().get_all_urls("example.com")

    assert result["status"] == OK
    assert result["error"] is None
    assert result["urls"] == []


@pytest.mark.parametrize("status_code", [429, 503])
def test_availability_rate_limit_is_annotated(monkeypatch, status_code):
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: FakeResponse(status_code))

    result = WaybackMachine().check_availability("https://example.com")

    assert result["status"] == RATE_LIMITED
    assert "try again later" in result["status_reason"].lower()


def test_retries_reuse_the_proxies_and_the_per_attempt_timeout(monkeypatch):
    monkeypatch.setenv("MODULE_PROXY", "http://proxy.test:8080")
    calls = stub(monkeypatch, FakeResponse(502), FakeResponse(200, CERTS))

    result = CertTransparency().search("example.com")

    assert result["error"] is None
    assert len(calls) == 2
    for call in calls:
        assert call["kwargs"]["proxies"] == {
            "http": "http://proxy.test:8080",
            "https": "http://proxy.test:8080",
        }
        assert call["kwargs"]["timeout"] == 30


class Answer(FakeResponse):
    def __init__(self, status_code=200, data=None, text="", headers=None):
        super().__init__(status_code, data)
        self.text = text
        self.headers = headers or {}


def serve(monkeypatch, answer_for):
    """Answer `requests.get` and `Session.get` with `answer_for(url, nth_call)`."""
    calls = Counter()

    def fake_get(url, **kwargs):
        calls[url] += 1
        answer = answer_for(url, calls[url])
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(requests, "get", fake_get)
    monkeypatch.setattr(requests.Session, "get", lambda self, url, **kwargs: fake_get(url, **kwargs))
    return calls


def keyless(module, **attributes):
    for name, value in attributes.items():
        setattr(module, name, value)
    return module


RDAP_BOOTSTRAP = Answer(data={"services": [[["com"], ["https://rdap.example/"]]]})
RDAP_DOMAIN = Answer(data={"events": [{"eventAction": "registration", "eventDate": "2001-01-01"}]})
IPINFO = Answer(data={"ip": "8.8.8.8", "city": "Mountain View", "country": "US"})

# name: (lookup, {part of the url: the healthy answer})
RETRIED = {
    "crypto-btc": (
        lambda: CryptoLookup().lookup("1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa"),
        {
            "coingecko": Answer(data={"bitcoin": {"usd": 100000}}),
            "blockchain.info": Answer(data={"final_balance": 100000000, "n_tx": 3}),
        },
    ),
    "crypto-eth": (
        lambda: CryptoLookup().lookup("0x" + "a" * 40),
        {
            "coingecko": Answer(data={"ethereum": {"usd": 4000}}),
            "ethplorer": Answer(data={"ETH": {"balance": 2, "txCount": 5}}),
        },
    ),
    "crypto-ltc": (
        lambda: CryptoLookup().lookup("L" + "a" * 30),
        {
            "coingecko": Answer(data={"litecoin": {"usd": 90}}),
            "blockcypher": Answer(data={"final_balance": 100000000, "n_tx": 1}),
        },
    ),
    "darkweb": (
        lambda: DarkWebSearch().search("example"),
        {"tor.link": Answer(data={"results": [{"title": "Example", "url": "http://a.onion"}]})},
    ),
    "email-header-geoip": (lambda: _geoip("8.8.8.8"), {"ipinfo.io": IPINFO}),
    "geoip": (lambda: keyless(GeoIPLookup(), api_key="").lookup("8.8.8.8"), {"ipinfo.io": IPINFO}),
    "website": (
        lambda: WebsiteAnalyzer().analyze("https://example.com"),
        {"example.com": Answer(text="<title>Example</title>")},
    ),
    "github": (
        lambda: GitHubRecon().lookup("octocat"),
        {
            "/repos": Answer(data=[{"stargazers_count": 7, "language": "Python"}]),
            "/events/public": Answer(data=[]),
            "/users/octocat": Answer(data={"name": "Octocat"}),
        },
    ),
    "gravatar": (
        lambda: GravatarRecon().lookup("a@example.com"),
        {"gravatar.com": Answer(data={"entry": [{"displayName": "Ada"}]})},
    ),
    "hlr-numlookup": (
        lambda: HLRLookup().reverse_lookup("+14155552671"),
        {"numlookupapi": Answer(data={"city": "San Francisco", "carrier": "AT&T"})},
    ),
    "hlr-ru-sites": (
        lambda: HLRLookup().reverse_lookup("+79161234567"),
        {
            "numlookupapi": Answer(data={"city": "Moscow"}),
            "kto-zvonil.ru": Answer(text="ok"),
            "zvonili.com": Answer(text="ok"),
        },
    ),
    "hudsonrock": (
        lambda: HudsonRockLookup()._request("search-by-domain", {"domain": "example.com"}, {}),
        {"hudsonrock.com": Answer(data={"total": 4})},
    ),
    "email-reputation": (
        lambda: EmailRepLookup()._check_disposable("example.com"),
        {"kickbox": Answer(data={"disposable": True})},
    ),
    "leak-xposedornot": (
        lambda: LeakLookup().check_email_xon("a@example.com"),
        {"xposedornot": Answer(data={"breaches": [["Adobe"]]})},
    ),
    "leak-leakcheck": (
        lambda: LeakLookup().check_email_leakcheck("a@example.com"),
        {"leakcheck": Answer(data={"sources": [{"name": "Adobe"}]})},
    ),
    "leak-pwned-password": (
        lambda: LeakLookup().check_password_pwned("password"),
        {"pwnedpasswords": Answer(text="1E4C9B93F3F0682250B6CF8331B7EE68FD8:42")},
    ),
    "lunar": (
        lambda: LunarLookup()._request("example.com", {}),
        {"lunarcyber": Answer(data={"status": "ok"})},
    ),
    "onion": (
        lambda: OnionChecker().check("example"),
        {
            "/search/": Answer(text='<li class="result"><a href="http://examplea2b3c4d5e6f7g2.onion/x">example</a>'),
            "ahmia.fi": Answer(text='<input type="hidden" name="t" value="1">'),
        },
    ),
    "rdap": (
        lambda: RDAPLookup().lookup("example.com"),
        {"data.iana.org": RDAP_BOOTSTRAP, "rdap.example": RDAP_DOMAIN},
    ),
    "rdap-redirect": (
        lambda: RDAPLookup().lookup("example.com"),
        {
            "data.iana.org": RDAP_BOOTSTRAP,
            "rdap.example": Answer(302, headers={"location": "https://moved.test/example.com"}),
            "moved.test": RDAP_DOMAIN,
        },
    ),
    "shodan-internetdb": (
        lambda: keyless(ShodanLookup(), api_key="").host_info("8.8.8.8"),
        {"internetdb": Answer(data={"ports": [53, 443]})},
    ),
    "telegram-username": (
        lambda: TelegramLookup().lookup_username("durov"),
        {"t.me": Answer(text='<meta property="og:title" content="Pavel Durov">tgme_page_photo')},
    ),
    "telegram-id": (
        lambda: TelegramLookup().lookup_id("42", bot_token="test-token"),
        {"api.telegram.org": Answer(data={"ok": True, "result": {"first_name": "Ada"}})},
    ),
}

# Every request here spends a metered quota, so a failure is reported, not retried.
METERED = {
    "shodan-host": lambda: keyless(ShodanLookup(), api_key="k").host_info("8.8.8.8"),
    "shodan-search": lambda: keyless(ShodanLookup(), api_key="k").search("nginx"),
    "censys": lambda: keyless(CensysLookup(), pat="k").search_ip("8.8.8.8"),
    "virustotal": lambda: keyless(VirusTotal(), api_key="k").check_ip("8.8.8.8"),
    "abuseipdb": lambda: keyless(AbuseIPDB(), api_key="k").check_ip("8.8.8.8"),
    "hibp": lambda: keyless(LeakLookup(), hibp_key="k").check_email_hibp("a@example.com"),
    "numverify": lambda: keyless(HLRLookup(), api_key="k")._numverify_lookup("+14155552671"),
}


def healthy(answers, url):
    return next(answer for part, answer in answers.items() if part in url)


@pytest.fixture
def no_cached_prices(monkeypatch):
    def forget():
        monkeypatch.setattr(CryptoLookup, "_prices_cache", None)
        monkeypatch.setattr(CryptoLookup, "_prices_error", None)

    forget()
    return forget


@pytest.mark.parametrize("failure", [Answer(503), requests.Timeout("read timed out")], ids=["503", "timeout"])
@pytest.mark.parametrize("name", RETRIED)
def test_a_transient_failure_does_not_change_the_result(monkeypatch, no_cached_prices, name, failure):
    lookup, answers = RETRIED[name]
    serve(monkeypatch, lambda url, nth: healthy(answers, url))
    expected = lookup()
    no_cached_prices()

    calls = serve(monkeypatch, lambda url, nth: failure if nth == 1 else healthy(answers, url))
    result = lookup()

    assert result == expected
    assert classify(result) == OK
    assert len(calls) == len(answers)
    assert set(calls.values()) == {2}


@pytest.mark.parametrize("name", RETRIED)
def test_a_rate_limit_is_not_retried(monkeypatch, no_cached_prices, name):
    lookup, _ = RETRIED[name]
    calls = serve(monkeypatch, lambda url, nth: Answer(429))

    try:
        lookup()
    except Exception as error:
        assert "rate limit" in str(error)

    assert calls
    assert set(calls.values()) == {1}


@pytest.mark.parametrize("name", METERED)
def test_a_metered_request_is_sent_once(monkeypatch, name):
    calls = serve(monkeypatch, lambda url, nth: Answer(503))

    METERED[name]()

    assert sum(calls.values()) == 1


def test_virustotal_result_requests_are_sent_once(monkeypatch):
    submitted = Answer(data={"data": {"id": "analysis-1"}})
    monkeypatch.setattr(requests, "post", lambda *args, **kwargs: submitted)
    monkeypatch.setattr("modules.url_scanner.VIRUSTOTAL_API_KEY", "k")
    monkeypatch.setattr("modules.url_scanner.time.sleep", lambda seconds: None)
    calls = serve(monkeypatch, lambda url, nth: Answer(503))

    keyless(VirusTotal(), api_key="k").check_url("https://example.com")
    URLScanner().scan("https://example.com")

    assert list(calls.values()) == [2]
