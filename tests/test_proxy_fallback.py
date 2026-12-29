"""Pass through Requests' proxy resolution, but never open a network socket."""

import json
from io import BytesIO
from unittest.mock import MagicMock

import pytest
import requests
from urllib3.exceptions import MaxRetryError, ProxyError as PoolProxyError, SSLError as PoolSSLError

from modules import get_with_retry
from modules.extra_tools import GeoIPLookup
from web import app

PROXY = "http://proxy.test:8080"
PROXIES = {"https": PROXY}
IPINFO = "https://ipinfo.io/192.0.2.1/json"
PROVIDER = {"name": "example", "url": "https://model.test/completions", "key": "secret", "model": "sample"}


@pytest.fixture
def transport(monkeypatch):
    monkeypatch.setenv("PROXY_DIRECT_FALLBACK", "true")
    monkeypatch.setenv("MODULE_PROXY", PROXY)
    monkeypatch.setattr(app.config, "LLM_PROXIES", PROXIES)
    monkeypatch.setenv("https_proxy", "http://environment.test:8888")
    monkeypatch.setenv("ALL_PROXY", "http://other.test:8888")
    calls, outcomes = [], []

    def send(session, request, **options):
        calls.append((request, options))
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        response = requests.Response()
        response.status_code, data = outcome
        response._content = json.dumps(data).encode()
        return response

    monkeypatch.setattr(requests.Session, "send", send)
    return calls, outcomes


def test_geoip_direct_once_then_next_call_uses_proxy_again(transport, caplog, monkeypatch):
    monkeypatch.setattr("socket.gethostbyname", lambda _: "192.0.2.1")
    calls, outcomes = transport
    outcomes.extend([requests.ReadTimeout("sensitive"), (200, {"city": "First"}), (200, {"city": "Second"})])
    geo = GeoIPLookup()
    geo.api_key = "private-token"
    assert geo.lookup("example.test")["city"] == "First"
    assert geo.lookup("example.test")["city"] == "Second"
    assert [opts["proxies"].get("https") for _, opts in calls] == [PROXY, None, PROXY]
    original, direct = calls[:2]
    assert original[0].url == direct[0].url and "private-token" in direct[0].url
    assert not direct[1]["proxies"] and not direct[1]["allow_redirects"]
    assert direct[1]["verify"] and direct[1]["timeout"] == original[1]["timeout"]
    assert "private-token" not in caplog.text and "sensitive" not in caplog.text


def test_disabled_by_default(transport, monkeypatch):
    monkeypatch.delenv("PROXY_DIRECT_FALLBACK")
    calls, outcomes = transport
    outcomes.append(requests.exceptions.ProxyError("unavailable"))
    with pytest.raises(requests.exceptions.ProxyError):
        get_with_retry(IPINFO, proxies=PROXIES, service_lookup=True)
    assert len(calls) == 1


def test_real_connect_errors_distinguish_https_port_and_proxy_status(monkeypatch):
    """Run Requests and urllib3 through CONNECT with an in-memory socket."""
    monkeypatch.setenv("PROXY_DIRECT_FALLBACK", "true")
    statuses = iter([503, 407])
    routes = []
    send = requests.Session.send

    def fake_connection(*args, **kwargs):
        sock = MagicMock()
        status = next(statuses)
        sock.makefile.return_value = BytesIO(f"HTTP/1.1 {status} Proxy response\r\n\r\n".encode())
        return sock

    def dispatch(session, request, **options):
        routes.append(options["proxies"].get("https"))
        if routes[-1]:
            return send(session, request, **options)
        response = requests.Response()
        response.status_code = 200
        return response

    monkeypatch.setattr("urllib3.util.connection.create_connection", fake_connection)
    monkeypatch.setattr(requests.Session, "send", dispatch)
    monkeypatch.setattr("requests.sessions.get_netrc_auth", lambda *args: None)
    assert get_with_retry(IPINFO, proxies=PROXIES, service_lookup=True).status_code == 200
    with pytest.raises(requests.exceptions.ProxyError, match="407"):
        get_with_retry(IPINFO, proxies=PROXIES, service_lookup=True)
    assert routes == [PROXY, None, PROXY]


def test_wrapped_proxy_errors_exclude_url_and_reject_tls(transport):
    calls, outcomes = transport

    def wrapped(cause):
        proxy_error = PoolProxyError("Unable to connect to proxy", cause)
        return requests.exceptions.ProxyError(MaxRetryError(None, "/429/json?token=403", proxy_error))

    outcomes.extend([
        wrapped(ConnectionRefusedError("proxy.test:443 refused")),
        (200, {"ok": True}),
        wrapped(PoolSSLError("wrong version number")),
    ])
    assert get_with_retry(IPINFO, proxies=PROXIES, service_lookup=True).status_code == 200
    with pytest.raises(requests.exceptions.ProxyError):
        get_with_retry(IPINFO, proxies=PROXIES, service_lookup=True)
    assert [opts["proxies"].get("https") for _, opts in calls] == [PROXY, None, PROXY]


def test_terminal_direct_failure_does_not_restart_the_loop(transport):
    calls, outcomes = transport
    outcomes.extend([requests.ConnectTimeout(), requests.ReadTimeout()])
    with pytest.raises(requests.ReadTimeout):
        get_with_retry(IPINFO, proxies=PROXIES, service_lookup=True)
    assert len(calls) == 2 and not calls[-1][1]["proxies"]


def test_direct_http_error_is_terminal_and_proxy_auth_stays_private(transport):
    calls, outcomes = transport
    outcomes.extend([requests.exceptions.ProxyError("unavailable"), (503, {})])
    result = get_with_retry(
        IPINFO, proxies=PROXIES, service_lookup=True,
        headers={"Proxy-Authorization": "Basic proxy-secret"},
    )
    assert result.status_code == 503 and len(calls) == 2
    assert "Proxy-Authorization" not in calls[-1][0].headers


def test_no_direct_retry_for_denials_tls_or_unrelated_urls(transport):
    calls, outcomes = transport
    for url, proxies, error in (
        (IPINFO, PROXIES, requests.exceptions.ProxyError("Tunnel connection failed: 407 Proxy Authentication Required")),
        (IPINFO, PROXIES, requests.exceptions.ProxyError("Tunnel connection failed: 403 Forbidden")),
        (IPINFO, PROXIES, requests.exceptions.ProxyError("HTTP/1.1 429 Too Many Requests")),
        (IPINFO, PROXIES, requests.exceptions.ProxyError("status=407")),
        (IPINFO, PROXIES, requests.exceptions.SSLError("certificate failure")),
        (IPINFO, None, requests.exceptions.ProxyError("environment proxy")),
        ("https://ipinfo.io.example.test/", PROXIES, requests.exceptions.ProxyError("no tunnel")),
    ):
        outcomes.append(error)
        with pytest.raises(type(error)):
            get_with_retry(url, proxies=proxies, service_lookup=True)
    outcomes.append(requests.exceptions.ProxyError("not a service call"))
    with pytest.raises(requests.exceptions.ProxyError):
        get_with_retry(IPINFO, proxies=PROXIES)
    outcomes.extend([(429, {}), (503, {}), (200, {})])
    assert get_with_retry(IPINFO, proxies=PROXIES, service_lookup=True).status_code == 429
    assert get_with_retry(IPINFO, proxies=PROXIES, service_lookup=True).status_code == 200
    assert all(opts["proxies"] for _, opts in calls)


def test_llm_tunnel_failure_retries_same_provider_without_proxy(transport):
    calls, outcomes = transport
    outcomes.extend([
        requests.exceptions.ProxyError("Tunnel connection failed: 503 Service Unavailable"),
        (200, {"choices": [{"message": {"content": "OK"}}]}),
    ])
    result = app._call_llm(PROVIDER, {"messages": []})
    assert result["choices"][0]["message"]["content"] == "OK"
    assert len(calls) == 2 and calls[0][1]["proxies"]["https"] == PROXY
    assert not calls[1][1]["proxies"] and not calls[1][1]["allow_redirects"]
    assert calls[0][0].body == calls[1][0].body
    assert calls[1][0].headers["Authorization"] == "Bearer secret"


def test_llm_read_timeout_is_not_replayed(transport):
    calls, outcomes = transport
    outcomes.append(requests.ReadTimeout("may already have been delivered"))
    assert "timed out" in app._call_llm(PROVIDER, {"messages": []})["error"]
    assert len(calls) == 1
