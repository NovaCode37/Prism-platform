import json
import os
import tempfile
import threading
import time
import uuid
from contextlib import suppress
from typing import Any, Dict, List, Optional, Set, Tuple

from pydantic import BaseModel, ConfigDict, Field, ValidationError

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_WATCHLIST_DIR = os.path.join(_ROOT, "watchlist_data")
os.makedirs(_WATCHLIST_DIR, exist_ok=True)

ANONYMOUS = "anonymous"
MAX_ALERTS = 50
MAX_LEAVES = 800
_WRITE_LOCK = threading.Lock()

_VOLATILE_KEYS = {
    "response_time", "started_at", "completed_at", "timestamp", "generated_at",
    "duration", "scan_id", "report_path", "graph", "last_snapshot", "first_snapshot",
    "status_reason", "total_urls", "scanned_at", "elapsed", "took",
}


class _StoredAlert(BaseModel):
    model_config = ConfigDict(strict=True, allow_inf_nan=False)

    at: float
    added: List[str]
    removed: List[str]
    added_count: int
    removed_count: int


class _StoredEntry(BaseModel):
    model_config = ConfigDict(strict=True, allow_inf_nan=False)

    id: str
    owner: str = ANONYMOUS
    target: str
    scan_type: str
    modules: List[str] = Field(default_factory=list)
    interval_hours: float = Field(gt=0, le=24 * 30)
    webhook_url: Optional[str] = None
    created_at: float
    last_run: Optional[float] = None
    next_run: float
    last_status: str = "pending"
    run_count: int = Field(default=0, ge=0)
    fingerprint: Optional[List[str]] = None
    alerts: List[_StoredAlert] = Field(default_factory=list)
    paused: bool = False


def _path(watch_id: str) -> str:
    return os.path.join(_WATCHLIST_DIR, f"{watch_id}.json")


def _save(entry: Dict[str, Any]) -> None:
    # Stage in the same directory so readers see either complete snapshot.
    path = _path(entry["id"])
    pending = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=_WATCHLIST_DIR, encoding="utf-8", delete=False) as f:
            pending = f.name
            json.dump(entry, f, allow_nan=False)
        os.replace(pending, path)
        pending = None
    finally:
        if pending:
            with suppress(FileNotFoundError):
                os.remove(pending)


def get_watchlist(watch_id: str) -> Optional[Dict[str, Any]]:
    try:
        with open(_path(watch_id), "rb") as f:
            entry = _StoredEntry.model_validate_json(f.read())
    except (FileNotFoundError, ValidationError):
        return None
    return entry.model_dump() if entry.id == watch_id else None


def _all() -> List[Dict[str, Any]]:
    out = []
    for fname in os.listdir(_WATCHLIST_DIR):
        if not fname.endswith(".json"):
            continue
        try:
            entry = get_watchlist(fname[:-5])
        except OSError:
            continue
        if entry:
            out.append(entry)
    return out


def _public(entry: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in entry.items() if k not in ("owner", "fingerprint")}


def list_watchlists(principal: str) -> List[Dict[str, Any]]:
    items = [e for e in _all() if (e.get("owner") or ANONYMOUS) == principal]
    items.sort(key=lambda e: e["created_at"], reverse=True)
    return [_public(e) for e in items]


def create_watchlist(principal: str, target: str, scan_type: str,
                     modules: Optional[List[str]], interval_hours: float,
                     webhook_url: Optional[str] = None) -> Dict[str, Any]:
    watch_id = str(uuid.uuid4())
    now = time.time()
    entry = {
        "id": watch_id,
        "owner": principal,
        "target": target,
        "scan_type": scan_type,
        "modules": modules or [],
        "interval_hours": float(interval_hours),
        "webhook_url": webhook_url,
        "created_at": now,
        "last_run": None,
        "next_run": now,
        "last_status": "pending",
        "run_count": 0,
        "fingerprint": None,
        "alerts": [],
        "paused": False,
    }
    with _WRITE_LOCK:
        _save(entry)
    return _public(entry)


def delete_watchlist(watch_id: str, principal: str) -> bool:
    with _WRITE_LOCK:
        entry = get_watchlist(watch_id)
        if not entry or (entry.get("owner") or ANONYMOUS) != principal:
            return False
        try:
            os.remove(_path(watch_id))
        except FileNotFoundError:
            return False
    return True


def set_paused(watch_id: str, principal: str, paused: bool) -> Optional[Dict[str, Any]]:
    with _WRITE_LOCK:
        entry = get_watchlist(watch_id)
        if not entry or (entry.get("owner") or ANONYMOUS) != principal:
            return None
        entry["paused"] = bool(paused)
        _save(entry)
    return _public(entry)


def due_watchlists() -> List[Dict[str, Any]]:
    now = time.time()
    return [e for e in _all() if not e["paused"] and e["next_run"] <= now]


def _flatten(obj: Any, prefix: str, out: Set[str]) -> None:
    if len(out) >= MAX_LEAVES:
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in _VOLATILE_KEYS:
                continue
            _flatten(v, f"{prefix}.{k}" if prefix else str(k), out)
    elif isinstance(obj, list):
        for item in obj:
            if len(out) >= MAX_LEAVES:
                break
            if isinstance(item, (dict, list)):
                _flatten(item, f"{prefix}[]", out)
            else:
                out.add(f"{prefix}[]={item}")
    elif obj is not None:
        out.add(f"{prefix}={obj}")


def fingerprint(results: Dict[str, Any]) -> List[str]:
    out: Set[str] = set()
    _flatten(results, "", out)
    return sorted(out)


_DIAGNOSTIC_KEYS = {"error", "status", "target"}


def _unavailable_modules(results: Dict[str, Any]) -> List[str]:
    """Modules that answered this run with an error and no data."""
    return [
        name for name, result in results.items()
        if isinstance(result, dict) and result.get("error")
        and not fingerprint({k: v for k, v in result.items() if k not in _DIAGNOSTIC_KEYS})
    ]


def _module_leaves(fp: List[str], name: str) -> Set[str]:
    return {leaf for leaf in fp if leaf.startswith((f"{name}.", f"{name}=", f"{name}[]"))}


def diff(old: Optional[List[str]], new: List[str]) -> Tuple[List[str], List[str]]:
    old_set = set(old or [])
    new_set = set(new)
    added = sorted(new_set - old_set)
    removed = sorted(old_set - new_set)
    return added, removed


def mark_error(watch_id: str) -> None:
    record_run(watch_id, {}, status="error")


def record_run(watch_id: str, results: Dict[str, Any], status: str = "completed") -> Optional[Dict[str, Any]]:
    new_fp = fingerprint(results) if status == "completed" else None
    unavailable = _unavailable_modules(results) if new_fp is not None else []
    with _WRITE_LOCK:
        entry = get_watchlist(watch_id)
        if not entry or entry["paused"]:
            return None
        now = time.time()
        entry["last_run"] = now
        entry["last_status"] = status
        entry["next_run"] = now + entry["interval_hours"] * 3600
        alert = None
        if new_fp is not None:
            alert = _record_changes(entry, new_fp, now, unavailable)
            entry["run_count"] += 1
        _save(entry)
        return alert


def _record_changes(entry: Dict[str, Any], new_fp: List[str], now: float,
                    unavailable: List[str]) -> Optional[Dict[str, Any]]:
    old_fp = entry["fingerprint"]
    if unavailable:
        current = set(new_fp)
        for name in unavailable:
            current = (current - _module_leaves(new_fp, name)) | _module_leaves(old_fp or [], name)
        new_fp = sorted(current)
    alert = None
    if old_fp is not None:
        added, removed = diff(old_fp, new_fp)
        if added or removed:
            alert = {
                "at": now,
                "added": added[:40],
                "removed": removed[:40],
                "added_count": len(added),
                "removed_count": len(removed),
            }
            entry["alerts"] = ([alert] + entry.get("alerts", []))[:MAX_ALERTS]

    entry["fingerprint"] = new_fp
    return alert
