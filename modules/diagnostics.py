"""Keep transport details out of user-visible errors and saved scan progress."""

import re
from typing import Any

import requests


_PRIVATE_DETAIL = re.compile(
    r"connectionpool\(|max retries exceeded|(?:https?|socks5h?)://|"
    r"\b(?:token|access_token|access_key|api[_-]?key|key|password|secret|authorization)\s*[:=]|"
    r"/bot\d+:|\bbearer\s+",
    re.IGNORECASE,
)


def safe_reason(value: Any) -> str:
    text = str(value)
    if isinstance(value, requests.exceptions.ProxyError) or re.search(
        r"proxyerror|tunnel connection failed|unable to connect to proxy", text, re.IGNORECASE
    ):
        return "The configured proxy is unavailable. Try again later or contact the server operator."
    if isinstance(value, requests.Timeout):
        return "The provider timed out. Try again later."
    if _PRIVATE_DETAIL.search(text):
        return "The provider request failed. Try again later."
    return text


def clean_diagnostics(value: Any) -> Any:
    """Also cover legacy on-disk results and nested provider failures."""
    if isinstance(value, list):
        return [clean_diagnostics(item) for item in value]
    if isinstance(value, dict):
        return {
            key: safe_reason(item)
            if isinstance(item, str) and (
                key in ("error", "reason", "status_reason", "price_unavailable") or key.endswith("_error")
            )
            else clean_diagnostics(item)
            for key, item in value.items()
        }
    return value
