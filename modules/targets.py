"""Canonical inputs shared by scan and watchlist entry points."""

import ipaddress
import re
from urllib.parse import urlsplit


def normalize_target(target: str) -> str:
    value = target.strip()
    if value.lower().startswith("mailto:"):
        value = value[7:].partition("?")[0].strip()
    if value.startswith("@"):
        return value

    is_url = value.lower().startswith(("http://", "https://"))
    host_part, separator, port_part = value.partition(":")
    has_port = bool(separator and "." in host_part and port_part[:1].isdigit())
    if is_url or value.startswith("[") or has_port:
        try:
            parsed = urlsplit(value if is_url else "//" + value)
            host = parsed.hostname
            if (not host or parsed.username is not None or "\\" in parsed.netloc
                    or any(c.isspace() for c in host) or parsed.port == 0):
                raise ValueError
        except ValueError:
            raise ValueError("Enter a valid host or HTTP(S) URL without credentials.") from None
        if host in ("t.me", "telegram.me") and parsed.path.strip("/"):
            return host + "/" + parsed.path.strip("/")
        return host.rstrip(".")
    if "://" in value:
        raise ValueError("Only HTTP and HTTPS URLs are supported.")
    value = value.rstrip("/")
    if "@" in value:
        return value.lower()
    if "." in value and not any(c.isspace() for c in value):
        return value.rstrip(".").lower()
    return value


def detect_type(target: str) -> str:
    if target.startswith("@"):
        return "username"
    if "@" in target:
        return "email"
    try:
        ipaddress.ip_address(target)
        return "ip"
    except ValueError:
        pass
    if re.fullmatch(r"\+?\d[\d ().-]*", target) and target.count(".") != 3:
        return "phone"
    if target.startswith(("t.me/", "telegram.me/")):
        return "telegram"
    return "domain" if "." in target else "username"


def prepare_target(raw: str, scan_type: str) -> tuple[str, str]:
    if scan_type == "username":
        target = raw.strip()
    else:
        target = normalize_target(raw)
    if scan_type == "auto":
        scan_type = detect_type(target)
    if scan_type not in ("domain", "ip", "email", "phone", "username", "telegram"):
        raise ValueError("Unsupported scan type.")
    if scan_type == "username":
        target = target.removeprefix("@")
        if any(c in target for c in "/?#@"):
            raise ValueError("Enter a username without a profile URL.")
    if scan_type in ("domain", "ip"):
        if any(c in target for c in "/\\?#@") or any(c.isspace() for c in target):
            raise ValueError("Enter a hostname or IP address.")
        if ":" in target or scan_type == "ip":
            try:
                ipaddress.ip_address(target)
            except ValueError:
                raise ValueError("Enter a valid IP address.") from None
    if not target:
        raise ValueError("Target is empty.")
    return target, scan_type
