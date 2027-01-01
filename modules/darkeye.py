import os
import sys
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import requests

sys.path.append("..")

from config import Colors, USER_AGENT
from modules import get_proxies, get_with_retry
from modules.module_status import (
    annotate,
    print_status_notice,
    OK,
    SKIPPED,
    RATE_LIMITED,
    ERROR,
)

HIBR_PRODUCT = "HaveIBeenRansom"
BREACH_HOUSE_PRODUCT = "Breach House"


class DarkEyeError(Exception):

    def __init__(self, status: str, message: str):
        super().__init__(message)
        self.status = status


class DarkEyeLookup:
    """Ransomware, breach, lead-list and stealer exposure from DarkEye.

    Covers the two DarkEye products with a public API, HaveIBeenRansom and
    Breach House, each with its own optional key. A product without a key is
    skipped. Every record carries the product it came from and its category.
    """

    HIBR_URL = "https://haveibeenransom.com/api/metadata"
    BREACH_HOUSE_URL = "https://breach.house/api/v1/search"
    HIBR_DATASETS = ("ransomware", "breach")
    BREACH_HOUSE_SECTIONS = {
        "ransomware": "ransomware",
        "breaches": "breach",
        "leads": "leads",
        "stealers": "stealer",
    }
    TIMEOUT = 20

    def __init__(self, max_pages: int = 3, limit: int = 25):
        self.max_pages = max_pages
        self.limit = limit
        self.hibr_key = os.getenv("DARKEYE_HIBR_API_KEY", "").strip()
        self.breach_house_key = os.getenv("DARKEYE_BREACHHOUSE_API_KEY", "").strip()

    def _get(self, product: str, url: str, key: str, params: Dict[str, Any]) -> Any:
        try:
            r = get_with_retry(
                url,
                params=params,
                headers={
                    "Accept": "application/json",
                    "Authorization": f"Bearer {key}",
                    "User-Agent": USER_AGENT,
                },
                timeout=self.TIMEOUT,
                proxies=get_proxies(),
            )
        except requests.Timeout:
            raise DarkEyeError(ERROR, f"{product} did not respond within {self.TIMEOUT}s")
        except requests.RequestException:
            raise DarkEyeError(ERROR, f"{product} could not be reached")

        if r.status_code in (401, 403):
            raise DarkEyeError(ERROR, f"Invalid {product} API key")
        if r.status_code == 429:
            raise DarkEyeError(RATE_LIMITED, f"{product} rate limit reached")
        if r.status_code != 200:
            raise DarkEyeError(ERROR, f"{product} returned {r.status_code}")
        try:
            return r.json()
        except ValueError:
            raise DarkEyeError(ERROR, f"{product} returned a non-JSON response")

    @staticmethod
    def _text(value: Any) -> Optional[str]:
        return value if isinstance(value, str) else None

    @staticmethod
    def _int(value: Any) -> Optional[int]:
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    @classmethod
    def _record(cls, product: str, category: str, item: Dict[str, Any]) -> Dict[str, Any]:
        item_id = item.get("id", item.get("victim_id"))
        if cls._int(item_id) is not None:
            item_id = str(item_id)
        return {
            "product": product,
            "category": category,
            "id": cls._text(item_id),
            "title": cls._text(item.get("post_title")),
            "website": cls._text(item.get("website")),
            "group": cls._text(item.get("group_name")),
            "country": cls._text(item.get("country")),
            "discovered": cls._text(item.get("discovered")),
            "post_url": cls._text(item.get("post_url")),
            "identities_found": cls._int(item.get("Identities Found")),
        }

    def _search_hibr(self, kind: str, term: str) -> Dict[str, Any]:
        records: List[Dict[str, Any]] = []
        truncated = False
        for dataset in self.HIBR_DATASETS:
            seen = set()
            for page in range(1, self.max_pages + 1):
                url = f"{self.HIBR_URL}/{kind}/{quote(term, safe='')}/{page}"
                data = self._get(HIBR_PRODUCT, url, self.hibr_key, {"dataset": dataset})
                if isinstance(data, dict) and data.get("success") is False:
                    raise DarkEyeError(ERROR, self._text(data.get("message")) or f"{HIBR_PRODUCT} reported an error")
                if not isinstance(data, dict) or not isinstance(data.get("results"), list):
                    raise DarkEyeError(ERROR, f"{HIBR_PRODUCT} returned an unexpected response")
                results = data["results"]
                for item in results:
                    if not isinstance(item, dict):
                        continue
                    record = self._record(HIBR_PRODUCT, dataset, item)
                    if record["id"] in seen:
                        continue
                    if record["id"] is not None:
                        seen.add(record["id"])
                    records.append(record)
                pagination = data.get("pagination")
                if pagination is None:
                    break
                if not isinstance(pagination, dict):
                    raise DarkEyeError(ERROR, f"{HIBR_PRODUCT} returned an unexpected pagination value")
                if not pagination.get("has_next"):
                    break
            else:
                truncated = True
        return {"records": records, "truncated": truncated}

    def _search_breach_house(self, term: str) -> Dict[str, Any]:
        data = self._get(BREACH_HOUSE_PRODUCT, self.BREACH_HOUSE_URL, self.breach_house_key, {"q": term, "limit": self.limit})
        if not isinstance(data, dict):
            raise DarkEyeError(ERROR, f"{BREACH_HOUSE_PRODUCT} returned an unexpected response")
        records: List[Dict[str, Any]] = []
        truncated = False
        for section, category in self.BREACH_HOUSE_SECTIONS.items():
            block = data.get(section)
            if not isinstance(block, dict) or not isinstance(block.get("results"), list) or not isinstance(block.get("total"), int):
                raise DarkEyeError(ERROR, f"{BREACH_HOUSE_PRODUCT} returned an unexpected {section} section")
            truncated = truncated or block["total"] > len(block["results"])
            records.extend(self._record(BREACH_HOUSE_PRODUCT, category, item) for item in block["results"] if isinstance(item, dict))
        return {"records": records, "truncated": truncated}

    def _search(self, kind: str, term: str) -> Dict[str, Any]:
        result: Dict[str, Any] = {
            "target": term,
            "target_type": kind,
            "total": 0,
            "records": [],
            "products": [],
            "error": None,
        }

        if not term:
            return annotate(result, ERROR, f"No {kind} provided")
        if not self.hibr_key and not self.breach_house_key:
            return annotate(result, SKIPPED, "No API key configured (DARKEYE_HIBR_API_KEY or DARKEYE_BREACHHOUSE_API_KEY)")

        products = [
            (HIBR_PRODUCT, self.hibr_key, lambda: self._search_hibr(kind, term)),
            (BREACH_HOUSE_PRODUCT, self.breach_house_key, lambda: self._search_breach_house(term)),
        ]
        failures: List[DarkEyeError] = []
        for product, key, search in products:
            if not key:
                result["products"].append({"product": product, "status": SKIPPED, "truncated": False, "error": None})
                continue
            try:
                found = search()
            except DarkEyeError as e:
                failures.append(e)
                result["products"].append({"product": product, "status": e.status, "truncated": False, "error": str(e)})
                continue
            result["records"].extend(found["records"])
            result["products"].append({"product": product, "status": OK, "truncated": found["truncated"], "error": None})

        result["total"] = len(result["records"])
        if failures and not any(p["status"] == OK for p in result["products"]):
            return annotate(result, failures[0].status, str(failures[0]))
        result["status"] = OK
        return result

    def search_domain(self, domain: str) -> Dict[str, Any]:
        return self._search("domain", (domain or "").strip().lower().rstrip("."))

    def search_email(self, email: str) -> Dict[str, Any]:
        return self._search("email", (email or "").strip().lower())

    def print_result(self, result: Dict[str, Any]) -> None:
        print(f"\n{Colors.CYAN}{'=' * 60}{Colors.RESET}")
        print(f"{Colors.BOLD}DarkEye exposure: {result.get('target')}{Colors.RESET}")
        print(f"{Colors.CYAN}{'=' * 60}{Colors.RESET}")

        if print_status_notice(result):
            return

        if result.get("error"):
            print(f"{Colors.RED}Error: {result['error']}{Colors.RESET}")
            return

        for product in result.get("products") or []:
            print(f"  {product['product']:<16}: {product['status']}")
        colour = Colors.RED if result.get("total") else Colors.GREEN
        print(f"  Records found     : {colour}{result.get('total')}{Colors.RESET}")
        for record in result.get("records") or []:
            print(f"    [{record['product']} / {record['category']}] {record.get('title') or record.get('website')}")


def run_darkeye_domain(domain: str) -> Dict[str, Any]:
    lookup = DarkEyeLookup()
    result = lookup.search_domain(domain)
    lookup.print_result(result)
    return result


def run_darkeye_email(email: str) -> Dict[str, Any]:
    lookup = DarkEyeLookup()
    result = lookup.search_email(email)
    lookup.print_result(result)
    return result
