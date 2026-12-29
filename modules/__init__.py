import os
import time
from typing import Dict, Optional

import requests

from modules.proxy_fallback import direct_retry

RETRY_STATUS_CODES = (502, 503, 504)
RETRY_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = 0.5


def get_proxies() -> Optional[Dict[str, str]]:
    proxy = os.getenv("MODULE_PROXY", "").strip()
    if proxy:
        return {"http": proxy, "https": proxy}
    return None


def get_with_retry(
    url: str,
    *,
    session: Optional[requests.Session] = None,
    retry_rate_limited: bool = False,
    attempts: int = RETRY_ATTEMPTS,
    service_lookup: bool = False,
    **kwargs,
) -> requests.Response:
    """GET `url`, retrying transient failures up to `attempts` times.

    An opt-in direct retry for an eligible proxied service ends the retry loop.
    `502`, `503`, `504` and timeouts are retried with exponential backoff. Any
    other status is returned immediately: a `200` and a `404` are answers, not
    failures. A `429` is the source asking for fewer requests, so it is retried
    only when the caller passes `retry_rate_limited=True`. When the retries are
    used up, the last response is returned as-is so the caller still reports the
    failure, and a timeout that outlives them is raised so the caller keeps its
    own timeout handling.

    `timeout` in `kwargs` stays the per-attempt timeout, so a call that retries
    never waits longer for a single attempt than it did before. Pass `session`
    when the request depends on cookies from an earlier one.
    """
    if attempts < 1:
        raise ValueError("attempts must be positive")
    get = (session or requests).get
    retry_codes = RETRY_STATUS_CODES + ((429,) if retry_rate_limited else ())
    last_response = None
    last_error = None

    for attempt in range(1, attempts + 1):
        try:
            response = get(url, **kwargs)
        except (requests.Timeout, requests.exceptions.ProxyError) as error:
            if service_lookup and session is None:
                # The direct attempt is terminal, even for HTTP 5xx or another timeout.
                direct = direct_retry("GET", url, error, **kwargs)
                if direct is not None:
                    return direct
            if not isinstance(error, requests.Timeout):
                raise
            last_response, last_error = None, error
        else:
            if response.status_code not in retry_codes:
                return response
            last_response, last_error = response, None

        if attempt < attempts:
            time.sleep(RETRY_BACKOFF_SECONDS * (2 ** (attempt - 1)))

    if last_response is not None:
        return last_response

    raise last_error
