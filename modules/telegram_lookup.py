import re
import requests
from typing import Dict, Any, Optional
import sys
sys.path.append('..')
from config import Colors
from modules.module_status import annotate, print_status_notice, OK, SKIPPED, ERROR, RATE_LIMITED
from modules import get_proxies, get_with_retry


class TelegramLookup:

    HEADERS = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept-Language": "en-US,en;q=0.9",
    }

    def lookup_username(self, username: str) -> Dict[str, Any]:
        username = username.lstrip("@").strip()
        result = {
            "username": username,
            "url": f"https://t.me/{username}",
            "name": None,
            "bio": None,
            "subscribers": None,
            "entity_type": None,
            "verified": False,
            "photo_url": None,
            "is_private": False,
            "found": False,
            "fragment_url": f"https://fragment.com/username/{username}",
            "error": None,
        }

        try:
            proxies = get_proxies()
            r = get_with_retry(
                f"https://t.me/{username}",
                headers=self.HEADERS,
                timeout=12,
                allow_redirects=True,
                proxies=proxies,  
            )

            if r.status_code == 404:
                result["found"] = False
                result["status"] = OK
                return result

            html = r.text

            og_title = re.search(r'<meta property="og:title" content="([^"]+)"', html)
            og_desc  = re.search(r'<meta property="og:description" content="([^"]+)"', html)
            og_image = re.search(r'<meta property="og:image" content="([^"]+)"', html)

            title = og_title.group(1).strip() if og_title else ""
            has_profile = '"tgme_page_title"' in html or 'tgme_page_extra' in html or 'tgme_page_photo' in html

            if title and title.lower() != "telegram" and has_profile:
                result["found"] = True
                result["name"] = title

                if og_desc:
                    desc = og_desc.group(1).strip()
                    sub_match = re.search(r'([\d\s,]+)\s+(?:subscribers|members|followers)', desc, re.IGNORECASE)
                    if sub_match:
                        result["subscribers"] = sub_match.group(0).strip()
                    result["bio"] = desc

                if og_image:
                    result["photo_url"] = og_image.group(1)

                if 'tgme_page_extra' in html or 'subscribers' in html.lower():
                    result["entity_type"] = "channel" if "subscribers" in html.lower() else "group"
                elif 'tgme_page_context_link' in html:
                    result["entity_type"] = "user"
                else:
                    result["entity_type"] = "user"

                if "tgme_page_verified" in html:
                    result["verified"] = True

                subs_match = re.search(r'<div class="tgme_page_extra">([^<]+)</div>', html)
                if subs_match:
                    result["subscribers"] = subs_match.group(1).strip()

            result["status"] = OK

        except requests.exceptions.ConnectionError:
            return annotate(result, ERROR, "Connection error - Telegram may be blocked. Try with VPN.")
        except Exception as e:
            return annotate(result, ERROR, str(e))

        return result

    def lookup_id(self, tg_id: str, bot_token: Optional[str] = None) -> Dict[str, Any]:
        result = {
            "id": tg_id,
            "name": None,
            "username": None,
            "entity_type": None,
            "found": False,
            "error": None,
        }

        if bot_token:
            try:
                proxies = get_proxies()
                r = get_with_retry(
                    f"https://api.telegram.org/bot{bot_token}/getChat",
                    params={"chat_id": tg_id},
                    timeout=10,
                    proxies=proxies,  
                )
                if r.status_code == 429:
                    return annotate(result, RATE_LIMITED, "Telegram rate limit reached")
                data = r.json()
                if not isinstance(data, dict):
                    return annotate(result, ERROR, "Unexpected Telegram response")
                if r.status_code == 200 and data.get("ok") and isinstance(data.get("result"), dict) and data["result"]:
                    chat = data["result"]
                    result["name"] = (chat.get("first_name", "") + " " + chat.get("last_name", "")).strip() or chat.get("title")
                    result["username"] = chat.get("username")
                    result["entity_type"] = chat.get("type", "unknown")
                    result["bio"] = chat.get("bio") or chat.get("description")
                    result["url"] = f"https://t.me/{chat['username']}" if chat.get("username") else None
                    result["subscribers"] = chat.get("member_count")
                    result["found"] = True
                    return annotate(result, OK)
                if r.status_code in (200, 400) and "chat not found" in str(data.get("description")).lower():
                    return annotate(result, OK, "Telegram chat not found")
                return annotate(result, ERROR, f"Telegram lookup failed (HTTP {r.status_code})")
            except Exception:
                return annotate(result, ERROR, "Telegram request failed or returned invalid data")
        else:
            annotate(result, SKIPPED, "ID lookup requires TELEGRAM_BOT_TOKEN - add to .env")
            result["hint"] = "Create a bot via @BotFather (free) and add the token to .env"

        return result

    def run_lookup(self, target: str, bot_token: Optional[str] = None) -> Dict[str, Any]:
        target = target.strip()
        if target.lstrip("-").isdigit():
            return self.lookup_id(target, bot_token)
        return self.lookup_username(target.lstrip("@"))

    def print_result(self, result: Dict[str, Any]) -> None:
        print(f"\n{Colors.BOLD}Telegram Lookup{Colors.RESET}")
        if print_status_notice(result):
            if result.get("hint"):
                print(f"{Colors.YELLOW}Hint:{Colors.RESET} {result['hint']}")
            return
        if result.get("error"):
            print(f"{Colors.RED}Error:{Colors.RESET} {result['error']}")
            if result.get("hint"):
                print(f"{Colors.YELLOW}Hint:{Colors.RESET} {result['hint']}")
            return
        if not result.get("found"):
            print(f"{Colors.RED}Not found{Colors.RESET}")
            return
        print(f"{Colors.GREEN}Found{Colors.RESET}")
        for key in ("name", "username", "entity_type", "subscribers", "verified", "bio", "url"):
            if result.get(key) not in (None, False, ""):
                print(f"{Colors.YELLOW}{key.title()}:{Colors.RESET} {result[key]}")
