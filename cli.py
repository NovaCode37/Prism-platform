#!/usr/bin/env python3

import argparse
import asyncio
import json
import os
import shutil
import sys
from datetime import datetime
from typing import Any, Dict, List, Optional

_PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

import config
from config import PRISM_VERSION
from modules.targets import detect_type, normalize_target, prepare_target

__version__ = PRISM_VERSION

MODULES_BY_TARGET_TYPE: Dict[str, tuple[str, ...]] = {
    "domain": (
        "whois",
        "rdap",
        "dns",
        "geoip",
        "cert_transparency",
        "website",
        "wayback",
        "shodan",
        "virustotal",
        "onion",
        "censys",
        "hudsonrock",
        "lunar",
        "netapi",
        "darkeye",
    ),
    "ip": (
        "geoip",
        "shodan",
        "virustotal",
        "abuseipdb",
        "censys",
        "netapi",
    ),
    "email": (
        "smtp",
        "leaks",
        "emailrep",
        "hudsonrock",
        "darkeye",
    ),
    "phone": (
        "hlr",
    ),
    "telegram": (
        "telegram",
    ),
    "username": (
        "blackbird",
        "maigret",
        "hudsonrock",
    ),
}

ALL_MODULES = tuple(
    dict.fromkeys(m for mods in MODULES_BY_TARGET_TYPE.values() for m in mods)
)

REQUIRED_ENV: Dict[str, tuple[str, ...]] = {
    "virustotal": ("VIRUSTOTAL_API_KEY",),
    "abuseipdb": ("ABUSEIPDB_API_KEY",),
    "censys": ("CENSYS_PAT", "CENSYS_API_KEY"),
    "hudsonrock": ("HUDSONROCK_ENABLED",),
    "lunar": ("LUNAR_ENABLED",),
    "netapi": ("NETAPI_ENABLED", "NETAPI_API_KEY"),
    "darkeye": ("DARKEYE_HIBR_API_KEY", "DARKEYE_BREACHHOUSE_API_KEY"),
}

OPTIONAL_ENV: Dict[str, tuple[str, ...]] = {
    "geoip": ("IPINFO_API_KEY",),
    "shodan": ("SHODAN_API_KEY",),
    "leaks": ("HIBP_API_KEY", "LEAK_LOOKUP_API_KEY"),
    "hlr": ("NUMVERIFY_API_KEY",),
    "telegram": ("TELEGRAM_BOT_TOKEN",),
}


def _env_is_set(name: str) -> bool:
    value = os.getenv(name, "").strip()
    if name.endswith("_ENABLED"):
        return value.lower() in ("1", "true", "yes", "on")
    return bool(value)


# Modules that run a separate program instead of needing a key. Without it they are reported
# `skipped` at scan time, so the listing has to say whether it was found.
REQUIRED_BINARY: Dict[str, str] = {
    "maigret": "maigret",
}


def _find_maigret() -> Optional[str]:
    """Where maigret would be run from, looked up the way modules/maigret_wrapper.py does it:
    MAIGRET_BIN first, then the project's venv-maigret, then PATH. Nothing is executed."""
    custom = os.getenv("MAIGRET_BIN")
    if custom and os.path.isfile(custom):
        return custom
    project_root = os.path.dirname(os.path.abspath(__file__))
    for path in (
        os.path.join(project_root, "venv-maigret", "bin", "maigret"),
        os.path.join(project_root, "venv-maigret", "Scripts", "maigret.exe"),
    ):
        if os.path.isfile(path):
            return path
    return shutil.which("maigret")


_BINARY_FINDERS = {"maigret": _find_maigret}


def describe_modules(scan_type: Optional[str] = None) -> Dict[str, List[Dict[str, Any]]]:
    types = [scan_type] if scan_type else list(MODULES_BY_TARGET_TYPE)
    out: Dict[str, List[Dict[str, Any]]] = {}
    for t in types:
        rows = []
        for name in MODULES_BY_TARGET_TYPE[t]:
            env = REQUIRED_ENV.get(name) or OPTIONAL_ENV.get(name) or ()
            row: Dict[str, Any] = {
                "name": name,
                "env": list(env),
                "key": "required" if name in REQUIRED_ENV else ("optional" if env else None),
                "configured": any(_env_is_set(v) for v in env) if env else None,
            }
            binary = REQUIRED_BINARY.get(name)
            if binary is not None:
                row["requires"] = binary
                row["found"] = _BINARY_FINDERS[binary]() is not None
            rows.append(row)
        out[t] = rows
    return out


def _parse_target(args: argparse.Namespace, parser: argparse.ArgumentParser) -> tuple[str, str]:
    try:
        return prepare_target(args.target, args.scan_type or "auto")
    except ValueError as exc:
        parser.error(str(exc))



async def run_scan(
    target: str,
    scan_type: str,
    modules: Optional[List[str]] = None,
    verbose: bool = False,
) -> Dict[str, Any]:
    results: Dict[str, Any] = {}
    selected = set(modules) if modules else set()
    all_modules = not selected
    applicable_modules = set(MODULES_BY_TARGET_TYPE.get(scan_type, ()))

    def want(name: str) -> bool:
        if name not in applicable_modules:
            return False
        return all_modules or name in selected

    def _log(msg: str) -> None:
        if verbose:
            print(f"  [*] {msg}", file=sys.stderr)

    if scan_type in ("domain", "ip"):
        if want("whois") and scan_type == "domain":
            _log("Running whois ...")
            from modules.extra_tools import WhoisLookup
            results["whois"] = await _invoke(WhoisLookup().lookup, target)

        if want("rdap") and scan_type == "domain":
            _log("Running rdap ...")
            from modules.rdap import RDAPLookup
            results["rdap"] = await _invoke(RDAPLookup().lookup, target)

        if want("dns") and scan_type == "domain":
            _log("Running dns ...")
            from modules.extra_tools import DNSLookup
            results["dns"] = await _invoke(DNSLookup().lookup, target)

        if want("geoip"):
            _log("Running geoip ...")
            from modules.extra_tools import GeoIPLookup
            results["geoip"] = await _invoke(GeoIPLookup().lookup, target)

        if want("cert_transparency") and scan_type == "domain":
            _log("Running cert_transparency ...")
            from modules.cert_transparency import CertTransparency
            results["cert_transparency"] = await _invoke(CertTransparency().search, target)

        if want("website") and scan_type == "domain":
            _log("Running website ...")
            from modules.extra_tools import WebsiteAnalyzer
            results["website"] = await _invoke(WebsiteAnalyzer().analyze, target)

        if want("wayback") and scan_type == "domain":
            _log("Running wayback ...")
            from modules.wayback import WaybackMachine
            wb = WaybackMachine()
            wayback_snap = await _invoke(wb.get_snapshots, target, 15)
            wayback_urls = await _invoke(wb.get_all_urls, target, 200)
            merged = dict(wayback_snap) if isinstance(wayback_snap, dict) else {}
            if isinstance(wayback_urls, dict):
                merged["urls"] = wayback_urls.get("urls", [])
                merged["total_urls"] = wayback_urls.get("total", 0)
                merged["interesting"] = wayback_urls.get("interesting", [])
                if wayback_urls.get("error") and not merged.get("error"):
                    merged["urls_error"] = wayback_urls["error"]
            results["wayback"] = merged

        if want("shodan"):
            _log("Running shodan ...")
            from modules.shodan_lookup import ShodanLookup
            ip = target
            if scan_type == "domain":
                import socket
                try:
                    ip = socket.gethostbyname(target)
                except Exception:
                    ip = target
            results["shodan"] = await _invoke(ShodanLookup().host_info, ip)

        if want("virustotal"):
            _log("Running virustotal ...")
            from modules.threat_intel import VirusTotal
            vt = VirusTotal()
            if scan_type == "ip":
                results["virustotal"] = await _invoke(vt.check_ip, target)
            else:
                results["virustotal"] = await _invoke(vt.check_domain, target)

        if want("abuseipdb") and scan_type == "ip":
            _log("Running abuseipdb ...")
            from modules.threat_intel import AbuseIPDB
            results["abuseipdb"] = await _invoke(AbuseIPDB().check_ip, target)

        if want("onion") and scan_type == "domain":
            _log("Running onion ...")
            from modules.onion_checker import OnionChecker
            results["onion"] = await _invoke(OnionChecker().check, target)

        if want("censys"):
            _log("Running censys ...")
            from modules.censys_lookup import CensysLookup
            cl = CensysLookup()
            if scan_type == "domain":
                results["censys"] = await _invoke(cl.search_domain, target)
            else:
                results["censys"] = await _invoke(cl.search_ip, target)

        if want("hudsonrock") and scan_type == "domain":
            _log("Running hudsonrock ...")
            from modules.hudsonrock import HudsonRockLookup
            results["hudsonrock"] = await _invoke(HudsonRockLookup().search_domain, target)

        if want("lunar") and scan_type == "domain":
            _log("Running lunar ...")
            from modules.lunar import LunarLookup
            results["lunar"] = await _invoke(LunarLookup().search_domain, target)

        if want("netapi"):
            _log("Running netapi ...")
            from modules.netapi import NetAPILookup
            na = NetAPILookup()
            if scan_type == "ip":
                results["netapi"] = await _invoke(na.search_ip, target)
            else:
                results["netapi"] = await _invoke(na.search_domain, target)
        if want("darkeye") and scan_type == "domain":
            _log("Running darkeye ...")
            from modules.darkeye import DarkEyeLookup
            results["darkeye"] = await _invoke(DarkEyeLookup().search_domain, target)

    elif scan_type == "email":
        if want("smtp"):
            _log("Running smtp ...")
            from modules.smtp_verify import SMTPVerifier
            results["smtp"] = await _invoke(SMTPVerifier().verify_email, target)

        if want("leaks"):
            _log("Running leaks ...")
            from modules.leak_lookup import LeakLookup
            results["breaches"] = await _invoke(LeakLookup().check_email_full, target)

        if want("emailrep"):
            _log("Running emailrep ...")
            from modules.hunter import EmailRepLookup
            results["emailrep"] = await _invoke(EmailRepLookup().lookup, target)

        if want("hudsonrock"):
            _log("Running hudsonrock ...")
            from modules.hudsonrock import HudsonRockLookup
            results["hudsonrock"] = await _invoke(HudsonRockLookup().search_email, target)

        if want("darkeye"):
            _log("Running darkeye ...")
            from modules.darkeye import DarkEyeLookup
            results["darkeye"] = await _invoke(DarkEyeLookup().search_email, target)

    elif scan_type == "phone":
        if want("hlr"):
            _log("Running hlr ...")
            from modules.hlr_lookup import HLRLookup
            hlr_obj = HLRLookup()
            hlr = await _invoke(hlr_obj.validate_phone, target)
            results["hlr"] = hlr
            owner = await _invoke(hlr_obj.reverse_lookup, hlr.get("formatted") or target)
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
                } if owner else None,
            }

    elif scan_type == "telegram":
        if want("telegram"):
            _log("Running telegram ...")
            from modules.telegram_lookup import TelegramLookup
            from config import TELEGRAM_BOT_TOKEN
            tg = TelegramLookup()
            tg_target = target.lstrip("@").replace("t.me/", "").replace("telegram.me/", "").strip()
            results["telegram"] = await _invoke(tg.run_lookup, tg_target, TELEGRAM_BOT_TOKEN or None)

    elif scan_type == "username":
        if want("blackbird"):
            _log("Running blackbird ...")
            from modules.blackbird import Blackbird
            bb = Blackbird(timeout=10, max_concurrent=25)
            outcome = await _invoke(bb.search, target)
            if isinstance(outcome, dict) and outcome.get("error"):
                results["blackbird"] = outcome
            else:
                results["blackbird"] = [
                    {"site": r.site, "url": r.url, "status": r.status, "response_time": r.response_time}
                    for r in bb.results
                ]

        if want("maigret"):
            _log("Running maigret ...")
            from modules.maigret_wrapper import MaigretWrapper
            results["maigret"] = await _invoke(MaigretWrapper().search, target)

        if want("hudsonrock"):
            _log("Running hudsonrock ...")
            from modules.hudsonrock import HudsonRockLookup
            results["hudsonrock"] = await _invoke(HudsonRockLookup().search_username, target)

    _log("Computing opsec score ...")
    from modules.opsec_score import score_from_results
    opsec = score_from_results(results)
    results["opsec_score"] = opsec

    _log("Building graph ...")
    from modules.graph_builder import build_graph
    graph = build_graph(target, scan_type, results)
    results["graph"] = graph

    return results


async def _invoke(func, *args, **kwargs) -> Any:
    from modules.diagnostics import clean_diagnostics, safe_reason

    try:
        if asyncio.iscoroutinefunction(func):
            result = await func(*args, **kwargs)
        else:
            loop = asyncio.get_running_loop()
            result = await loop.run_in_executor(None, lambda: func(*args, **kwargs))
        return clean_diagnostics(result)
    except Exception as exc:
        return {"error": safe_reason(exc)}


def _serialisable(results: Dict[str, Any]) -> Dict[str, Any]:
    skip = {"report_path"}
    out = {}
    for k, v in results.items():
        if k in skip:
            continue
        out[k] = v
    return out


def _output_graph(fmt_name: str, ext: str, to_func, target: str, results: Dict[str, Any], path: Optional[str] = None) -> None:
    import re
    xml = to_func(results.get("graph", {}))
    if path is None:
        results_dir = os.path.join(_PROJECT_ROOT, "results")
        os.makedirs(results_dir, exist_ok=True)
        safe_target = re.sub(r'[^a-zA-Z0-9._\-]', '_', target)[:80]
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(results_dir, f"graph_{safe_target}_{ts}.{ext}")
    with open(path, "w", encoding="utf-8") as f:
        f.write(xml)
    print(f"{fmt_name} export saved to {path}", file=sys.stderr)


def output_graphml(target: str, scan_type: str, results: Dict[str, Any], path: Optional[str] = None) -> None:
    from modules.graph_export import to_graphml
    _output_graph("GraphML", "graphml", to_graphml, target, results, path)


def output_gexf(target: str, scan_type: str, results: Dict[str, Any], path: Optional[str] = None) -> None:
    from modules.graph_export import to_gexf
    _output_graph("GEXF", "gexf", to_gexf, target, results, path)


def output_json(results: Dict[str, Any], path: Optional[str] = None) -> None:
    text = json.dumps(_serialisable(results), indent=2, default=str, ensure_ascii=False)
    if path:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"Results saved to {path}", file=sys.stderr)
    else:
        print(text)


def output_html(target: str, scan_type: str, results: Dict[str, Any], path: Optional[str] = None) -> None:
    from modules.report_generator import generate_html_report
    opsec = results.get("opsec_score")
    report_path = generate_html_report(target, scan_type, results, opsec, output_path=path)
    print(f"HTML report saved to {report_path}", file=sys.stderr)


def output_pdf(target: str, scan_type: str, results: Dict[str, Any], path: Optional[str] = None) -> None:
    from modules.report_generator import generate_pdf_report
    opsec = results.get("opsec_score")
    report_path = generate_pdf_report(target, scan_type, results, opsec, output_path=path)
    print(f"PDF report saved to {report_path}", file=sys.stderr)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="prism",
        description="PRISM OSINT Platform - Command Line Interface",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command")

    scan_p = sub.add_parser("scan", help="Run an OSINT scan against a target")
    scan_p.add_argument("target", help="Scan target (domain, IP, email, phone number, or username)")
    scan_p.add_argument(
        "--type", "-t",
        dest="scan_type",
        choices=["domain", "ip", "email", "phone", "username", "telegram"],
        default=None,
        help="Target type (auto-detected if omitted)",
    )
    scan_p.add_argument(
        "--modules", "-m",
        default=None,
        help="Comma-separated list of modules to run (default: all applicable)",
    )
    scan_p.add_argument("--json", dest="fmt_json", action="store_true", default=False, help="Output JSON (default)")
    scan_p.add_argument("--html", dest="fmt_html", action="store_true", default=False, help="Generate HTML report")
    scan_p.add_argument("--pdf", dest="fmt_pdf", action="store_true", default=False, help="Generate PDF report")
    scan_p.add_argument("--graphml", dest="fmt_graphml", action="store_true", default=False, help="Export graph as GraphML")
    scan_p.add_argument("--gexf", dest="fmt_gexf", action="store_true", default=False, help="Export graph as GEXF")
    scan_p.add_argument("--output", "-o", default=None, help="Output file path")
    scan_p.add_argument("--verbose", "-v", action="store_true", default=False, help="Print progress to stderr")
    scan_p.add_argument("--quiet", "-q", action="store_true", default=False, help="Print only the result (suppress banners and progress)")

    modules_p = sub.add_parser("modules", help="List the modules -m accepts and which API keys they need")
    modules_p.add_argument(
        "--type", "-t",
        dest="scan_type",
        choices=list(MODULES_BY_TARGET_TYPE),
        default=None,
        help="Only list modules for this target type",
    )
    modules_p.add_argument("--json", dest="fmt_json", action="store_true", default=False, help="Output JSON")

    history_p = sub.add_parser("history", help="List the 50 most recent stored scans, newest first")
    history_p.add_argument("--json", dest="fmt_json", action="store_true", default=False, help="Output JSON")

    show_p = sub.add_parser("show", help="Print one stored scan")
    show_p.add_argument("scan_id", help="ID of a stored scan, as listed by history")
    show_p.add_argument("--json", dest="fmt_json", action="store_true", default=False, help="Output JSON")

    watch_p = sub.add_parser("watchlist", help="Manage scheduled re-scans")
    watch_p.set_defaults(watch_parser=watch_p)
    watch_sub = watch_p.add_subparsers(dest="watch_command")

    watch_list = watch_sub.add_parser("list", help="List watchlist entries")
    watch_list.add_argument("--json", dest="fmt_json", action="store_true", default=False, help="Output JSON")

    watch_add = watch_sub.add_parser("add", help="Add a target to the watchlist")
    watch_add.add_argument("target", help="Target to re-scan on a schedule")
    watch_add.add_argument(
        "--type", "-t",
        dest="scan_type",
        choices=["domain", "ip", "email", "phone", "username", "telegram"],
        default=None,
        help="Target type (auto-detected if omitted)",
    )
    watch_add.add_argument("--modules", "-m", default=None, help="Comma-separated list of modules (default: all applicable)")
    watch_add.add_argument("--interval", type=float, default=24.0, help="Hours between runs (default: 24)")
    watch_add.add_argument("--webhook", default=None, help="Webhook URL to notify on changes")

    watch_rm = watch_sub.add_parser("rm", help="Remove a watchlist entry")
    watch_rm.add_argument("id", help="Watchlist entry id")

    watch_pause = watch_sub.add_parser("pause", help="Pause a watchlist entry")
    watch_pause.add_argument("id", help="Watchlist entry id")

    watch_resume = watch_sub.add_parser("resume", help="Resume a paused watchlist entry")
    watch_resume.add_argument("id", help="Watchlist entry id")

    return parser


def _fmt_ts(ts: Optional[float]) -> str:
    if not ts:
        return "-"
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


def run_modules(args: argparse.Namespace) -> int:
    listing = describe_modules(args.scan_type)
    if args.fmt_json:
        print(json.dumps(listing, indent=2))
        return 0
    for scan_type, rows in listing.items():
        print(scan_type)
        for row in rows:
            if "requires" in row:
                state = "found" if row["found"] else "binary not found, skipped at scan time"
                print(f"  {row['name']:<18} {'program: ' + row['requires']:<36} {state}")
                continue
            if not row["env"]:
                print(f"  {row['name']}")
                continue
            env = " / ".join(row["env"])
            if row["configured"]:
                state = "set"
            elif row["key"] == "required":
                state = "not set, skipped at scan time"
            else:
                state = "not set, runs with less data"
            print(f"  {row['name']:<18} {env:<36} {row['key']}, {state}")
    return 0


def _fmt_started(value: Any) -> str:
    if not value:
        return "-"
    try:
        return datetime.fromisoformat(str(value)).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return str(value)


def _cell(value: Any) -> str:
    return "".join(ch if ch.isprintable() else "?" for ch in str(value or ""))


def run_history(args: argparse.Namespace) -> int:
    from web import app as web_app

    scans = [
        {
            "scan_id": s.get("scan_id", ""),
            "target": s.get("target", ""),
            "scan_type": s.get("scan_type", ""),
            "status": s.get("status", ""),
            "started_at": s.get("started_at", ""),
        }
        for s in web_app._list_scans_from_disk()
    ]
    if args.fmt_json:
        print(json.dumps(scans, indent=2, default=str))
        return 0
    if not scans:
        print("No stored scans. Scans run from the dashboard or the API are kept in scan_data/.")
        return 0
    print(f"{'ID':<38} {'TARGET':<28} {'TYPE':<9} {'STATUS':<10} STARTED")
    for s in scans:
        print(
            f"{_cell(s['scan_id']):<38} {_cell(s['target'])[:27]:<28} {_cell(s['scan_type']):<9} "
            f"{_cell(s['status']):<10} {_cell(_fmt_started(s['started_at']))}"
        )
    return 0


def _shown_scan(scan: Dict[str, Any]) -> Dict[str, Any]:
    """A stored scan in the shape ``GET /api/scan/{id}`` returns: no owner, graph or report path."""
    from modules.diagnostics import clean_diagnostics

    record = {key: value for key, value in scan.items() if key not in ("results", "owner")}
    if scan.get("results"):
        record["results"] = {
            key: value for key, value in scan["results"].items() if key not in ("graph", "report_path")
        }
    return clean_diagnostics(record)


def run_show(args: argparse.Namespace) -> int:
    from web import app as web_app

    scan = web_app._read_stored_scan(args.scan_id, reconcile=False)
    if scan is None:
        print(f"No stored scan with ID {_cell(args.scan_id)}. Run `cli.py history` to list them.", file=sys.stderr)
        return 1
    record = _shown_scan(scan)
    if args.fmt_json:
        print(json.dumps(record, indent=2, default=str))
        return 0
    for label, key in (("ID", "scan_id"), ("Target", "target"), ("Type", "scan_type"), ("Status", "status")):
        print(f"{label + ':':<11}{_cell(record.get(key)) or '-'}")
    print(f"{'Started:':<11}{_cell(_fmt_started(record.get('started_at')))}")
    print(f"{'Completed:':<11}{_cell(_fmt_started(record.get('completed_at')))}")
    if record.get("error"):
        print(f"{'Error:':<11}{_cell(record['error'])}")
    results = record.get("results") or {}
    if not results:
        print("\nNo results stored.")
    for name, value in results.items():
        print(f"\n[{_cell(name)}]")
        print(json.dumps(value, indent=2, default=str))
    return 0


def run_watchlist(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    from web import watchlist as wl

    command = getattr(args, "watch_command", None)
    if command is None:
        args.watch_parser.print_help()
        return 1

    if command == "list":
        entries = wl.list_watchlists(wl.ANONYMOUS)
        if getattr(args, "fmt_json", False):
            print(json.dumps(entries, indent=2, default=str))
            return 0
        if not entries:
            print("No watchlist entries. Add one with: prism watchlist add <target>")
            return 0
        print(f"{'ID':<38} {'TARGET':<28} {'TYPE':<9} {'EVERY':<7} {'STATUS':<10} NEXT RUN")
        for e in entries:
            status = "paused" if e.get("paused") else (e.get("last_status") or "pending")
            interval = f"{e.get('interval_hours', 0):g}h"
            print(
                f"{e['id']:<38} {e['target'][:27]:<28} {e['scan_type']:<9} "
                f"{interval:<7} {status:<10} {_fmt_ts(e.get('next_run'))}"
            )
        return 0

    if command == "add":
        target, scan_type = _parse_target(args, parser)
        modules = [m.strip() for m in args.modules.split(",") if m.strip()] if args.modules else None
        interval = max(1.0, min(float(args.interval), 24 * 30))
        entry = wl.create_watchlist(wl.ANONYMOUS, target, scan_type, modules, interval, args.webhook)
        print(f"Watching {entry['target']} ({entry['scan_type']}) every {interval:g}h")
        print(f"id: {entry['id']}")
        return 0

    if command == "rm":
        if wl.delete_watchlist(args.id, wl.ANONYMOUS):
            print(f"Removed {args.id}")
            return 0
        print(f"No watchlist entry with id {args.id}", file=sys.stderr)
        return 1

    if command in ("pause", "resume"):
        entry = wl.set_paused(args.id, wl.ANONYMOUS, command == "pause")
        if entry is None:
            print(f"No watchlist entry with id {args.id}", file=sys.stderr)
            return 1
        print(f"{'Paused' if entry['paused'] else 'Resumed'} {entry['target']}")
        return 0

    args.watch_parser.print_help()
    return 1


def main(argv: Optional[List[str]] = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command is None:
        parser.print_help()
        sys.exit(1)

    if args.command == "modules":
        sys.exit(run_modules(args))

    if args.command == "history":
        try:
            sys.exit(run_history(args))
        except OSError:
            parser.exit(1, "Scan history is unavailable. Check directory access.\n")

    if args.command == "show":
        sys.exit(run_show(args))

    if args.command == "watchlist":
        try:
            sys.exit(run_watchlist(args, parser))
        except OSError:
            parser.exit(1, "Watchlist storage is unavailable. Check directory access and free space.\n")

    if args.command == "scan":
        target, scan_type = _parse_target(args, parser)
        modules = [m.strip() for m in args.modules.split(",") if m.strip()] if args.modules else None

        if modules:
            all_known = set(ALL_MODULES)
            unknown = [m for m in modules if m not in all_known]
            if unknown:
                valid_for_type = MODULES_BY_TARGET_TYPE.get(scan_type, ())
                print(
                    f"Unknown module(s): {', '.join(unknown)}\n"
                    f"Valid modules for {scan_type}: {', '.join(valid_for_type)}",
                    file=sys.stderr,
                )
                sys.exit(2)

            valid_for_type = set(MODULES_BY_TARGET_TYPE.get(scan_type, ()))
            inapplicable = [m for m in modules if m not in valid_for_type]
            if inapplicable:
                print(
                    f"Warning: module(s) {', '.join(inapplicable)} do not apply to target type '{scan_type}'",
                    file=sys.stderr,
                )

        verbose = args.verbose and not args.quiet

        if verbose:
            print(f"Target : {target}", file=sys.stderr)
            print(f"Type   : {scan_type}", file=sys.stderr)
            if modules:
                print(f"Modules: {', '.join(modules)}", file=sys.stderr)
            print(file=sys.stderr)

        try:
            results = asyncio.run(run_scan(target, scan_type, modules, verbose=verbose))
        except KeyboardInterrupt:
            print("\nScan interrupted.", file=sys.stderr)
            sys.exit(1)
        except Exception as exc:
            print(f"Error: {exc}", file=sys.stderr)
            sys.exit(1)

        output_path = args.output
        formats_requested = sum([args.fmt_html, args.fmt_pdf, args.fmt_graphml, args.fmt_gexf, args.fmt_json])

        def get_out_path(ext: str) -> Optional[str]:
            if not output_path or formats_requested <= 1:
                return output_path
            base, _ = os.path.splitext(output_path)
            return f"{base}.{ext}"

        if args.fmt_graphml:
            output_graphml(target, scan_type, results, path=get_out_path("graphml"))
        if args.fmt_gexf:
            output_gexf(target, scan_type, results, path=get_out_path("gexf"))

        if args.fmt_html:
            output_html(target, scan_type, results, path=get_out_path("html"))
        if args.fmt_pdf:
            output_pdf(target, scan_type, results, path=get_out_path("pdf"))
        if args.fmt_json or not formats_requested:
            output_json(results, path=get_out_path("json"))

        if not args.quiet:
            print(
                "\n⭐ Found PRISM useful? Star it: "
                "https://github.com/NovaCode37/Prism-platform",
                file=sys.stderr,
            )
        sys.exit(0)


if __name__ == "__main__":
    main()
