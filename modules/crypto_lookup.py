import hashlib
import os
import re
import requests
import time
import threading
from decimal import Decimal, localcontext
from typing import Any, Dict, Optional
from modules import get_proxies, get_with_retry
from modules.module_status import annotate, OK, RATE_LIMITED, ERROR

NANO_RPC_URL = os.environ.get("NANO_RPC_URL", "").strip() or "https://node.somenano.com/proxy"
_NANO_ALPHABET = "13456789abcdefghijkmnopqrstuwxyz"
_NANO_INDEX = {c: i for i, c in enumerate(_NANO_ALPHABET)}
_NANO_RAW = Decimal(10) ** 30
_NANO_MAX_RAW = 2 ** 128 - 1
_NANO_RAW_RE = re.compile(r"[0-9]{1,39}")


def _parse_nano_raw(value: Any) -> Optional[int]:
    """Return a raw Nano amount as an int, or None if it is not a valid amount.

    The node RPC encodes amounts as decimal strings of raw (10^30 raw = 1 XNO),
    bounded by the 128-bit supply. Anything else (missing, non-string, signed,
    fractional, non-finite, out of range) is rejected rather than read as zero.
    """
    if not isinstance(value, str) or not _NANO_RAW_RE.fullmatch(value):
        return None
    amount = int(value)
    if amount > _NANO_MAX_RAW:
        return None
    return amount


class CryptoLookup:

    @staticmethod
    def _nano_checksum_ok(address: str) -> bool:
        body = address.split("_", 1)[1]
        if len(body) != 60 or body[0] not in "13":
            return False
        bits = "".join(format(_NANO_INDEX[c], "05b") for c in body)
        public_key = int(bits[4:260], 2).to_bytes(32, "big")
        checksum = int(bits[260:300], 2).to_bytes(5, "big")
        digest = hashlib.blake2b(public_key, digest_size=5).digest()[::-1]
        return digest == checksum

    def detect_type(self, address: str) -> str:
        address = address.strip()
        if re.match(r'^(1|3)[a-zA-Z0-9]{25,34}$', address):
            return "bitcoin"
        if re.match(r'^bc1[a-zA-Z0-9]{6,87}$', address):
            return "bitcoin"
        if re.match(r'^0x[a-fA-F0-9]{40}$', address):
            return "ethereum"
        if re.match(r'^[LM][a-zA-Z0-9]{26,33}$', address):
            return "litecoin"
        if re.match(r'^(nano|xrb)_[13][13456789abcdefghijkmnopqrstuwxyz]{59}$', address):
            if self._nano_checksum_ok(address):
                return "nano"
        return "unknown"

    _prices_cache = None
    _prices_error = None
    _prices_status = None
    _prices_timestamp = 0.0
    _prices_lock = threading.Lock()

    def _fetch_prices(self) -> None:
        now = time.time()
        if CryptoLookup._prices_cache is not None and (now - CryptoLookup._prices_timestamp < 3600):
            return
        if CryptoLookup._prices_error is not None and (now - CryptoLookup._prices_timestamp < 60):
            return

        with CryptoLookup._prices_lock:
            now = time.time()
            if CryptoLookup._prices_cache is not None and (now - CryptoLookup._prices_timestamp < 3600):
                return
            if CryptoLookup._prices_error is not None and (now - CryptoLookup._prices_timestamp < 60):
                return

            try:
                proxies = get_proxies()
                r = get_with_retry(
                    "https://api.coingecko.com/api/v3/simple/price?ids=bitcoin,ethereum,litecoin,nano&vs_currencies=usd",
                    service_lookup=True,
                    timeout=6,
                    proxies=proxies,
                )
                if r.status_code == 200:
                    data = r.json()
                    CryptoLookup._prices_cache = {
                        "bitcoin": data.get("bitcoin", {}).get("usd", 0.0),
                        "ethereum": data.get("ethereum", {}).get("usd", 0.0),
                        "litecoin": data.get("litecoin", {}).get("usd", 0.0),
                        "nano": data.get("nano", {}).get("usd", 0.0),
                    }
                    CryptoLookup._prices_error = None
                    CryptoLookup._prices_status = OK
                elif r.status_code == 429:
                    CryptoLookup._prices_error = "CoinGecko returned 429"
                    CryptoLookup._prices_status = RATE_LIMITED
                    CryptoLookup._prices_cache = None
                else:
                    CryptoLookup._prices_error = f"CoinGecko returned {r.status_code}"
                    CryptoLookup._prices_status = ERROR
                    CryptoLookup._prices_cache = None
            except Exception as e:
                CryptoLookup._prices_error = str(e)
                CryptoLookup._prices_status = ERROR
                CryptoLookup._prices_cache = None
            finally:
                CryptoLookup._prices_timestamp = time.time()

    def _get_price(self, coin_id: str) -> float:
        self._fetch_prices()
        if CryptoLookup._prices_cache:
            return CryptoLookup._prices_cache.get(coin_id, 0.0)
        return 0.0

    def _annotate_price_status(self, result: Dict[str, Any]) -> Dict[str, Any]:
        if CryptoLookup._prices_error:
            result["price_unavailable"] = CryptoLookup._prices_error
            status = CryptoLookup._prices_status or ERROR
            return annotate(result, status, CryptoLookup._prices_error)
        return annotate(result, OK)

    def lookup_bitcoin(self, address: str) -> Dict[str, Any]:
        result = {
            "address": address,
            "type": "Bitcoin (BTC)",
            "balance": None,
            "balance_usd": None,
            "total_received": None,
            "total_sent": None,
            "tx_count": None,
            "explorer_url": f"https://www.blockchain.com/explorer/addresses/btc/{address}",
            "error": None,
        }
        try:
            proxies = get_proxies()
            r = get_with_retry(
                f"https://blockchain.info/rawaddr/{address}?limit=0",
                timeout=12,
                proxies=proxies,
            )
            if r.status_code == 200:
                data = r.json()
                sat = 1e8
                balance_btc = data.get("final_balance", 0) / sat
                result["balance"] = f"{balance_btc:.8f} BTC"
                result["total_received"] = f"{data.get('total_received', 0) / sat:.8f} BTC"
                result["total_sent"] = f"{data.get('total_sent', 0) / sat:.8f} BTC"
                result["tx_count"] = data.get("n_tx", 0)
                price = self._get_price("bitcoin")
                if price:
                    result["balance_usd"] = f"${balance_btc * price:,.2f}"
                return self._annotate_price_status(result)
            if r.status_code == 429:
                return annotate(result, RATE_LIMITED, "Blockchain API rate limit reached")
            else:
                return annotate(result, ERROR, f"API returned HTTP {r.status_code}")
        except Exception as e:
            return annotate(result, ERROR, str(e))

    def lookup_ethereum(self, address: str) -> Dict[str, Any]:
        result = {
            "address": address,
            "type": "Ethereum (ETH)",
            "balance": None,
            "balance_usd": None,
            "total_received": None,
            "total_sent": None,
            "tx_count": None,
            "explorer_url": f"https://etherscan.io/address/{address}",
            "error": None,
        }
        try:
            proxies = get_proxies()
            r = get_with_retry(
                f"https://api.ethplorer.io/getAddressInfo/{address}?apiKey=freekey",
                timeout=12,
                proxies=proxies,
            )
            if r.status_code == 200:
                data = r.json()
                eth = data.get("ETH", {})
                balance_eth = float(eth.get("balance", 0))
                result["balance"] = f"{balance_eth:.6f} ETH"
                result["tx_count"] = eth.get("txCount", None)
                price = self._get_price("ethereum")
                if price:
                    result["balance_usd"] = f"${balance_eth * price:,.2f}"
                return self._annotate_price_status(result)
            if r.status_code == 429:
                return annotate(result, RATE_LIMITED, "Ethplorer API rate limit reached")
            else:
                return annotate(result, ERROR, f"API returned HTTP {r.status_code}")
        except Exception as e:
            return annotate(result, ERROR, str(e))

    def lookup_litecoin(self, address: str) -> Dict[str, Any]:
        result = {
            "address": address,
            "type": "Litecoin (LTC)",
            "balance": None,
            "balance_usd": None,
            "total_received": None,
            "total_sent": None,
            "tx_count": None,
            "explorer_url": f"https://blockchair.com/litecoin/address/{address}",
            "error": None,
        }
        try:
            proxies = get_proxies()
            r = get_with_retry(
                f"https://api.blockcypher.com/v1/ltc/main/addrs/{address}/balance",
                timeout=12,
                proxies=proxies,
            )
            if r.status_code == 200:
                data = r.json()
                sat = 1e8
                balance_ltc = data.get("final_balance", 0) / sat
                result["balance"] = f"{balance_ltc:.8f} LTC"
                result["total_received"] = f"{data.get('total_received', 0) / sat:.8f} LTC"
                result["total_sent"] = f"{data.get('total_sent', 0) / sat:.8f} LTC"
                result["tx_count"] = data.get("n_tx", 0)
                price = self._get_price("litecoin")
                if price:
                    result["balance_usd"] = f"${balance_ltc * price:,.2f}"
                return self._annotate_price_status(result)
            if r.status_code == 429:
                return annotate(result, RATE_LIMITED, "BlockCypher API rate limit reached")
            else:
                return annotate(result, ERROR, f"API returned HTTP {r.status_code}")
        except Exception as e:
            return annotate(result, ERROR, str(e))

    def lookup_nano(self, address: str) -> Dict[str, Any]:
        result = {
            "address": address,
            "type": "Nano (XNO)",
            "balance": None,
            "balance_usd": None,
            "receivable": None,
            "total_received": None,
            "total_sent": None,
            "tx_count": None,
            "explorer_url": f"https://nanexplorer.com/nano/accounts/{address}",
            "error": None,
        }
        try:
            proxies = get_proxies()
            r = requests.post(
                NANO_RPC_URL,
                json={"action": "account_balance", "account": address},
                timeout=12,
                proxies=proxies,
            )
            if r.status_code == 200:
                data = r.json()
                if not isinstance(data, dict):
                    return annotate(result, ERROR, "Nano RPC returned an unexpected response")
                if data.get("error"):
                    return annotate(result, ERROR, str(data["error"]))
                balance_raw = _parse_nano_raw(data.get("balance"))
                if balance_raw is None:
                    return annotate(result, ERROR, "Nano RPC response has no valid balance")
                receivable_raw = _parse_nano_raw(data.get("receivable", data.get("pending")))
                with localcontext() as ctx:
                    ctx.prec = 80
                    balance_xno = Decimal(balance_raw) / _NANO_RAW
                    result["balance"] = f"{balance_xno:.30f} XNO"
                    if receivable_raw is None:
                        result["receivable_unavailable"] = "Nano RPC response has no valid receivable amount"
                    else:
                        receivable_xno = Decimal(receivable_raw) / _NANO_RAW
                        result["receivable"] = f"{receivable_xno:.30f} XNO"
                    price = self._get_price("nano")
                    if price:
                        balance_usd = balance_xno * Decimal(str(price))
                        result["balance_usd"] = f"${balance_usd:,.2f}"
                return self._annotate_price_status(result)
            if r.status_code == 429:
                return annotate(result, RATE_LIMITED, "Nano RPC rate limit reached")
            else:
                return annotate(result, ERROR, f"API returned HTTP {r.status_code}")
        except Exception as e:
            return annotate(result, ERROR, str(e))

    def lookup(self, address: str) -> Dict[str, Any]:
        address = address.strip()
        crypto_type = self.detect_type(address)
        if crypto_type == "bitcoin":
            return self.lookup_bitcoin(address)
        elif crypto_type == "ethereum":
            return self.lookup_ethereum(address)
        elif crypto_type == "litecoin":
            return self.lookup_litecoin(address)
        elif crypto_type == "nano":
            return self.lookup_nano(address)
        else:
            return annotate(
                {"address": address, "type": "unknown"},
                ERROR,
                "Unrecognised address format. Supported: Bitcoin (1.../3.../bc1...), Ethereum (0x...), Litecoin (L.../M...), Nano (nano_.../xrb_...)",
            )
