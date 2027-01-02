import asyncio
import json
from contextlib import asynccontextmanager
import os
import sys
import time
import uuid
import threading
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
import re
import requests as _requests
import httpx
import logging

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, UploadFile, File, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import config
from config import PRISM_VERSION, USER_AGENT

from modules.graph_builder import build_graph
from modules.diagnostics import clean_diagnostics, safe_reason
from modules.maigret_wrapper import has_maigret_binary
from modules import get_proxies, get_with_retry
from modules.proxy_fallback import post_completion
from modules.targets import detect_type as _detect_type, prepare_target
from modules.module_status import classify, reason_for, annotate, OK, ERROR, RATE_LIMITED
from modules.opsec_score import score_from_results
from modules.report_generator import generate_html_report, generate_pdf_report
from modules.webhook_formatters import format_slack, format_discord

logger = logging.getLogger("prism")

def _server_error(e: Exception, context: str, status_code: int = 500) -> JSONResponse:
    logger.exception("%s failed", context)
    return JSONResponse({"error": "Internal server error"}, status_code=status_code)


def llm_providers() -> List[Dict[str, str]]:
    providers = []
    custom_key = os.getenv("LLM_API_KEY", "").strip()
    custom_url = os.getenv("LLM_BASE_URL", "").strip()
    if custom_key or custom_url:
        providers.append({
            "name": "custom",
            "url": custom_url or config.OPENROUTER_URL,
            "key": custom_key or "local",
            "model": os.getenv("LLM_MODEL", "").strip() or config.DEFAULT_OPENROUTER_MODEL,
        })
    if config.OPENROUTER_API_KEY and not any(p["key"] == config.OPENROUTER_API_KEY for p in providers):
        providers.append({
            "name": "openrouter",
            "url": config.OPENROUTER_URL,
            "key": config.OPENROUTER_API_KEY,
            "model": os.getenv("LLM_MODEL", "").strip() or config.DEFAULT_OPENROUTER_MODEL,
        })
    if config.GROQ_API_KEY and not any(p["key"] == config.GROQ_API_KEY for p in providers):
        providers.append({
            "name": "groq",
            "url": config.GROQ_URL,
            "key": config.GROQ_API_KEY,
            "model": os.getenv("GROQ_MODEL", "").strip() or config.DEFAULT_GROQ_MODEL,
        })
    return providers

from web.security import (
    require_api_key, validate_target, check_upload_size, get_allowed_origins,
    limiter, validate_scan_id, validate_url_not_private, validate_public_target,
    get_principal, principal_for_key, ANONYMOUS_PRINCIPAL,
    env_flag, normalize_base_path, parse_csv_env,
    check_scan_quota, record_scan, get_usage,
)

_disable_docs = os.getenv("DISABLE_DOCS", "").lower() in ("1", "true", "yes")
_BASE_PATH = normalize_base_path(os.getenv("PRISM_BASE_PATH", ""))
_TRUST_PROXY_HEADERS = env_flag("TRUST_PROXY_HEADERS")
_FORWARDED_ALLOW_IPS = os.getenv("FORWARDED_ALLOW_IPS", "127.0.0.1,::1").strip() or "127.0.0.1,::1"
_TRUSTED_HOSTS = parse_csv_env("TRUSTED_HOSTS")
_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_FRONTEND_DIR = Path(os.getenv("PRISM_FRONTEND_DIR") or (_PROJECT_ROOT / "frontend" / "out")).resolve()
_RESERVED_FRONTEND_PATHS = {"api", "ws", "healthz", "docs", "redoc", "openapi.json"}

@asynccontextmanager
async def _lifespan(_app: FastAPI):
    base_note = f" (public base path: {_BASE_PATH})" if _BASE_PATH else ""
    print(
        f"\n  PRISM is running on http://localhost:8080{base_note}\n"
        "  ⭐ If you find it useful, star the repo: "
        "https://github.com/NovaCode37/Prism-platform\n",
        flush=True,
    )
    _start_watchlist_scheduler()
    purge_task = asyncio.create_task(_cache_purge_loop())
    try:
        yield
    finally:
        purge_task.cancel()
        await asyncio.gather(purge_task, return_exceptions=True)

app = FastAPI(
    title="PRISM",
    description="PRISM, an open source intelligence platform",
    lifespan=_lifespan,
    version=PRISM_VERSION,
    root_path=_BASE_PATH,
    docs_url=None if _disable_docs else "/docs",
    redoc_url=None if _disable_docs else "/redoc",
    openapi_url=None if _disable_docs else "/openapi.json",
)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(SlowAPIMiddleware)

@app.middleware("http")
async def add_security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=()"
    return response

if _TRUSTED_HOSTS and _TRUSTED_HOSTS != ["*"]:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=_TRUSTED_HOSTS)

if _TRUST_PROXY_HEADERS:
    app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=_FORWARDED_ALLOW_IPS)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_allowed_origins(),
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-API-Key", "Authorization"],
    allow_credentials=False,
)

_scans: Dict[str, Dict] = {}
_scan_lock = threading.Lock()
MAX_STORED_SCANS = int(os.getenv("MAX_STORED_SCANS") or "200")

_SCANS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scan_data")
os.makedirs(_SCANS_DIR, exist_ok=True)

_CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "module_cache")
os.makedirs(_CACHE_DIR, exist_ok=True)
_CACHE_TTL = int(os.getenv("CACHE_TTL_HOURS") or "24") * 3600
_GEOCODE_TTL = 30 * 86400
_CACHE_PURGE_INTERVAL = 3600
_CACHE_FILE_RE = re.compile(r"([a-z]+)_[0-9a-f]{32}\.json")

def _cache_key(module: str, target: str) -> str:
    import hashlib
    h = hashlib.sha256(f"{module}:{target.lower().strip()}".encode()).hexdigest()[:32]
    return os.path.join(_CACHE_DIR, f"{module}_{h}.json")

def _get_cached(module: str, target: str) -> Optional[Dict]:
    path = _cache_key(module, target)
    if not os.path.exists(path):
        return None
    try:
        age = time.time() - os.path.getmtime(path)
        if age > _CACHE_TTL:
            os.remove(path)
            return None
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None

def _set_cache(module: str, target: str, data: Any) -> None:
    try:
        with open(_cache_key(module, target), "w", encoding="utf-8") as f:
            json.dump(data, f, default=str)
    except Exception:
        pass

def _geocode_place(query: str) -> Optional[Dict]:
    import hashlib
    cache_path = os.path.join(_CACHE_DIR, "geocode_" + hashlib.sha256(query.lower().encode()).hexdigest()[:32] + ".json")
    try:
        if os.path.exists(cache_path) and time.time() - os.path.getmtime(cache_path) < _GEOCODE_TTL:
            with open(cache_path, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    place = None
    try:
        r = _requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": query, "format": "json", "limit": 1},
            headers={"User-Agent": USER_AGENT},
            timeout=8,
        )
        arr = r.json()
        if arr:
            bb = arr[0].get("boundingbox")
            bbox = [float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3])] if bb and len(bb) == 4 else None
            place = {"lat": float(arr[0]["lat"]), "lng": float(arr[0]["lon"]), "bbox": bbox}
    except Exception:
        return None
    try:
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(place, f)
    except Exception:
        pass
    return place

def _purge_expired_cache() -> None:
    ttls = {name: _CACHE_TTL for name in _CACHED_MODULES | {"mac"}}
    ttls["geocode"] = _GEOCODE_TTL
    try:
        names = os.listdir(_CACHE_DIR)
    except OSError:
        return
    removed = freed = 0
    for name in names:
        match = _CACHE_FILE_RE.fullmatch(name)
        ttl = ttls.get(match.group(1)) if match else None
        if ttl is None:
            continue
        path = os.path.join(_CACHE_DIR, name)
        try:
            info = os.stat(path)
            if time.time() - info.st_mtime <= ttl:
                continue
            os.remove(path)
        except OSError:
            continue
        removed += 1
        freed += info.st_size
    if removed:
        logger.info("Module cache: removed %d expired files (%d bytes)", removed, freed)

async def _cache_purge_loop() -> None:
    loop = asyncio.get_running_loop()
    while True:
        try:
            await loop.run_in_executor(None, _purge_expired_cache)
        except Exception:
            logger.exception("Module cache cleanup failed")
        await asyncio.sleep(_CACHE_PURGE_INTERVAL)

def _scan_path(scan_id: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", scan_id):
        raise ValueError("Invalid scan ID")
    return os.path.join(_SCANS_DIR, os.path.basename(f"{scan_id}.json"))

def _save_scan(scan_id: str, data: Dict) -> bool:
    safe = {k: v for k, v in data.items() if k != "results" or v is not None}
    pending = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=_SCANS_DIR, delete=False, encoding="utf-8") as f:
            pending = f.name
            json.dump(safe, f, default=str)
        os.replace(pending, _scan_path(scan_id))
        return True
    except (OSError, ValueError, TypeError):
        logger.warning("Could not save scan progress")
        if pending:
            try:
                os.remove(pending)
            except OSError:
                pass
        return False

def _read_stored_scan(scan_id: str, *, reconcile: bool = True) -> Optional[Dict]:
    try:
        with open(_scan_path(scan_id), encoding="utf-8") as f:
            stored = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(stored, dict) or stored.get("scan_id", scan_id) != scan_id:
        return None
    if reconcile and stored.get("status") == "running":
        stored.update(status="error", error="Scan interrupted before completion")
    if stored.get("results") is not None and not isinstance(stored["results"], dict):
        stored.pop("results")
        stored.update(status="error", error="Stored scan results are invalid")
    if not isinstance(stored.get("progress", []), list):
        stored["progress"] = []
    return stored


def _load_scan(scan_id: str) -> Optional[Dict]:
    if not isinstance(scan_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", scan_id):
        return None
    resident = _scans.get(scan_id)
    if resident is not None:
        return resident
    stored = _read_stored_scan(scan_id)
    return clean_diagnostics(stored) if stored is not None else None

def _list_scans_from_disk(principal: Optional[str] = None) -> List[Dict]:
    # The CLI sees files only. The API can also reconcile them with live jobs.
    live = _scans.copy() if principal is not None else {}
    try:
        names = {name[:-5] for name in os.listdir(_SCANS_DIR) if name.endswith(".json")}
    except FileNotFoundError:
        names = set()
    if not env_flag("PRISM_DEMO_MODE"):
        names.update(live)
    rows = []
    for scan_id in names:
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", scan_id):
            continue
        scan = live.get(scan_id)
        if scan is None:
            scan = _read_stored_scan(scan_id, reconcile=principal is not None)
        if not isinstance(scan, dict) or scan.get("scan_id") != scan_id:
            continue
        if principal is not None and not _scan_visible_to(scan, principal):
            continue
        if not all(isinstance(scan.get(field), str) for field in ("target", "scan_type")):
            continue
        if scan.get("started_at") is not None and not isinstance(scan["started_at"], str):
            continue
        row = {field: scan.get(field, "") for field in ("scan_id", "target", "scan_type", "status", "started_at")}
        rows.append(row)
    rows.sort(key=lambda row: (row["started_at"] or "", row["scan_id"]), reverse=True)
    return rows[:50]

def _scan_visible_to(scan: Dict, principal: str) -> bool:
    return (scan.get("owner") or ANONYMOUS_PRINCIPAL) == principal

def _evict_old_scans() -> None:
    if len(_scans) <= MAX_STORED_SCANS:
        return
    completed = sorted(
        ((k, v) for k, v in _scans.items() if v.get("status") in ("completed", "error")),
        key=lambda x: x[1].get("started_at") or "",
    )
    to_remove = len(_scans) - MAX_STORED_SCANS
    for k, _ in completed[:to_remove]:
        _scans.pop(k, None)

class ScanRequest(BaseModel):
    target: str
    scan_type: str = "auto"
    modules: List[str] = []
    webhook_url: Optional[str] = None
    force_refresh: bool = False

class WatchlistRequest(BaseModel):
    target: str
    scan_type: str = "auto"
    modules: List[str] = []
    interval_hours: float = 24.0
    webhook_url: Optional[str] = None

class WatchlistPatchRequest(BaseModel):
    paused: bool

WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "").strip()

def _is_public_ip(addr) -> bool:
    return not (
        addr.is_private or addr.is_loopback or addr.is_reserved
        or addr.is_link_local or addr.is_multicast or addr.is_unspecified
    )

def _resolve_all_public(hostname: str) -> str:
    import ipaddress
    import socket
    try:
        infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror:
        try:
            fallback_ip = socket.gethostbyname(hostname)
        except socket.gaierror:
            raise ValueError("webhook_url hostname cannot be resolved")
        try:
            addr = ipaddress.ip_address(fallback_ip)
        except ValueError:
            raise ValueError("webhook_url resolved to an invalid address")
        if not _is_public_ip(addr):
            raise ValueError("webhook_url resolves to a private/internal address")
        return str(addr)
    seen = set()
    first_public = None
    for fam, _t, _p, _c, sa in infos:
        ip_str = sa[0]
        if ip_str in seen:
            continue
        seen.add(ip_str)
        try:
            addr = ipaddress.ip_address(ip_str)
        except ValueError:
            raise ValueError("webhook_url resolved to an invalid address")
        if not _is_public_ip(addr):
            raise ValueError("webhook_url resolves to a private/internal address")
        if first_public is None:
            first_public = str(addr)
    if not seen:
        raise ValueError("webhook_url hostname did not resolve")
    return first_public


def _validate_webhook_url(url: str) -> str:
    from urllib.parse import urlparse
    if not url or len(url) > 2048:
        raise ValueError("webhook_url is empty or too long")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("webhook_url must be http(s) with a hostname")
    _resolve_all_public(parsed.hostname)
    return url

def _run_watchlist_once(entry: Dict[str, Any]) -> None:
    from web import watchlist
    import cli
    wid = entry["id"]
    entry = watchlist.get_watchlist(wid)
    if not entry or entry["paused"] or entry["next_run"] > time.time():
        return
    modules = entry.get("modules") or None
    try:
        results = asyncio.run(cli.run_scan(entry["target"], entry["scan_type"], modules))
    except Exception:
        watchlist.mark_error(wid)
        return
    if not results or (results.get("opsec_score") or {}).get("risk_level") == "NOT_ASSESSED":
        watchlist.mark_error(wid)
        return
    alert = watchlist.record_run(wid, results)
    if alert and entry.get("webhook_url"):
        payload = {
            "event": "watchlist_alert",
            "watchlist_id": wid,
            "target": entry["target"],
            "scan_type": entry["scan_type"],
            "added": alert["added_count"],
            "removed": alert["removed_count"],
            "changes": (alert["added"][:10] + [f"-{c}" for c in alert["removed"][:10]]),
        }
        _send_webhook(entry["webhook_url"], payload)

def _watchlist_scheduler_loop() -> None:
    try:
        poll = max(1, int(os.getenv("WATCHLIST_POLL_SECONDS") or "60"))
    except ValueError:
        poll = 60
    while True:
        try:
            if env_flag("WATCHLIST_SCHEDULER", True):
                from web import watchlist
                for entry in watchlist.due_watchlists():
                    try:
                        _run_watchlist_once(entry)
                    except Exception:
                        logger.warning("Could not process a scheduled watchlist entry")
        except Exception:
            logger.warning("Could not read the watchlist schedule")
        time.sleep(poll)

_WATCHLIST_THREAD_NAME = "prism-watchlist-scheduler"

def _start_watchlist_scheduler() -> None:
    if not env_flag("WATCHLIST_SCHEDULER", True):
        return
    # Look for the running thread rather than a module-level flag. Re-importing
    # this module (the test suite does it on every _load_app) re-runs every
    # top-level assignment, so a flag came back False and the next startup
    # launched another scheduler thread alongside the one still looping.
    if any(t.name == _WATCHLIST_THREAD_NAME and t.is_alive() for t in threading.enumerate()):
        return
    threading.Thread(
        target=_watchlist_scheduler_loop, name=_WATCHLIST_THREAD_NAME, daemon=True
    ).start()

def _send_webhook(url: str, payload: Dict[str, Any]) -> Optional[int]:
    from urllib.parse import urlparse
    try:
        parsed = urlparse(url)
        original_url = httpx.URL(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return
        pinned_ip = _resolve_all_public(parsed.hostname)
    except Exception:
        return

    webhook_format = os.environ.get("WEBHOOK_FORMAT", "raw")
    if webhook_format == "slack":
        payload = format_slack(payload)
    elif webhook_format == "discord":
        payload = format_discord(payload)

    headers = {"Content-Type": "application/json", "User-Agent": USER_AGENT}
    if WEBHOOK_SECRET:
        headers["X-Prism-Secret"] = WEBHOOK_SECRET
    original_host = original_url.raw_host.decode("ascii")
    host_header = f"[{original_host}]" if ":" in original_host else original_host
    if original_url.port is not None:
        host_header = f"{host_header}:{original_url.port}"
    headers["Host"] = host_header
    try:
        with httpx.Client(
            timeout=10, follow_redirects=False, trust_env=False, verify=True,
        ) as client:
            request = client.build_request(
                "POST",
                original_url.copy_with(host=pinned_ip),
                json=payload,
                headers=headers,
                extensions={"sni_hostname": original_host},
            )
            return client.send(request, follow_redirects=False).status_code
    except Exception:
        return None

def _validated_target(target: str, scan_type: str) -> tuple[str, str]:
    raw = validate_target(target)
    try:
        normalized, kind = prepare_target(raw, scan_type)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    validate_target(normalized)
    validate_public_target(normalized, kind)
    return normalized, kind


async def _push(scan_id: str, msg: Dict) -> None:
    scan = _scans.get(scan_id)
    if scan is not None:
        if "progress" not in scan:
            scan["progress"] = []
        scan["progress"].append(msg)
        _save_scan(scan_id, scan)

_CACHED_MODULES = {"shodan", "hlr", "virustotal", "abuseipdb", "geoip"}

def _done_message(name: str, result: Any, cached: bool = False) -> Dict[str, Any]:
    status = classify(result)
    msg: Dict[str, Any] = {"type": "module_done", "module": name, "status": status}
    if cached:
        msg["cached"] = True
    reason = reason_for(result)
    if reason and status != OK:
        msg["reason"] = reason
        if status == ERROR:
            msg["error"] = reason
    return msg


async def _run_module(scan_id: str, name: str, coro_or_func, *args, **kwargs) -> Any:
    await _push(scan_id, {"type": "module_start", "module": name})
    cache_target = args[0] if args else None
    force_refresh = bool(_scans.get(scan_id, {}).get("force_refresh"))
    if not force_refresh and name in _CACHED_MODULES and cache_target:
        cached = _get_cached(name, str(cache_target))
        # Ignore legacy non-OK cache entries so the module can re-run.
        if cached is not None and classify(cached) == OK:
            await _push(scan_id, _done_message(name, cached, cached=True))
            return clean_diagnostics(cached)
    try:
        if asyncio.iscoroutinefunction(coro_or_func):
            result = await coro_or_func(*args, **kwargs)
        else:
            loop = asyncio.get_running_loop()
            result = await loop.run_in_executor(None, lambda: coro_or_func(*args, **kwargs))
        result = clean_diagnostics(result)
        status = classify(result)
        if isinstance(result, dict) and "status" not in result:
            result["status"] = status
        # Cache only successful results so a missing key is not frozen in cache.
        if name in _CACHED_MODULES and cache_target and status == OK:
            _set_cache(name, str(cache_target), result)
        await _push(scan_id, _done_message(name, result))
        return result
    except Exception as exc:
        failure = annotate({}, ERROR, safe_reason(exc))
        await _push(scan_id, _done_message(name, failure))
        return failure

async def _execute_scan(scan_id: str, target: str, scan_type: str, modules: list, webhook_url: Optional[str] = None) -> None:
    results: Dict[str, Any] = {}
    all_modules = not modules

    def want(name: str) -> bool:
        return all_modules or name in modules

    try:
        if scan_type in ("domain", "ip"):
            if want("whois") and scan_type == "domain":
                from modules.extra_tools import WhoisLookup
                results["whois"] = await _run_module(scan_id, "whois", WhoisLookup().lookup, target)

            if want("rdap") and scan_type == "domain":
                from modules.rdap import RDAPLookup
                results["rdap"] = await _run_module(scan_id, "rdap", RDAPLookup().lookup, target)

            if want("dns") and scan_type == "domain":
                from modules.extra_tools import DNSLookup
                results["dns"] = await _run_module(scan_id, "dns", DNSLookup().lookup, target)

            if want("geoip"):
                from modules.extra_tools import GeoIPLookup
                results["geoip"] = await _run_module(scan_id, "geoip", GeoIPLookup().lookup, target)

            if want("cert_transparency") and scan_type == "domain":
                from modules.cert_transparency import CertTransparency
                results["cert_transparency"] = await _run_module(
                    scan_id, "cert_transparency", CertTransparency().search, target
                )

            if want("website") and scan_type == "domain":
                from modules.extra_tools import WebsiteAnalyzer
                results["website"] = await _run_module(
                    scan_id, "website", WebsiteAnalyzer().analyze, target
                )

            if want("wayback") and scan_type == "domain":
                from modules.wayback import WaybackMachine
                wb = WaybackMachine()
                wayback_snap = await _run_module(
                    scan_id, "wayback", wb.get_snapshots, target, 15
                )
                wayback_urls = await _run_module(
                    scan_id, "wayback_urls", wb.get_all_urls, target, 200
                )
                merged = dict(wayback_snap) if isinstance(wayback_snap, dict) else {}
                if isinstance(wayback_urls, dict):
                    merged["urls"] = wayback_urls.get("urls", [])
                    merged["total_urls"] = wayback_urls.get("total", 0)
                    merged["interesting"] = wayback_urls.get("interesting", [])
                    if wayback_urls.get("error") and not merged.get("error"):
                        merged["urls_error"] = wayback_urls["error"]
                results["wayback"] = merged

            if want("shodan"):
                from modules.shodan_lookup import ShodanLookup
                ip = target
                if scan_type == "domain":
                    import socket
                    try:
                        ip = socket.gethostbyname(target)
                    except Exception:
                        ip = target
                results["shodan"] = await _run_module(scan_id, "shodan", ShodanLookup().host_info, ip)

            if want("virustotal"):
                from modules.threat_intel import VirusTotal
                vt = VirusTotal()
                if scan_type == "ip":
                    results["virustotal"] = await _run_module(scan_id, "virustotal", vt.check_ip, target)
                else:
                    results["virustotal"] = await _run_module(scan_id, "virustotal", vt.check_domain, target)

            if want("abuseipdb") and scan_type == "ip":
                from modules.threat_intel import AbuseIPDB
                results["abuseipdb"] = await _run_module(scan_id, "abuseipdb", AbuseIPDB().check_ip, target)

            if want("onion") and scan_type == "domain":
                from modules.onion_checker import OnionChecker
                results["onion"] = await _run_module(scan_id, "onion", OnionChecker().check, target)

            if want("censys") and (scan_type == "ip" or not all_modules):
                from modules.censys_lookup import CensysLookup
                cl = CensysLookup()
                if scan_type == "domain":
                    results["censys"] = await _run_module(scan_id, "censys", cl.search_domain, target)
                else:
                    results["censys"] = await _run_module(scan_id, "censys", cl.search_ip, target)

            if want("hudsonrock") and scan_type == "domain":
                from modules.hudsonrock import HudsonRockLookup
                results["hudsonrock"] = await _run_module(
                    scan_id, "hudsonrock", HudsonRockLookup().search_domain, target
                )

            if want("lunar") and scan_type == "domain":
                from modules.lunar import LunarLookup
                results["lunar"] = await _run_module(
                    scan_id, "lunar", LunarLookup().search_domain, target
                )

            if want("netapi"):
                from modules.netapi import NetAPILookup
                na = NetAPILookup()
                if scan_type == "ip":
                    results["netapi"] = await _run_module(scan_id, "netapi", na.search_ip, target)
                else:
                    results["netapi"] = await _run_module(scan_id, "netapi", na.search_domain, target)
            if want("darkeye") and scan_type == "domain":
                from modules.darkeye import DarkEyeLookup
                results["darkeye"] = await _run_module(
                    scan_id, "darkeye", DarkEyeLookup().search_domain, target
                )

        elif scan_type == "email":
            if want("smtp"):
                from modules.smtp_verify import SMTPVerifier
                results["smtp"] = await _run_module(scan_id, "smtp", SMTPVerifier().verify_email, target)

            if want("leaks"):
                from modules.leak_lookup import LeakLookup
                results["breaches"] = await _run_module(
                    scan_id, "leaks", LeakLookup().check_email_full, target
                )

            if want("emailrep"):
                from modules.hunter import EmailRepLookup
                results["emailrep"] = await _run_module(
                    scan_id, "emailrep", EmailRepLookup().lookup, target
                )
            
            if want("gravatar"):
                from modules.gravatar import GravatarRecon
                results["gravatar"] = await _run_module(
                    scan_id, "gravatar", GravatarRecon().lookup, target
                )

            if want("hudsonrock"):
                from modules.hudsonrock import HudsonRockLookup
                results["hudsonrock"] = await _run_module(
                    scan_id, "hudsonrock", HudsonRockLookup().search_email, target
                )

            if want("darkeye"):
                from modules.darkeye import DarkEyeLookup
                results["darkeye"] = await _run_module(
                    scan_id, "darkeye", DarkEyeLookup().search_email, target
                )

        elif scan_type == "phone":
            if want("hlr"):
                from modules.hlr_lookup import HLRLookup
                hlr_obj = HLRLookup()
                hlr = await _run_module(scan_id, "hlr", hlr_obj.validate_phone, target)
                results["hlr"] = hlr
                owner = await _run_module(
                    scan_id, "phone_owner", hlr_obj.reverse_lookup,
                    hlr.get("formatted") or target
                )
                results["phone_owner"] = owner
                results["phone"] = {
                    "valid": hlr.get("valid"),
                    "country_name": hlr.get("country_name") or hlr.get("country"),
                    "country_code": hlr.get("country_code"),
                    "carrier": hlr.get("carrier"),
                    "line_type": hlr.get("line_type"),
                    "region": hlr.get("region"),
                    "timezones": hlr.get("timezones"),
                    "reverse": {
                        "name": ", ".join(owner.get("names", [])) or None,
                        "address": owner.get("city"),
                        "source": ", ".join(owner.get("sources", [])) or None,
                    } if owner and classify(owner) == OK else None,
                }

        elif scan_type == "telegram":
            from modules.telegram_lookup import TelegramLookup
            from config import TELEGRAM_BOT_TOKEN
            tg = TelegramLookup()
            tg_target = target.lstrip("@").replace("t.me/", "").replace("telegram.me/", "").strip()
            results["telegram"] = await _run_module(
                scan_id, "telegram", tg.run_lookup, tg_target, TELEGRAM_BOT_TOKEN or None
            )

        elif scan_type == "username":
            if want("blackbird"):
                from modules.blackbird import Blackbird
                bb = Blackbird(timeout=10, max_concurrent=25)
                outcome = await _run_module(scan_id, "blackbird", bb.search, target)
                if isinstance(outcome, dict) and outcome.get("error"):
                    results["blackbird"] = outcome
                else:
                    results["blackbird"] = [
                        {"site": r.site, "url": r.url, "status": r.status, "response_time": r.response_time}
                        for r in bb.results
                    ]

            if want("maigret") and (not all_modules or has_maigret_binary()):
                from modules.maigret_wrapper import MaigretWrapper
                results["maigret"] = await _run_module(
                    scan_id, "maigret", MaigretWrapper().search, target
                )

            if want("github"):
                from modules.github_recon import GitHubRecon
                results["github"] = await _run_module(
                    scan_id, "github", GitHubRecon().lookup, target
                )

            if want("hudsonrock"):
                from modules.hudsonrock import HudsonRockLookup
                results["hudsonrock"] = await _run_module(
                    scan_id, "hudsonrock", HudsonRockLookup().search_username, target
                )

        await _push(scan_id, {"type": "module_start", "module": "opsec_score"})
        opsec = score_from_results(results)
        results["opsec_score"] = opsec
        await _push(scan_id, {"type": "module_done", "module": "opsec_score", "status": OK})

        graph = build_graph(target, scan_type, results)
        results["graph"] = graph

    except Exception as exc:
        error = safe_reason(exc).split("\n")[0][:200] or "Scan failed"
        final = {"status": "error", "error": error}
        event = {"type": "scan_error", "error": error}
    else:
        final = {"status": "completed", "results": results}
        event = {"type": "scan_complete", "scan_id": scan_id}

    # Keep the job running until its final write finishes. A concurrent clear
    # or eviction can then never remove a file that a later event recreates.
    scan = _scans[scan_id]
    snapshot = {
        **scan, **final, "completed_at": datetime.now().isoformat(),
        "progress": [*scan.get("progress", []), event, {"type": "_done"}],
    }
    if not _save_scan(scan_id, snapshot):
        snapshot["save_failed"] = True
    with _scan_lock:
        scan.update(snapshot)
        _evict_old_scans()
    if webhook_url:
        payload = {key: snapshot.get(key) for key in ("status", "started_at", "completed_at", "error")}
        payload.update(
            scan_id=scan_id, target=target, scan_type=scan_type,
            results={k: v for k, v in (snapshot.get("results") or {}).items() if k not in ("graph", "report_path")},
        )
        threading.Thread(target=_send_webhook, args=(webhook_url, payload), daemon=True).start()

@app.get("/healthz", include_in_schema=False)
async def healthz():
    return {"status": "ok"}

@app.get("/api/health")
async def health():
    return {"status": "ok", "version": app.version}

@app.get("/api/usage", dependencies=[Depends(require_api_key)])
@limiter.limit("60/minute")
async def usage(request: Request):
    return get_usage(get_principal(request))

async def _watchlist_io(operation, *args):
    try:
        return await asyncio.to_thread(operation, *args)
    except OSError as exc:
        raise HTTPException(status_code=503, detail="Watchlist storage is unavailable.") from exc


@app.post("/api/watchlist", dependencies=[Depends(require_api_key)])
@limiter.limit("20/minute")
async def create_watchlist_entry(request: Request, req: WatchlistRequest):
    from web import watchlist
    target, scan_type = await asyncio.to_thread(_validated_target, req.target, req.scan_type)
    webhook_url = None
    if req.webhook_url:
        try:
            webhook_url = await asyncio.to_thread(_validate_webhook_url, req.webhook_url.strip())
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
    interval = max(1.0, min(float(req.interval_hours or 24.0), 24 * 30))
    entry = await _watchlist_io(
        watchlist.create_watchlist,
        get_principal(request), target, scan_type, req.modules, interval, webhook_url,
    )
    return entry

@app.get("/api/watchlist", dependencies=[Depends(require_api_key)])
@limiter.limit("60/minute")
async def list_watchlist(request: Request):
    from web import watchlist
    return {"watchlists": await _watchlist_io(watchlist.list_watchlists, get_principal(request))}

@app.get("/api/watchlist/{watch_id}/alerts", dependencies=[Depends(require_api_key)])
@limiter.limit("60/minute")
async def watchlist_alerts(request: Request, watch_id: str):
    from web import watchlist
    validate_scan_id(watch_id, status_code=404)
    entry = await _watchlist_io(watchlist.get_watchlist, watch_id)
    if not entry or (entry.get("owner") or ANONYMOUS_PRINCIPAL) != get_principal(request):
        return JSONResponse({"error": "Watchlist not found"}, status_code=404)
    return {"id": watch_id, "alerts": entry.get("alerts", [])}

@app.delete("/api/watchlist/{watch_id}", dependencies=[Depends(require_api_key)])
@limiter.limit("30/minute")
async def delete_watchlist_entry(request: Request, watch_id: str):
    from web import watchlist
    validate_scan_id(watch_id, status_code=404)
    if not await _watchlist_io(watchlist.delete_watchlist, watch_id, get_principal(request)):
        return JSONResponse({"error": "Watchlist not found"}, status_code=404)
    return {"deleted": watch_id}

@app.patch("/api/watchlist/{watch_id}", dependencies=[Depends(require_api_key)])
@limiter.limit("30/minute")
async def patch_watchlist_entry(request: Request, watch_id: str, req: WatchlistPatchRequest):
    from web import watchlist
    validate_scan_id(watch_id, status_code=404)
    entry = await _watchlist_io(watchlist.set_paused, watch_id, get_principal(request), req.paused)
    if entry is None:
        return JSONResponse({"error": "Watchlist not found"}, status_code=404)
    return entry

class TestWebhookRequest(BaseModel):
    webhook_url: str

@app.post("/api/watchlist/test-webhook", dependencies=[Depends(require_api_key)])
@limiter.limit("10/minute")
async def test_webhook(request: Request, req: TestWebhookRequest):
    try:
        url = await asyncio.to_thread(_validate_webhook_url, req.webhook_url.strip())
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    payload = {
        "event": "watchlist_test",
        "message": "This is a test webhook from Prism.",
        "target": "example.com",
        "scan_type": "domain",
        "added": 1,
        "removed": 0,
        "changes": ["+test.example.com"],
    }
    try:
        status = await asyncio.to_thread(_send_webhook, url, payload)
    except Exception as e:
        status = getattr(getattr(e, "response", None), "status_code", None)
    if not isinstance(status, int) or not 200 <= status < 300:
        message = "Webhook could not be delivered"
        if isinstance(status, int):
            message += f" (HTTP {status})"
        return JSONResponse({"error": message}, status_code=502)
    return {"ok": True, "url": url}

@app.post("/api/scan", dependencies=[Depends(require_api_key)])
@limiter.limit("10/minute")
async def start_scan(request: Request, req: ScanRequest):
    target, scan_type = await asyncio.to_thread(_validated_target, req.target, req.scan_type)

    webhook_url = None
    if req.webhook_url:
        try:
            webhook_url = await asyncio.to_thread(_validate_webhook_url, req.webhook_url.strip())
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=400)

    principal = get_principal(request)
    check_scan_quota(principal)
    scan_id = str(uuid.uuid4())

    scan = {
        "scan_id": scan_id,
        "target": target,
        "scan_type": scan_type,
        "status": "running",
        "started_at": datetime.now().isoformat(),
        "owner": get_principal(request),
        "results": None,
        "progress": [],
        "modules": req.modules,
        "force_refresh": req.force_refresh,
    }
    with _scan_lock:
        _scans[scan_id] = scan
        _evict_old_scans()

    def _run_in_thread():
        _save_scan(scan_id, scan)
        asyncio.run(_execute_scan(scan_id, target, scan_type, req.modules, webhook_url))

    try:
        threading.Thread(target=_run_in_thread, daemon=True).start()
    except RuntimeError as exc:
        failed = dict(scan, status="error", error="Unable to start scan worker")
        await asyncio.to_thread(_save_scan, scan_id, failed)
        with _scan_lock:
            scan.update(failed)
            _evict_old_scans()
        raise HTTPException(status_code=503, detail=failed["error"]) from exc

    record_scan(principal)
    return {"scan_id": scan_id, "scan_type": scan_type}

@app.get("/api/scan/{scan_id}", dependencies=[Depends(require_api_key)])
@limiter.limit("30/minute")
async def get_scan(request: Request, scan_id: str):
    validate_scan_id(scan_id)
    scan = _load_scan(scan_id)
    if not scan or not _scan_visible_to(scan, get_principal(request)):
        return JSONResponse({"error": "Scan not found"}, status_code=404)
    safe = {k: v for k, v in scan.items() if k not in ("results", "owner")}
    if scan.get("results"):
        res_copy = {k: v for k, v in scan["results"].items() if k not in ("graph", "report_path")}
        safe["results"] = res_copy
    safe["progress"] = scan.get("progress", [])
    return safe

@app.get("/api/scan/{scan_id}/graph", dependencies=[Depends(require_api_key)])
@limiter.limit("30/minute")
async def get_graph(request: Request, scan_id: str):
    validate_scan_id(scan_id)
    scan = _load_scan(scan_id)
    if not scan or not _scan_visible_to(scan, get_principal(request)) or not scan.get("results"):
        return JSONResponse({"error": "Scan not found or not completed"}, status_code=404)
    return scan["results"].get("graph", {"nodes": [], "edges": []})


@app.get("/api/scan/{scan_id}/graph/export", dependencies=[Depends(require_api_key)])
@limiter.limit("30/minute")
async def export_graph(request: Request, scan_id: str, fmt: str = "graphml"):
    validate_scan_id(scan_id)
    scan = _load_scan(scan_id)
    if not scan or not _scan_visible_to(scan, get_principal(request)) or not scan.get("results"):
        return JSONResponse({"error": "Scan not found or not completed"}, status_code=404)
    graph = scan["results"].get("graph", {"nodes": [], "edges": []})
    fmt = (fmt or "graphml").lower()
    from modules.graph_export import to_graphml, to_gexf
    if fmt == "gexf":
        body, media, ext = to_gexf(graph), "application/gexf+xml", "gexf"
    elif fmt == "graphml":
        body, media, ext = to_graphml(graph), "application/graphml+xml", "graphml"
    else:
        return JSONResponse({"error": "Unsupported format. Use graphml or gexf."}, status_code=400)
    filename = f"prism_{scan_id[:8]}.{ext}"
    return Response(
        content=body,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

@app.get("/api/scan/{scan_id}/map", dependencies=[Depends(require_api_key)])
@limiter.limit("30/minute")
async def get_map_data(request: Request, scan_id: str):
    validate_scan_id(scan_id)
    scan = _load_scan(scan_id)
    if not scan or not _scan_visible_to(scan, get_principal(request)) or not scan.get("results"):
        return JSONResponse({"error": "Scan not found or not completed"}, status_code=404)

    results = scan["results"]
    markers = []

    geoip = results.get("geoip", {})
    if geoip and geoip.get("loc") and not geoip.get("error"):
        try:
            lat, lng = map(float, geoip["loc"].split(","))
            markers.append({
                "lat": lat, "lng": lng,
                "ip": geoip.get("ip"),
                "label": geoip.get("ip", scan["target"]),
                "city": geoip.get("city"),
                "region": geoip.get("region"),
                "country": geoip.get("country_name") or geoip.get("country"),
                "org": geoip.get("org"),
                "timezone": geoip.get("timezone"),
                "type": "host",
            })
        except (ValueError, AttributeError):
            pass

    shodan = results.get("shodan", {})
    if shodan and not shodan.get("error"):
        sloc = shodan.get("location", {})
        if sloc and sloc.get("latitude") and sloc.get("longitude"):
            lat, lng = sloc["latitude"], sloc["longitude"]
            if not any(abs(m["lat"] - lat) < 0.01 and abs(m["lng"] - lng) < 0.01 for m in markers):
                markers.append({
                    "lat": lat, "lng": lng,
                    "ip": shodan.get("ip_str"),
                    "label": shodan.get("ip_str", scan["target"]),
                    "city": sloc.get("city"),
                    "region": sloc.get("region_code"),
                    "country": sloc.get("country_name"),
                    "org": shodan.get("org"),
                    "type": "shodan",
                })

    hlr = results.get("hlr", {})
    if hlr and not hlr.get("error"):
        country_str = hlr.get("country_name") or hlr.get("country") or ""
        region_str = hlr.get("location") or hlr.get("region") or ""
        phone_label = hlr.get("formatted") or hlr.get("phone")
        raw_lat = hlr.get("lat", hlr.get("latitude"))
        raw_lng = hlr.get("lng", hlr.get("longitude"))
        lat = None
        lng = None
        try:
            if raw_lat is not None and raw_lng is not None:
                lat = float(raw_lat)
                lng = float(raw_lng)
        except (TypeError, ValueError):
            lat = None
            lng = None

        if lat is not None and lng is not None:
            approx = bool(hlr.get("approximate", False))
            markers.append({
                "lat": lat, "lng": lng,
                "ip": phone_label,
                "label": phone_label,
                "city": region_str or None,
                "country": country_str or None,
                "org": hlr.get("carrier"),
                "timezone": (hlr.get("timezones") or [None])[0],
                "type": "phone",
                "valid": hlr.get("valid"),
                "line_type": hlr.get("line_type"),
                "approximate": approx,
                "precision": hlr.get("precision") or ("approximate" if approx else "exact"),
            })

    center = markers[0] if markers else None
    zoom = 5 if (markers and markers[0].get("type") == "phone") else None

    info = None
    if not markers:
        hlr = results.get("hlr") or {}
        phone = results.get("phone") or {}
        country = hlr.get("country_name") or hlr.get("country") or phone.get("country_name")
        carrier = hlr.get("carrier") or phone.get("carrier")
        region = hlr.get("location") or hlr.get("region") or phone.get("region")
        phone_label = hlr.get("formatted") or hlr.get("phone") or scan["target"]

        place = None
        if region or country:
            place = _geocode_place(", ".join(p for p in (region, country) if p))

        if place:
            bbox = place.get("bbox")
            if bbox:
                clat, clng = (bbox[0] + bbox[1]) / 2, (bbox[2] + bbox[3]) / 2
            else:
                clat, clng = place["lat"], place["lng"]
            markers.append({
                "lat": clat, "lng": clng,
                "bbox": bbox,
                "ip": phone_label, "label": phone_label,
                "city": region or None, "country": country or None,
                "org": carrier, "type": "phone",
                "approximate": True,
                "precision": "region" if region else "country",
            })
            center = markers[0]
            zoom = 7 if region else 4
        elif country or carrier or region:
            info = {
                "reason": "Phone numbers don't expose precise GPS coordinates.",
                "country": country or None,
                "carrier": carrier or None,
                "region": region or None,
            }

    return {"markers": markers, "center": center, "zoom": zoom, "info": info}

def _normalize_lang(raw: Optional[str]) -> str:
    from modules.report_i18n import SUPPORTED_LANGS
    if not raw:
        return "en"
    key = raw.lower().split("-")[0].strip()
    return key if key in SUPPORTED_LANGS else "en"

def _render_download(scan: Dict, lang: str, extension: str) -> Response:
    results = scan["results"]
    generate = generate_pdf_report if extension == "pdf" else generate_html_report
    safe_target = re.sub(r"[^a-zA-Z0-9._-]", "_", scan["target"])[:80]
    filename = f"report_{safe_target}_{datetime.now():%Y%m%d_%H%M%S}.{extension}"
    with tempfile.TemporaryDirectory(prefix="prism-report-") as directory:
        path = Path(directory) / filename
        generate(
            scan["target"], scan["scan_type"], results, results.get("opsec_score"),
            output_path=str(path), lang=_normalize_lang(lang),
        )
        content = path.read_bytes()
    return Response(
        content=content,
        media_type="application/pdf" if extension == "pdf" else "text/html",
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"},
    )


async def _download_report(request: Request, scan_id: str, lang: str, extension: str) -> Response:
    validate_scan_id(scan_id)
    scan = _load_scan(str(uuid.UUID(scan_id)))
    if not scan or not _scan_visible_to(scan, get_principal(request)) or not scan.get("results"):
        return JSONResponse({"error": "Scan not found or not completed"}, status_code=404)
    try:
        return await asyncio.to_thread(_render_download, scan, lang, extension)
    except ImportError as exc:
        return _server_error(exc, f"{extension} generation", status_code=501)
    except Exception as exc:
        return _server_error(exc, f"{extension} generation")


@app.get("/api/scan/{scan_id}/report", dependencies=[Depends(require_api_key)])
@limiter.limit("10/minute")
async def download_report(request: Request, scan_id: str, lang: str = "en"):
    return await _download_report(request, scan_id, lang, "html")


@app.get("/api/scan/{scan_id}/report/pdf", dependencies=[Depends(require_api_key)])
@limiter.limit("5/minute")
async def download_report_pdf(request: Request, scan_id: str, lang: str = "en"):
    return await _download_report(request, scan_id, lang, "pdf")


def _text_field(body: dict, field: str) -> str:
    value = body.get(field, "")
    if not isinstance(value, str):
        raise HTTPException(status_code=400, detail=f"{field} must be a string.")
    return value.strip()


@app.post("/api/url-scan", dependencies=[Depends(require_api_key)])
@limiter.limit("20/minute")
async def scan_url(request: Request, req: dict):
    url = _text_field(req, "url")
    if not url or len(url) > 2048:
        return JSONResponse({"error": "No URL provided or URL too long"}, status_code=400)
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    try:
        await asyncio.to_thread(validate_url_not_private, url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid URL.") from exc
    from modules.url_scanner import URLScanner
    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(None, URLScanner().scan, url)
    return result

_OUI_DATA: Optional[Dict[str, str]] = None

def _get_oui_data() -> Dict[str, str]:
    global _OUI_DATA
    if _OUI_DATA is None:
        oui_path = os.path.join(os.path.dirname(__file__), "oui_data.json")
        try:
            with open(oui_path, "r", encoding="utf-8") as f:
                _OUI_DATA = json.load(f)
        except Exception:
            _OUI_DATA = {}
    return _OUI_DATA

def _lookup_local_oui(mac: str) -> Optional[str]:
    oui_data = _get_oui_data()
    prefix = mac.upper().replace("-", ":")
    first_three = ":".join(prefix.split(":")[:3])
    return oui_data.get(first_three)

def _fetch_mac_vendor(normalized_mac: str) -> Dict[str, Any]:
    """Ask macvendors.com for the vendor of a normalized MAC address.

    A 404 means the prefix is not registered (random and locally administered
    MACs hit this all the time), which is an answer, not a failure. A 429 means
    the free API's rate limit was hit and the caller should retry shortly.
    """
    result: Dict[str, Any] = {"mac": normalized_mac, "vendor": None, "source": "api"}
    try:
        resp = get_with_retry(
            f"https://api.macvendors.com/{normalized_mac}",
            service_lookup=True,
            attempts=1,
            timeout=10,
            proxies=get_proxies(),
        )
    except _requests.RequestException:
        return annotate(result, ERROR, "macvendors.com could not be reached")
    if resp.status_code == 200:
        result["vendor"] = resp.text.strip()
        return annotate(result, OK)
    if resp.status_code == 404:
        return annotate(result, OK, "Vendor not registered")
    if resp.status_code == 429:
        return annotate(result, RATE_LIMITED, "macvendors.com rate limit, try again in a second")
    return annotate(result, ERROR, f"API returned status {resp.status_code}")

@app.post("/api/mac-lookup", dependencies=[Depends(require_api_key)])
@limiter.limit("20/minute")
async def mac_lookup(request: Request, req: dict):
    mac = _text_field(req, "mac")
    if not mac or len(mac) > 17:
        return JSONResponse({"error": "No MAC address provided or format too long"}, status_code=400)
    mac_pattern = re.compile(r'^([0-9A-Fa-f]{2}[:-]){5}([0-9A-Fa-f]{2})$')
    if not mac_pattern.match(mac):
        return JSONResponse({"error": "Invalid MAC address format. Expected: 00:00:5e:00:53:af"}, status_code=400)

    normalized_mac = mac.upper().replace("-", ":")
    cached = _get_cached("mac", normalized_mac)
    if cached:
        return cached

    vendor = _lookup_local_oui(normalized_mac)
    if vendor:
        result = {"mac": normalized_mac, "vendor": vendor, "source": "local"}
        _set_cache("mac", normalized_mac, result)
        return result

    try:
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(None, _fetch_mac_vendor, normalized_mac)
        if result.get("vendor") and not result.get("error"):
            _set_cache("mac", normalized_mac, result)
        return result
    except Exception as e:
        local_vendor = _lookup_local_oui(normalized_mac)
        if local_vendor:
            result = {"mac": normalized_mac, "vendor": local_vendor, "source": "local_fallback"}
            _set_cache("mac", normalized_mac, result)
            return result
        return _server_error(e, "MAC lookup for {}".format(normalized_mac))

@app.post("/api/crypto", dependencies=[Depends(require_api_key)])
@limiter.limit("20/minute")
async def crypto_lookup(request: Request, req: dict):
    address = _text_field(req, "address")
    if not address or len(address) > 256:
        return JSONResponse({"error": "No address provided or address too long"}, status_code=400)
    from modules.crypto_lookup import CryptoLookup
    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(None, CryptoLookup().lookup, address)
    return result

@app.post("/api/darkweb", dependencies=[Depends(require_api_key)])
@limiter.limit("10/minute")
async def darkweb_search(request: Request, req: dict):
    query = _text_field(req, "query")
    if not query or len(query) > 512:
        return JSONResponse({"error": "No query provided or query too long"}, status_code=400)
    from modules.darkweb_search import DarkWebSearch
    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(None, DarkWebSearch().search, query)
    return result

@app.post("/api/qr-decode", dependencies=[Depends(require_api_key), Depends(check_upload_size)])
@limiter.limit("20/minute")
async def decode_qr(request: Request, file: UploadFile = File(...)):
    from web.security import MAX_UPLOAD_BYTES
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        return JSONResponse({"error": "File too large"}, status_code=413)
    from modules.qr_decoder import QRDecoder
    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(None, QRDecoder().decode, data, file.filename)
    return result

@app.post("/api/email-headers", dependencies=[Depends(require_api_key)])
@limiter.limit("20/minute")
async def analyze_email_headers(request: Request, req: dict):
    raw = _text_field(req, "headers")
    if not raw or len(raw) > 50000:
        return JSONResponse({"error": "No headers provided or input too large"}, status_code=400)
    from modules.email_header_analyzer import analyze_headers
    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(None, analyze_headers, raw)
    return result

@app.post("/api/metadata", dependencies=[Depends(require_api_key), Depends(check_upload_size)])
@limiter.limit("20/minute")
async def extract_metadata_endpoint(request: Request, file: UploadFile = File(...)):
    import tempfile, shutil
    ALLOWED_EXTS = {".jpg", ".jpeg", ".png", ".tiff", ".tif", ".heic", ".heif", ".webp", ".pdf", ".docx", ".docm"}
    suffix = os.path.splitext(file.filename or "")[1].lower()
    if suffix not in ALLOWED_EXTS:
        return JSONResponse({"error": f"Unsupported file type: {suffix}"}, status_code=400)
    loop = asyncio.get_running_loop()

    def _spool() -> str:
        from web.security import MAX_UPLOAD_BYTES
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                tmp_path = tmp.name
                written = 0
                while True:
                    chunk = file.file.read(64 * 1024)
                    if not chunk:
                        break
                    written += tmp.write(chunk)
                    if written > MAX_UPLOAD_BYTES:
                        raise HTTPException(
                            status_code=413,
                            detail=f"File too large. Max {MAX_UPLOAD_BYTES // (1024*1024)} MB allowed.",
                        )
                return tmp_path
        except Exception:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            raise

    tmp_path = await loop.run_in_executor(None, _spool)
    try:
        from modules.metadata_extractor import extract_metadata
        result = await loop.run_in_executor(None, extract_metadata, tmp_path)
        result["filename"] = file.filename
        result["file_type"] = result.pop("format", None)
        result["file_size"] = result.pop("size_bytes", None)
        result["exif"] = result.pop("raw_exif", {})
        return result
    finally:
        try:
            os.unlink(tmp_path)
        except Exception:
            pass

def _llm_error_message(err) -> str:
    if isinstance(err, dict):
        return str(err.get("message") or err.get("code") or err)
    return str(err)


_LLM_BLOCKED_HINTS = (
    "access denied",
    "security policy",
    "unavailable in your",
    "not available in your",
    "region",
    "country",
    "forbidden",
    "cloudflare",
)


def _looks_geo_blocked(message: str) -> bool:
    low = (message or "").lower()
    return any(hint in low for hint in _LLM_BLOCKED_HINTS)


def _call_llm(provider: Dict[str, str], payload: Dict[str, Any]) -> Dict[str, Any]:
    body = dict(payload)
    body["model"] = provider["model"]
    # Reasoning consumes the same small completion budget as the visible answer.
    # Only use provider-specific options on the known built-in models.
    if provider["name"] == "openrouter" and body["model"] == config.DEFAULT_OPENROUTER_MODEL:
        body.setdefault("reasoning", {"enabled": False})
    elif provider["name"] == "groq" and body["model"] == config.DEFAULT_GROQ_MODEL:
        body.setdefault("reasoning_effort", "low")
    try:
        r = post_completion(
            provider["url"],
            headers={"Authorization": f"Bearer {provider['key']}", "Content-Type": "application/json",
                     "HTTP-Referer": "https://getprism.su", "X-Title": "PRISM OSINT"},
            json=body,
            timeout=(10, int(os.getenv("LLM_TIMEOUT", "90") or 90)),
            proxies=config.LLM_PROXIES,
        )
    except _requests.exceptions.ProxyError:
        return {"error": f"Proxy connection failed for {provider['name']}"}
    except _requests.Timeout:
        return {"error": f"Request to {provider['name']} timed out"}
    except Exception:
        return {"error": f"{provider['name']} could not be reached"}
    try:
        data = r.json()
    except ValueError:
        return {"error": f"Invalid response from {provider['name']} (HTTP {r.status_code})"}
    if isinstance(data, dict) and data.get("error"):
        return {"error": data["error"]}
    if not isinstance(data, dict) or not r.ok:
        return {"error": f"Unexpected response from {provider['name']} (HTTP {r.status_code})"}
    return data


def _llm_complete(payload: Dict[str, Any]) -> Dict[str, Any]:
    providers = llm_providers()
    if not providers:
        return {"error": "No LLM provider configured. Set LLM_API_KEY, OPENROUTER_API_KEY or GROQ_API_KEY in .env."}

    attempts = []
    for provider in providers:
        data = _call_llm(provider, payload)
        choices = data.get("choices")
        first = choices[0] if isinstance(choices, list) and choices else None
        reply = first.get("message") if isinstance(first, dict) else None
        content = reply.get("content") if isinstance(reply, dict) else None
        if isinstance(content, list):
            content = "".join(
                part["text"] for part in content if isinstance(part, dict)
                and part.get("type") == "text" and isinstance(part.get("text"), str)
            )
        if isinstance(content, str) and content.strip():
            return {"text": content,
                    "model": data.get("model") or provider["model"],
                    "provider": provider["name"]}
        if data.get("error"):
            message = _llm_error_message(data["error"])
        elif not isinstance(first, dict):
            message = "no completion choices returned"
        elif first.get("finish_reason") == "length":
            message = "completion token limit reached before any answer text"
        elif first.get("error") or first.get("finish_reason") == "error":
            message = "provider failed while generating the answer"
        else:
            message = "completion contained no answer text"
        attempts.append(f"{provider['name']}: {safe_reason(message)[:200]}")

    if len(attempts) == 1:
        return {"error": attempts[0].split(": ", 1)[-1], "tried": attempts}
    blocked = [a for a in attempts if _looks_geo_blocked(a)]
    lead = "No configured LLM provider returned a completion."
    if blocked:
        lead += " Providers commonly reject traffic from datacentre regions at their edge."
    return {"error": lead + " " + "; ".join(attempts), "tried": attempts}

@app.post("/api/ai/summary", dependencies=[Depends(require_api_key)])
@limiter.limit("10/minute")
async def ai_summary(request: Request, req: dict):
    if not llm_providers():
        return JSONResponse({"error": "No LLM provider configured. Set LLM_API_KEY, OPENROUTER_API_KEY or GROQ_API_KEY in .env."}, status_code=400)
    scan_id = req.get("scan_id")
    scan = _load_scan(scan_id) if scan_id else None
    if not scan or not _scan_visible_to(scan, get_principal(request)) or not scan.get("results"):
        return JSONResponse({"error": "Scan not found"}, status_code=404)

    results = scan["results"]
    summary_data = {k: v for k, v in results.items()
                    if k not in ("graph", "report_path") and v and not (isinstance(v, dict) and v.get("error"))}

    prompt = (
        f"You are a professional OSINT analyst. Analyze the following reconnaissance results for target '{scan['target']}' "
        f"(type: {scan['scan_type']}) and provide:\n"
        "1. A concise executive summary (3-4 sentences)\n"
        "2. Key findings (bullet points)\n"
        "3. Risk assessment (Low/Medium/High with reasoning)\n"
        "4. Recommended next investigation steps\n\n"
        f"Data:\n{json.dumps(summary_data, indent=2, default=str)[:6000]}"
    )

    payload = {"messages": [{"role": "user", "content": prompt}], "temperature": 0.3, "max_tokens": 1024}
    try:
        loop = asyncio.get_running_loop()
        outcome = await loop.run_in_executor(None, lambda: _llm_complete(payload))
        if outcome.get("error"):
            return JSONResponse({"error": outcome["error"], "tried": outcome.get("tried", [])}, status_code=400)
        return {"summary": outcome["text"], "model": outcome["model"], "provider": outcome["provider"]}
    except Exception as e:
        return _server_error(e, "AI summary generation")

@app.post("/api/ai/chat", dependencies=[Depends(require_api_key)])
@limiter.limit("10/minute")
async def ai_chat(request: Request, req: dict):
    if not llm_providers():
        return JSONResponse({"error": "No LLM provider configured. Set LLM_API_KEY, OPENROUTER_API_KEY or GROQ_API_KEY in .env."}, status_code=400)
    scan_id = req.get("scan_id")
    message = _text_field(req, "message")
    if not message:
        return JSONResponse({"error": "No message provided"}, status_code=400)
    scan = _load_scan(scan_id) if scan_id else None
    if scan and not _scan_visible_to(scan, get_principal(request)):
        scan = None
    context = ""
    if scan and scan.get("results"):
        results = scan["results"]
        summary_data = {k: v for k, v in results.items()
                        if k not in ("graph", "report_path") and v
                        and not (isinstance(v, dict) and v.get("error"))}
        context = (f"OSINT scan of '{scan['target']}' (type: {scan['scan_type']}):\n"
                   f"{json.dumps(summary_data, indent=2, default=str)[:4000]}\n\n")
    payload = {
        "messages": [
            {"role": "system", "content": (
                "You are a professional OSINT analyst assistant. "
                + (f"Context:\n{context}" if context else "Answer general OSINT questions concisely.")
            )},
            {"role": "user", "content": message},
        ],
        "temperature": 0.5,
        "max_tokens": 512,
    }
    try:
        loop = asyncio.get_running_loop()
        outcome = await loop.run_in_executor(None, lambda: _llm_complete(payload))
        if outcome.get("error"):
            return JSONResponse({"error": outcome["error"], "tried": outcome.get("tried", [])}, status_code=400)
        return {"reply": outcome["text"], "model": outcome["model"], "provider": outcome["provider"]}
    except Exception as e:
        return _server_error(e, "AI chat")

@app.get("/api/scans", dependencies=[Depends(require_api_key)])
@limiter.limit("30/minute")
async def list_scans(request: Request):
    try:
        return await asyncio.to_thread(_list_scans_from_disk, get_principal(request))
    except OSError as exc:
        raise HTTPException(status_code=503, detail="Scan history is unavailable.") from exc


def _clear_history(principal: str) -> int:
    names = {name[:-5] for name in os.listdir(_SCANS_DIR) if name.endswith(".json")}
    deletions = 0
    for scan_id in names.union(_scans.copy()):
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", scan_id):
            continue
        path = _scan_path(scan_id)
        if scan_id in names:
            try:
                with open(path, encoding="utf-8") as f:
                    stored = json.load(f)
            except (ValueError, FileNotFoundError):
                continue
            if (not isinstance(stored, dict) or stored.get("scan_id") != scan_id
                    or not _scan_visible_to(stored, principal)):
                continue
        with _scan_lock:
            resident = _scans.get(scan_id)
            if resident and (not _scan_visible_to(resident, principal) or resident.get("status") == "running"):
                continue
            if scan_id not in names and not resident:
                continue
            try:
                os.remove(path)
            except FileNotFoundError:
                if not resident:
                    continue
            _scans.pop(scan_id, None)
            deletions += 1
    return deletions


@app.delete("/api/scans", dependencies=[Depends(require_api_key)])
@limiter.limit("10/minute")
async def clear_scans(request: Request):
    try:
        return {"deleted": await asyncio.to_thread(_clear_history, get_principal(request))}
    except OSError as exc:
        raise HTTPException(status_code=503, detail="Could not clear scan history.") from exc


@app.websocket("/ws/{scan_id}")
async def websocket_endpoint(websocket: WebSocket, scan_id: str):
    try:
        validate_scan_id(scan_id)
    except Exception:
        await websocket.close(code=1008)
        return
    token = websocket.query_params.get("api_key", "")
    principal = principal_for_key(token)
    if principal is None:
        await websocket.close(code=1008)
        return
    scan = _scans.get(scan_id) or _load_scan(scan_id)
    if scan and not _scan_visible_to(scan, principal):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    if not scan:
        await websocket.send_json({"type": "error", "error": "Unknown scan ID"})
        await websocket.close()
        return

    try:
        # A worker thread appends to progress. Give each viewer a separate
        # cursor so reconnecting or opening another tab cannot consume events.
        cursor = 0
        last_sent = time.monotonic()
        while True:
            status = scan.get("status")
            for msg in scan.get("progress", [])[cursor:]:
                await websocket.send_json(msg)
                cursor += 1
                last_sent = time.monotonic()
                if msg.get("type") == "_done":
                    return
            if status in ("completed", "error", "failed"):
                await websocket.send_json({"type": "_done"})
                break
            if time.monotonic() - last_sent >= 20:
                await websocket.send_json({"type": "heartbeat"})
                last_sent = time.monotonic()
            await asyncio.sleep(0.25)
    except WebSocketDisconnect:
        pass
    finally:
        try:
            await websocket.close()
        except Exception:
            pass

def _frontend_config_script() -> str:
    config = {
        "apiUrl": os.getenv("NEXT_PUBLIC_API_URL", ""),
        "apiKey": os.getenv("PRISM_UI_API_KEY", os.getenv("NEXT_PUBLIC_API_KEY", "")),
        "basePath": _BASE_PATH,
        "demoMode": env_flag("PRISM_DEMO_MODE"),
    }
    # A separately hosted API can have a different set of binaries.
    if not config["apiUrl"] and not has_maigret_binary():
        config["unavailableModules"] = ["maigret"]
    payload = json.dumps(config, separators=(",", ":")).replace("</", "<\\/")
    return f'<script id="prism-runtime-config">window.__PRISM_CONFIG__={payload};</script>'

def _frontend_not_found() -> JSONResponse:
    return JSONResponse({"detail": "Frontend build not found"}, status_code=404)

def _is_reserved_frontend_path(path: str) -> bool:
    first_segment = path.strip("/").split("/", 1)[0]
    return first_segment in _RESERVED_FRONTEND_PATHS

def _safe_frontend_file(path: str) -> Optional[Path]:
    if not _FRONTEND_DIR.is_dir():
        return None
    root = _FRONTEND_DIR.resolve()
    try:
        candidate = (root / path).resolve()
        candidate.relative_to(root)
    except ValueError:
        return None
    if candidate.is_dir():
        index = candidate / "index.html"
        return index if index.is_file() else None
    return candidate if candidate.is_file() else None

def _serve_frontend_index(index_path: Path) -> Response:
    html = index_path.read_text(encoding="utf-8")
    script = _frontend_config_script()
    if "</head>" in html:
        html = html.replace("</head>", f"{script}</head>", 1)
    else:
        html = f"{script}{html}"
    return Response(html, media_type="text/html")

def _serve_frontend_path(path: str):
    normalized = path.strip("/")
    if normalized and _is_reserved_frontend_path(normalized):
        return JSONResponse({"detail": "Not found"}, status_code=404)

    file_path = _safe_frontend_file(normalized or "index.html")
    if file_path:
        if file_path.name == "index.html":
            return _serve_frontend_index(file_path)
        return FileResponse(file_path)

    index_path = _safe_frontend_file("index.html")
    if index_path:
        return _serve_frontend_index(index_path)
    return _frontend_not_found()

@app.get("/", include_in_schema=False)
async def frontend_root():
    return _serve_frontend_path("")

@app.get("/{full_path:path}", include_in_schema=False)
async def frontend_fallback(full_path: str):
    return _serve_frontend_path(full_path)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("web.app:app", host="0.0.0.0", port=8080, reload=True, proxy_headers=False)
