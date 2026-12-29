"""Opt-in direct retry for HTTPS service calls after a proxy outage."""

import logging
import os
import re
import ssl
from typing import Optional

import requests
from urllib3.exceptions import MaxRetryError, ProxyError as PoolProxyError, SSLError as PoolSSLError

logger = logging.getLogger("prism")

# A shared HTTP helper also handles user-provided URLs. Never extend the
# direct route to those URLs, redirects, file uploads or session traffic.
_SERVICE_GETS = (
    "https://ipinfo.io/",
    "https://api.macvendors.com/",
    "https://api.coingecko.com/api/v3/simple/price?",
)


def _enabled() -> bool:
    return os.getenv("PROXY_DIRECT_FALLBACK", "").strip().lower() in ("1", "true", "yes", "on")


def _transport_failure(error: requests.RequestException, *, read_only: bool) -> bool:
    if error.response is not None:
        return False
    if isinstance(error, requests.exceptions.ProxyError):
        # Inspect the proxy cause. The outer MaxRetryError also contains the
        # destination port (usually 443), URL, and possibly a private token.
        cause = error.args[0] if error.args else error
        if isinstance(cause, MaxRetryError):
            cause = cause.reason
        if isinstance(cause, PoolProxyError):
            cause = cause.original_error
        if cause is None or isinstance(cause, (ssl.SSLError, PoolSSLError, requests.exceptions.SSLError)):
            return False
        reason = str(cause).lower()
        refusals = (
            "authenticat", "denied", "forbidden", "certificate", "blocked",
            "sslerror", "tls", "handshake", "rate limit",
        )
        if any(word in reason for word in refusals):
            return False
        if "tunnel connection failed" in reason:
            return bool(re.search(r"tunnel connection failed:\s*(502|503|504)\b", reason))
        # Plain ProxyError messages can also carry a refusal. A port in a
        # connection error (port=443 or host:443) is not an HTTP status.
        reason = re.sub(r"\bport\s*=\s*\d+\b|(?<=[\w\]]):443\b", "", reason)
        return not re.search(r"\b4\d\d\b", reason)
    # A completion may already have reached the provider on a read timeout.
    return isinstance(error, requests.ConnectTimeout) or (read_only and isinstance(error, requests.Timeout))


def direct_retry(method: str, url: str, error: requests.RequestException, **kwargs) -> Optional[requests.Response]:
    """Return None to keep the caller's original error handling and retry policy."""
    if not _enabled():
        return None
    proxies = kwargs.pop("proxies", None)
    if not proxies or not proxies.get("https") or not url.startswith("https://"):
        return None
    if method not in ("GET", "POST") or (method == "GET" and not url.startswith(_SERVICE_GETS)):
        return None
    if not _transport_failure(error, read_only=method == "GET"):
        return None

    # No URLs, proxy credentials, request data or exception strings in logs.
    logger.warning("Proxy unavailable. Retrying one HTTPS %s directly from the host.", method)
    with requests.Session() as direct:
        # An empty proxies dict alone still inherits HTTPS_PROXY and ALL_PROXY.
        direct.trust_env = False
        kwargs["allow_redirects"] = False
        if kwargs.get("headers"):
            kwargs["headers"] = {
                name: value for name, value in kwargs["headers"].items() if name.lower() != "proxy-authorization"
            }
        if kwargs.get("verify") in (None, True):
            kwargs["verify"] = os.getenv("REQUESTS_CA_BUNDLE") or os.getenv("CURL_CA_BUNDLE") or True
        return direct.request(method, url, **kwargs)


def post_completion(url: str, **kwargs) -> requests.Response:
    """Only for the operator-configured LLM endpoint and a replayable JSON body."""
    if kwargs.get("proxies") and url.startswith("https://") and _enabled():
        # A redirect failure would be ambiguous: the original POST was already sent.
        kwargs["allow_redirects"] = False
    try:
        return requests.post(url, **kwargs)
    except requests.RequestException as error:
        response = direct_retry("POST", url, error, **kwargs)
        if response is None:
            raise
        return response
