import ipaddress
import os
import sys
from typing import Any, Dict, List, Optional, Tuple
from modules import get_proxies

import requests

sys.path.append("..")

from config import Colors, USER_AGENT, NETAPI_API_KEY
from modules.module_status import (
    annotate,
    print_status_notice,
    OK,
    SKIPPED,
    RATE_LIMITED,
    ERROR,
)


def is_enabled() -> bool:
    flag = os.getenv("NETAPI_ENABLED", "").strip().lower() in ("1", "true", "yes", "on")
    return flag or bool(NETAPI_API_KEY)


class NetAPILookup:
    """Compromised-feed check and popularity rank from NetAPI's JSON API.

    `compromised-check` tells whether a domain, hostname or IP is in NetAPI's
    compromised feeds right now or was before: phishing and malware domains, and
    IP addresses seen attacking its honeypot sensors in the last 48 hours.
    `domain-rank` gives the domain's place in the NetAPI Top 1M. Both need no key.

    With NETAPI_API_KEY set (a free account allows 50 lookups a day) one extra
    call per scan adds `lookup-domain` (registrar, dates, IP, network, DNS
    provider) or `lookup-ip` (domains hosted on the address).

    NetAPI is a third-party service, so the module is opt-in via NETAPI_ENABLED
    (or a configured NETAPI_API_KEY) and returns `skipped` otherwise.
    """

    BASE_URL = "https://netapi.com/api-json/"
    FREE_METHODS = ("compromised-check", "domain-rank")
    TIMEOUT = 20
    MAX_IP_DOMAINS = 50

    def __init__(self):
        self.api_key = NETAPI_API_KEY

    def _headers(self, use_key: bool = True) -> Dict[str, str]:
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
        if use_key and self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _get(self, method: str, params: Dict[str, str],
             use_key: bool = True) -> Tuple[Optional[Dict[str, Any]], Optional[str], Optional[str]]:
        """Return (data, status, reason). `data` is None when the call failed.

        A rejected key makes NetAPI refuse the free methods too, so those are
        asked once more without it.
        """
        try:
            r = requests.get(
                self.BASE_URL,
                params={"method": method, **params},
                headers=self._headers(use_key),
                timeout=self.TIMEOUT,
                proxies=get_proxies(),
            )
        except requests.Timeout:
            return None, ERROR, f"NetAPI did not respond within {self.TIMEOUT}s"
        except Exception as e:
            return None, ERROR, str(e)[:200]

        try:
            data = r.json()
        except ValueError:
            data = None

        if r.status_code == 200 and isinstance(data, dict):
            return data, OK, None

        err = data.get("error") if isinstance(data, dict) else None
        code = err.get("code") if isinstance(err, dict) else None
        message = err.get("message") if isinstance(err, dict) else None

        if code == "invalid_token" and use_key and self.api_key and method in self.FREE_METHODS:
            return self._get(method, params, use_key=False)
        if r.status_code == 429:
            retry = err.get("retry_after") if isinstance(err, dict) else None
            suffix = f", retry in {retry}s" if retry else ""
            return None, RATE_LIMITED, f"NetAPI rate limit reached ({method}{suffix})"
        if r.status_code == 200:
            return None, ERROR, "NetAPI returned a non-JSON response"
        if code:
            return None, ERROR, f"NetAPI {method} returned {r.status_code} {code}: {message or ''}".strip()
        return None, ERROR, f"NetAPI {method} returned {r.status_code}"

    def _empty(self, target: str, target_type: str) -> Dict[str, Any]:
        return {
            "target": target,
            "target_type": target_type,
            "listed_now": None,
            "listed_ever": None,
            "matched_value": None,
            "first_seen": None,
            "last_seen": None,
            "block_reason": None,
            "threat_type": None,
            "registrar": None,
            "in_top_1m": None,
            "rank": None,
            "rank_in_tld": None,
            "rank_snapshot": None,
            "rank_error": None,
            "lookup": None,
            "lookup_error": None,
            "error": None,
        }

    # Every value below is shown in the card, which cannot render a nested
    # object. A field of the wrong type is dropped, the others stay.
    @staticmethod
    def _text(value: Any) -> Optional[str]:
        return value if isinstance(value, str) and value.strip() else None

    @staticmethod
    def _number(value: Any) -> Optional[int]:
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    def _compromised(self, value: str, result: Dict[str, Any]) -> bool:
        data, status, reason = self._get("compromised-check", {"value": value})
        if data is None:
            annotate(result, status, reason)
            return False
        # Only two real booleans that agree are a verdict. A missing, null or
        # string flag must read neither as clean nor as listed.
        listed_now, listed_ever = data.get("listed_now"), data.get("listed_ever")
        if (not isinstance(listed_now, bool) or not isinstance(listed_ever, bool)
                or (listed_now and not listed_ever)):
            annotate(result, ERROR, "NetAPI compromised-check returned no valid listing flags")
            return False
        registrar = data.get("registrar")
        result.update({
            "listed_now": listed_now,
            "listed_ever": listed_ever,
            "matched_value": self._text(data.get("matched_value")),
            "first_seen": self._text(data.get("first_seen")),
            "last_seen": self._text(data.get("last_seen")),
            "block_reason": self._text(data.get("block_reason")),
            "threat_type": self._text(data.get("threat_type")),
            "registrar": self._text(registrar.get("name")) if isinstance(registrar, dict) else None,
        })
        return True

    def _rank(self, domain: str, result: Dict[str, Any]) -> None:
        data, _, reason = self._get("domain-rank", {"domain": domain})
        if data is None:
            result["rank_error"] = reason
            return
        in_top_1m, rank = data.get("in_top_1m"), data.get("rank")
        ranked = isinstance(rank, int) and not isinstance(rank, bool) and rank > 0
        if not isinstance(in_top_1m, bool) or in_top_1m != ranked:
            result["rank_error"] = "NetAPI domain-rank returned no valid rank"
            return
        result["in_top_1m"] = in_top_1m
        result["rank"] = rank if ranked else None
        result["rank_in_tld"] = self._number(data.get("rank_in_tld"))
        result["rank_snapshot"] = self._text(data.get("snapshot_date"))

    def _domain_lookup(self, data: Dict[str, Any]) -> Dict[str, Any]:
        network = data.get("network") if isinstance(data.get("network"), dict) else {}
        provider = data.get("dns_provider") if isinstance(data.get("dns_provider"), dict) else {}
        registrar = data.get("registrar") if isinstance(data.get("registrar"), dict) else {}
        dns = data.get("dns") if isinstance(data.get("dns"), list) else []
        return {
            "found": data.get("found") is True,
            "registrar": self._text(registrar.get("name")),
            "registered_on": self._text(data.get("registered_on")),
            "expires_on": self._text(data.get("expires_on")),
            "ip": self._text(data.get("ip")),
            "ip_country": self._text(data.get("ip_country")),
            "asn": self._number(network.get("asn")),
            "network": self._text(network.get("name")),
            "dns": [name for name in dns if self._text(name)],
            "dns_provider": self._text(provider.get("name")),
            "ip_domains": self._number(data.get("ip_domains")),
        }

    def _ip_lookup(self, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """The lookup of an IP address, or None when its domain list is malformed."""
        rows = data.get("domains")
        if not isinstance(rows, list):
            return None
        network = data.get("network") if isinstance(data.get("network"), dict) else {}
        domains: List[Dict[str, Any]] = []
        for entry in rows:
            if not isinstance(entry, dict) or not self._text(entry.get("domain")):
                continue
            flag = entry.get("in_compromised_feed")
            domains.append({
                "domain": entry["domain"],
                "registrar": self._text(entry.get("registrar")),
                "top1m_rank": self._number(entry.get("top1m_rank")),
                "in_compromised_feed": flag if isinstance(flag, bool) else None,
            })
        if rows and not domains:
            return None
        return {
            "found": data.get("found") is True,
            "total": self._number(data.get("total")),
            "asn": self._number(network.get("asn")),
            "network": self._text(network.get("name")),
            "country": self._text(data.get("country")),
            "domains": domains[: self.MAX_IP_DOMAINS],
        }

    def search_domain(self, domain: str) -> Dict[str, Any]:
        result = self._empty(domain, "domain")
        if not is_enabled():
            return annotate(result, SKIPPED, "NETAPI_ENABLED is not set and no NETAPI_API_KEY is configured")
        if not domain:
            return annotate(result, ERROR, "No domain provided")

        if not self._compromised(domain, result):
            return result
        self._rank(domain, result)

        if self.api_key:
            data, _, reason = self._get("lookup-domain", {"domain": domain})
            if data is None:
                result["lookup_error"] = reason
            else:
                result["lookup"] = self._domain_lookup(data)

        result["status"] = OK
        return result

    def search_ip(self, ip: str) -> Dict[str, Any]:
        result = self._empty(ip, "ip")
        if not is_enabled():
            return annotate(result, SKIPPED, "NETAPI_ENABLED is not set and no NETAPI_API_KEY is configured")
        try:
            version = ipaddress.ip_address((ip or "").strip()).version
        except ValueError:
            return annotate(result, ERROR, "IP lookup needs an IP address")

        if not self._compromised(ip, result):
            return result

        if self.api_key and version == 4:
            data, _, reason = self._get("lookup-ip", {"ip": ip})
            if data is None:
                result["lookup_error"] = reason
            else:
                result["lookup"] = self._ip_lookup(data)
                if result["lookup"] is None:
                    result["lookup_error"] = "NetAPI lookup-ip returned no valid domain list"

        result["status"] = OK
        return result

    def print_result(self, result: Dict[str, Any]) -> None:
        print(f"\n{Colors.CYAN}{'=' * 60}{Colors.RESET}")
        print(f"{Colors.BOLD}NetAPI: {result.get('target')}{Colors.RESET}")
        print(f"{Colors.CYAN}{'=' * 60}{Colors.RESET}")

        if print_status_notice(result):
            return
        if result.get("error"):
            print(f"{Colors.RED}Error: {result['error']}{Colors.RESET}")
            return

        if result.get("listed_now") is True:
            print(f"{Colors.RED}Listed in the compromised feed now{Colors.RESET}")
        elif result.get("listed_ever") is True:
            print(f"{Colors.YELLOW}Listed in the compromised feed before{Colors.RESET}")
        elif result.get("listed_ever") is False:
            print(f"{Colors.GREEN}Not in the compromised feed{Colors.RESET}")
        else:
            print(f"{Colors.YELLOW}Compromised feed: unknown{Colors.RESET}")
        if result.get("block_reason"):
            print(f"  Reason     : {result['block_reason']}")
        if result.get("first_seen"):
            print(f"  First seen : {result['first_seen']}")
            print(f"  Last seen  : {result.get('last_seen')}")

        if result.get("target_type") == "domain":
            rank = result.get("rank")
            if not rank:
                rank = "not in the Top 1M" if result.get("in_top_1m") is False else "unknown"
            print(f"  Top 1M rank: {rank}")

        lookup = result.get("lookup") or {}
        if lookup.get("registrar"):
            print(f"  Registrar  : {lookup['registrar']}")
        if lookup.get("registered_on"):
            print(f"  Registered : {lookup['registered_on']} (expires {lookup.get('expires_on')})")
        if lookup.get("network"):
            print(f"  Network    : AS{lookup.get('asn')} {lookup['network']}")
        if lookup.get("ip_domains") is not None:
            print(f"  Domains on its IP: {lookup['ip_domains']}")
        if lookup.get("total") is not None:
            print(f"  Domains on this IP: {lookup['total']}")
            for entry in lookup.get("domains", [])[:20]:
                print(f"    {entry['domain']}")
        if result.get("lookup_error"):
            print(f"{Colors.YELLOW}Lookup: {result['lookup_error']}{Colors.RESET}")
