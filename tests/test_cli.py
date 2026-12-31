import os
import glob
from unittest.mock import patch, AsyncMock
import pytest
import sys

import cli


def test_modules_constants():
    assert len(cli.MODULES_BY_TARGET_TYPE) == 6
    assert "domain" in cli.MODULES_BY_TARGET_TYPE
    assert "ip" in cli.MODULES_BY_TARGET_TYPE
    assert "email" in cli.MODULES_BY_TARGET_TYPE
    assert "whois" in cli.MODULES_BY_TARGET_TYPE["domain"]
    assert "whois" not in cli.MODULES_BY_TARGET_TYPE["email"]
    assert "whos" not in cli.ALL_MODULES

    # Check ALL_MODULES contains every module from MODULES_BY_TARGET_TYPE
    flattened = [m for mods in cli.MODULES_BY_TARGET_TYPE.values() for m in mods]
    assert set(cli.ALL_MODULES) == set(flattened)
    assert len(cli.ALL_MODULES) == len(set(flattened))


def test_scan_unknown_module_exits_2(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["scan", "example.com", "-m", "whos"])

    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert "whos" in captured.err
    assert "Unknown module(s): whos" in captured.err
    assert "Valid modules for domain:" in captured.err
    assert "whois" in captured.err


def test_scan_multiple_unknown_modules_exits_2(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["scan", "example.com", "-m", "whos,badmod"])

    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert "whos" in captured.err
    assert "badmod" in captured.err
    assert "Unknown module(s): whos, badmod" in captured.err


def test_scan_valid_module_succeeds(monkeypatch):
    called = {}

    async def fake_run_scan(target, scan_type, modules, verbose=False):
        called.update(target=target, scan_type=scan_type, modules=modules)
        return {"opsec_score": {"score": 100}}

    monkeypatch.setattr(cli, "run_scan", fake_run_scan)
    monkeypatch.setattr(cli, "output_json", lambda results, path=None: None)

    with pytest.raises(SystemExit) as exc:
        cli.main(["scan", "example.com", "-m", "whois", "--quiet"])

    assert exc.value.code == 0
    assert called["modules"] == ["whois"]
    assert called["scan_type"] == "domain"


def test_scan_inapplicable_module_emits_warning(monkeypatch, capsys):
    called = {}

    async def fake_run_scan(target, scan_type, modules, verbose=False):
        called.update(target=target, scan_type=scan_type, modules=modules)
        return {"opsec_score": {"score": 100}}

    monkeypatch.setattr(cli, "run_scan", fake_run_scan)
    monkeypatch.setattr(cli, "output_json", lambda results, path=None: None)

    with pytest.raises(SystemExit) as exc:
        cli.main(["scan", "user@example.com", "-m", "whois,smtp", "--quiet"])

    assert exc.value.code == 0
    assert called["modules"] == ["whois", "smtp"]
    assert called["scan_type"] == "email"

    captured = capsys.readouterr()
    assert "Warning: module(s) whois do not apply to target type 'email'" in captured.err


def test_run_scan_respects_applicable_modules(monkeypatch):
    import asyncio
    whois_called = []

    class FakeWhois:
        def lookup(self, target):
            whois_called.append(target)
            return {"registrar": "test"}

    monkeypatch.setattr("modules.extra_tools.WhoisLookup", FakeWhois)
    monkeypatch.setattr("modules.opsec_score.score_from_results", lambda res: {"score": 100})
    monkeypatch.setattr("modules.graph_builder.build_graph", lambda t, st, res: {})

    # whois passed to email target should NOT invoke WhoisLookup
    results = asyncio.run(cli.run_scan("user@example.com", "email", modules=["whois"]))
    assert "whois" not in results
    assert whois_called == []


@patch("cli.run_scan", new_callable=AsyncMock)
def test_cli_graphml_export(mock_run_scan, tmp_path):
    mock_run_scan.return_value = {
        "graph": {
            "nodes": [{"id": "1", "label": "example.com", "type": "domain", "color": "#a29bfe"}],
            "edges": []
        }
    }
    
    out_file = tmp_path / "out.graphml"
    
    with pytest.raises(SystemExit) as e:
        cli.main(["scan", "example.com", "--graphml", "-o", str(out_file), "--quiet"])
    
    assert e.value.code == 0
    assert out_file.exists()
    
    content = out_file.read_text(encoding="utf-8")
    assert "<graphml" in content
    assert "example.com" in content


@patch("cli.run_scan", new_callable=AsyncMock)
def test_cli_gexf_export(mock_run_scan, tmp_path):
    mock_run_scan.return_value = {
        "graph": {
            "nodes": [{"id": "1", "label": "example.com", "type": "domain", "color": "#a29bfe"}],
            "edges": []
        }
    }
    
    out_file = tmp_path / "out.gexf"
    
    with pytest.raises(SystemExit) as e:
        cli.main(["scan", "example.com", "--gexf", "-o", str(out_file), "--quiet"])
    
    assert e.value.code == 0
    assert out_file.exists()
    
    content = out_file.read_text(encoding="utf-8")
    assert "<gexf" in content
    assert "example.com" in content


@patch("cli.run_scan", new_callable=AsyncMock)
def test_cli_multiple_exports_overwrite_prevention(mock_run_scan, tmp_path):
    mock_run_scan.return_value = {
        "graph": {
            "nodes": [{"id": "1", "label": "example.com", "type": "domain", "color": "#a29bfe"}],
            "edges": []
        }
    }
    
    out_file = tmp_path / "out.json" # user specifies generic out file
    
    with pytest.raises(SystemExit) as e:
        cli.main(["scan", "example.com", "--graphml", "--gexf", "--html", "-o", str(out_file), "--quiet"])
    
    assert e.value.code == 0
    assert (tmp_path / "out.graphml").exists()
    assert (tmp_path / "out.gexf").exists()
    assert (tmp_path / "out.html").exists()


def _want_names():
    import ast
    import inspect
    import textwrap

    tree = ast.parse(textwrap.dedent(inspect.getsource(cli.run_scan)))
    return {
        node.args[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "want"
        and node.args
        and isinstance(node.args[0], ast.Constant)
    }


def test_every_module_run_scan_can_run_is_listed():
    names = _want_names()
    assert names, "found no want(...) calls in run_scan"
    assert names - set(cli.ALL_MODULES) == set()


def test_listing_has_nothing_run_scan_cannot_run():
    assert set(cli.ALL_MODULES) - _want_names() == set()


def test_key_tables_only_name_known_modules():
    assert set(cli.REQUIRED_ENV) <= set(cli.ALL_MODULES)
    assert set(cli.OPTIONAL_ENV) <= set(cli.ALL_MODULES)
    assert not set(cli.REQUIRED_ENV) & set(cli.OPTIONAL_ENV)


def _clear_key_env(monkeypatch):
    for env in list(cli.REQUIRED_ENV.values()) + list(cli.OPTIONAL_ENV.values()):
        for name in env:
            monkeypatch.delenv(name, raising=False)


def test_modules_lists_every_type(monkeypatch, capsys):
    _clear_key_env(monkeypatch)

    with pytest.raises(SystemExit) as exc:
        cli.main(["modules"])

    assert exc.value.code == 0
    out = capsys.readouterr().out
    for scan_type, mods in cli.MODULES_BY_TARGET_TYPE.items():
        assert f"\n{scan_type}\n" in f"\n{out}"
        for name in mods:
            assert f"  {name}" in out
    assert "VIRUSTOTAL_API_KEY" in out
    assert "required, not set, skipped at scan time" in out


def test_modules_type_filter(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["modules", "--type", "email"])

    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert out.startswith("email\n")
    assert "whois" not in out


def test_modules_json_matches_constants(monkeypatch, capsys):
    import json

    _clear_key_env(monkeypatch)
    monkeypatch.setenv("VIRUSTOTAL_API_KEY", "x")

    with pytest.raises(SystemExit) as exc:
        cli.main(["modules", "--json"])

    assert exc.value.code == 0
    data = json.loads(capsys.readouterr().out)
    assert list(data) == list(cli.MODULES_BY_TARGET_TYPE)
    for scan_type, mods in cli.MODULES_BY_TARGET_TYPE.items():
        assert [row["name"] for row in data[scan_type]] == list(mods)

    by_name = {row["name"]: row for row in data["domain"]}
    assert by_name["whois"] == {"name": "whois", "env": [], "key": None, "configured": None}
    assert by_name["virustotal"]["key"] == "required"
    assert by_name["virustotal"]["configured"] is True
    assert by_name["censys"]["configured"] is False
    assert by_name["shodan"]["key"] == "optional"


def test_modules_alias_key_counts_as_configured(monkeypatch):
    _clear_key_env(monkeypatch)
    monkeypatch.setenv("CENSYS_API_KEY", "x")

    rows = {row["name"]: row for row in cli.describe_modules("ip")["ip"]}

    assert rows["censys"]["configured"] is True


def test_modules_enabled_flag_needs_a_truthy_value(monkeypatch):
    _clear_key_env(monkeypatch)
    monkeypatch.setenv("HUDSONROCK_ENABLED", "false")

    rows = {row["name"]: row for row in cli.describe_modules("email")["email"]}

    assert rows["hudsonrock"]["configured"] is False

def _no_maigret(monkeypatch):
    monkeypatch.delenv("MAIGRET_BIN", raising=False)
    monkeypatch.setattr(cli.shutil, "which", lambda name: None)


def test_modules_reports_a_missing_maigret(monkeypatch, capsys):
    _no_maigret(monkeypatch)

    with pytest.raises(SystemExit) as exc:
        cli.main(["modules", "--type", "username"])

    assert exc.value.code == 0
    lines = {line.split()[0]: line for line in capsys.readouterr().out.splitlines()[1:]}
    assert "program: maigret" in lines["maigret"]
    assert lines["maigret"].endswith("binary not found, skipped at scan time")
    assert lines["blackbird"].strip() == "blackbird"


def test_modules_json_carries_the_maigret_binary(monkeypatch, capsys):
    import json

    _no_maigret(monkeypatch)

    with pytest.raises(SystemExit) as exc:
        cli.main(["modules", "--type", "username", "--json"])

    assert exc.value.code == 0
    rows = {row["name"]: row for row in json.loads(capsys.readouterr().out)["username"]}
    assert rows["maigret"]["requires"] == "maigret"
    assert rows["maigret"]["found"] is False
    assert "requires" not in rows["blackbird"]


def test_modules_finds_maigret_on_path(monkeypatch):
    monkeypatch.delenv("MAIGRET_BIN", raising=False)
    monkeypatch.setattr(cli.shutil, "which", lambda name: "/usr/bin/maigret" if name == "maigret" else None)

    rows = {row["name"]: row for row in cli.describe_modules("username")["username"]}

    assert rows["maigret"]["found"] is True


def test_modules_finds_maigret_through_maigret_bin(monkeypatch, tmp_path):
    binary = tmp_path / "maigret"
    binary.write_text("")
    _no_maigret(monkeypatch)
    monkeypatch.setenv("MAIGRET_BIN", str(binary))

    rows = {row["name"]: row for row in cli.describe_modules("username")["username"]}

    assert rows["maigret"]["found"] is True


def _store_scans(monkeypatch, tmp_path, scans):
    import json
    import web.app as web_app

    monkeypatch.setattr(web_app, "_SCANS_DIR", str(tmp_path))
    for scan in scans:
        (tmp_path / f"{scan['scan_id']}.json").write_text(json.dumps(scan), encoding="utf-8")


def _stored_scan(scan_id, target, scan_type, started_at, **extra):
    scan = {
        "scan_id": scan_id,
        "target": target,
        "scan_type": scan_type,
        "status": "completed",
        "owner": "anonymous",
        "started_at": started_at,
        "progress": [],
        "results": {"opsec_score": {"score": 80}},
    }
    scan.update(extra)
    return scan


def _run_history(capsys, *flags):
    with pytest.raises(SystemExit) as exc:
        cli.main(["history", *flags])
    return exc.value.code, capsys.readouterr()


def test_history_lists_stored_scans_newest_first(monkeypatch, tmp_path, capsys):
    _store_scans(monkeypatch, tmp_path, [
        _stored_scan("11111111-1111-4111-8111-111111111111", "example.com", "domain", "2026-06-01T09:30:00"),
        _stored_scan("33333333-3333-4333-8333-333333333333", "8.8.8.8", "ip", "2026-06-03T18:05:00"),
        _stored_scan("22222222-2222-4222-8222-222222222222", "user@example.com", "email", "2026-06-02T12:00:00"),
    ])

    code, captured = _run_history(capsys)

    assert code == 0
    lines = captured.out.splitlines()
    assert lines[0].split() == ["ID", "TARGET", "TYPE", "STATUS", "STARTED"]
    assert [line.split() for line in lines[1:]] == [
        ["33333333-3333-4333-8333-333333333333", "8.8.8.8", "ip", "completed", "2026-06-03", "18:05"],
        ["22222222-2222-4222-8222-222222222222", "user@example.com", "email", "completed", "2026-06-02", "12:00"],
        ["11111111-1111-4111-8111-111111111111", "example.com", "domain", "completed", "2026-06-01", "09:30"],
    ]


def test_history_json_is_the_only_thing_on_stdout(monkeypatch, tmp_path, capsys):
    import json

    _store_scans(monkeypatch, tmp_path, [
        _stored_scan("11111111-1111-4111-8111-111111111111", "example.com", "domain", "2026-06-01T09:30:00"),
        _stored_scan("22222222-2222-4222-8222-222222222222", "johndoe", "username", "2026-06-02T12:00:00"),
    ])

    code, captured = _run_history(capsys, "--json")

    assert code == 0
    assert captured.err == ""
    assert json.loads(captured.out) == [
        {
            "scan_id": "22222222-2222-4222-8222-222222222222",
            "target": "johndoe",
            "scan_type": "username",
            "status": "completed",
            "started_at": "2026-06-02T12:00:00",
        },
        {
            "scan_id": "11111111-1111-4111-8111-111111111111",
            "target": "example.com",
            "scan_type": "domain",
            "status": "completed",
            "started_at": "2026-06-01T09:30:00",
        },
    ]


def test_history_without_scans_says_so(monkeypatch, tmp_path, capsys):
    _store_scans(monkeypatch, tmp_path, [])

    code, captured = _run_history(capsys)

    assert code == 0
    assert captured.out.startswith("No stored scans.")
    assert "TARGET" not in captured.out


def test_history_json_without_scans_is_an_empty_list(monkeypatch, tmp_path, capsys):
    import json

    _store_scans(monkeypatch, tmp_path, [])

    code, captured = _run_history(capsys, "--json")

    assert code == 0
    assert json.loads(captured.out) == []


def test_history_handles_a_missing_scan_directory(monkeypatch, tmp_path, capsys):
    import web.app as web_app

    monkeypatch.setattr(web_app, "_SCANS_DIR", str(tmp_path / "missing"))

    code, captured = _run_history(capsys)

    assert code == 0
    assert captured.out.startswith("No stored scans.")


def test_history_skips_files_that_are_not_stored_scans(monkeypatch, tmp_path, capsys):
    _store_scans(monkeypatch, tmp_path, [
        _stored_scan("11111111-1111-4111-8111-111111111111", "example.com", "domain", "2026-06-01T09:30:00"),
    ])
    (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")
    (tmp_path / ".probe").write_text("", encoding="utf-8")

    code, captured = _run_history(capsys)

    assert code == 0
    rows = captured.out.splitlines()[1:]
    assert len(rows) == 1
    assert rows[0].startswith("11111111-1111-4111-8111-111111111111")


def test_history_shows_scans_of_every_owner_and_state(monkeypatch, tmp_path, capsys):
    _store_scans(monkeypatch, tmp_path, [
        _stored_scan("11111111-1111-4111-8111-111111111111", "example.com", "domain", "2026-06-01T09:30:00"),
        _stored_scan(
            "22222222-2222-4222-8222-222222222222", "8.8.8.8", "ip", "2026-06-02T12:00:00",
            owner="key:abc123", status="running", results=None,
        ),
        _stored_scan(
            "33333333-3333-4333-8333-333333333333", "johndoe", "username", "2026-06-03T12:00:00",
            status="error",
        ),
    ])

    code, captured = _run_history(capsys)

    assert code == 0
    statuses = {line.split()[0]: line.split()[3] for line in captured.out.splitlines()[1:]}
    assert statuses == {
        "33333333-3333-4333-8333-333333333333": "error",
        "22222222-2222-4222-8222-222222222222": "running",
        "11111111-1111-4111-8111-111111111111": "completed",
    }


def test_history_keeps_long_targets_whole_in_json_only(monkeypatch, tmp_path, capsys):
    import json

    long_target = "a-very-long-subdomain-name.of-some-organisation.example.com"
    _store_scans(monkeypatch, tmp_path, [
        _stored_scan("11111111-1111-4111-8111-111111111111", long_target, "domain", "2026-06-01T09:30:00"),
    ])

    _, table = _run_history(capsys)
    _, as_json = _run_history(capsys, "--json")

    assert table.out.splitlines()[1].split() == [
        "11111111-1111-4111-8111-111111111111", long_target[:27], "domain", "completed", "2026-06-01", "09:30",
    ]
    assert json.loads(as_json.out)[0]["target"] == long_target


def test_history_prints_a_dash_for_a_missing_start_time(monkeypatch, tmp_path, capsys):
    scan = _stored_scan("11111111-1111-4111-8111-111111111111", "example.com", "domain", "2026-06-01T09:30:00")
    del scan["started_at"]
    _store_scans(monkeypatch, tmp_path, [scan])

    code, captured = _run_history(capsys)

    assert code == 0
    assert captured.out.splitlines()[1].split()[-1] == "-"


def test_history_reads_a_scan_the_web_app_stored(monkeypatch, tmp_path, capsys):
    import web.app as web_app

    monkeypatch.setattr(web_app, "_SCANS_DIR", str(tmp_path))
    web_app._save_scan("11111111-1111-4111-8111-111111111111", {
        "scan_id": "11111111-1111-4111-8111-111111111111",
        "target": "example.com",
        "scan_type": "domain",
        "status": "running",
        "started_at": "2026-06-01T09:30:00.123456",
        "owner": "anonymous",
        "results": None,
        "progress": [],
    })

    code, captured = _run_history(capsys)

    assert code == 0
    assert captured.out.splitlines()[1].split() == [
        "11111111-1111-4111-8111-111111111111", "example.com", "domain", "running", "2026-06-01", "09:30",
    ]


def test_history_table_keeps_control_characters_off_the_terminal(monkeypatch, tmp_path, capsys):
    _store_scans(monkeypatch, tmp_path, [
        _stored_scan(
            "11111111-1111-4111-8111-111111111111", "evil\n\x1b[31mname", "username", "2026-06-01T09:30:00",
            status=None,
        ),
    ])

    code, captured = _run_history(capsys)

    assert code == 0
    lines = captured.out.splitlines()
    assert len(lines) == 2
    assert "\x1b" not in captured.out
    assert lines[1].split() == [
        "11111111-1111-4111-8111-111111111111", "evil??[31mname", "username", "2026-06-01", "09:30",
    ]


def test_history_json_is_ascii_safe_for_any_console(monkeypatch, tmp_path, capsys):
    import json

    _store_scans(monkeypatch, tmp_path, [
        _stored_scan("11111111-1111-4111-8111-111111111111", "пример.рф", "domain", "2026-06-01T09:30:00"),
    ])

    code, captured = _run_history(capsys, "--json")

    assert code == 0
    assert captured.out.isascii()
    assert json.loads(captured.out)[0]["target"] == "пример.рф"


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        (["--json", "--html"], ["json", "html"]),
        (["--json", "--pdf"], ["json", "pdf"]),
        (["--html", "--pdf"], ["html", "pdf"]),
    ],
)
def test_cli_writes_every_requested_format(monkeypatch, flags, expected):
    written = []

    async def fake_run_scan(target, scan_type, modules, verbose=False):
        return {}

    monkeypatch.setattr(cli, "run_scan", fake_run_scan)
    monkeypatch.setattr(cli, "output_json", lambda results, path=None: written.append(("json", path)))
    monkeypatch.setattr(cli, "output_html", lambda t, st, r, path=None: written.append(("html", path)))
    monkeypatch.setattr(cli, "output_pdf", lambda t, st, r, path=None: written.append(("pdf", path)))

    with pytest.raises(SystemExit) as exc:
        cli.main(["scan", "example.com", *flags, "-o", "report", "--quiet"])

    assert exc.value.code == 0
    assert sorted(written) == sorted((fmt, f"report.{fmt}") for fmt in expected)


def _run_show(capsys, *args):
    with pytest.raises(SystemExit) as exc:
        cli.main(["show", *args])
    return exc.value.code, capsys.readouterr()


_SHOW_ID = "11111111-1111-4111-8111-111111111111"


def test_show_prints_one_stored_scan_and_its_module_results(monkeypatch, tmp_path, capsys):
    _store_scans(monkeypatch, tmp_path, [
        _stored_scan(
            _SHOW_ID, "example.com", "domain", "2026-06-01T09:30:00",
            completed_at="2026-06-01T09:31:15",
            results={"whois": {"registrar": "Example Registrar"}, "opsec_score": {"score": 80}},
        ),
        _stored_scan("22222222-2222-4222-8222-222222222222", "8.8.8.8", "ip", "2026-06-02T12:00:00"),
    ])

    code, captured = _run_show(capsys, _SHOW_ID)

    assert code == 0
    assert captured.err == ""
    head = [line.split(None, 1) for line in captured.out.splitlines()[:6]]
    assert head == [
        ["ID:", _SHOW_ID],
        ["Target:", "example.com"],
        ["Type:", "domain"],
        ["Status:", "completed"],
        ["Started:", "2026-06-01 09:30"],
        ["Completed:", "2026-06-01 09:31"],
    ]
    assert "[whois]" in captured.out
    assert '"registrar": "Example Registrar"' in captured.out
    assert "8.8.8.8" not in captured.out


def test_show_json_matches_the_api_shape_and_is_alone_on_stdout(monkeypatch, tmp_path, capsys):
    import json

    _store_scans(monkeypatch, tmp_path, [
        _stored_scan(
            _SHOW_ID, "example.com", "domain", "2026-06-01T09:30:00",
            results={
                "whois": {"registrar": "Example Registrar"},
                "graph": {"nodes": [], "edges": []},
                "report_path": "/tmp/report.html",
            },
        ),
    ])

    code, captured = _run_show(capsys, _SHOW_ID, "--json")

    assert code == 0
    assert captured.err == ""
    assert json.loads(captured.out) == {
        "scan_id": _SHOW_ID,
        "target": "example.com",
        "scan_type": "domain",
        "status": "completed",
        "started_at": "2026-06-01T09:30:00",
        "progress": [],
        "results": {"whois": {"registrar": "Example Registrar"}},
    }


@pytest.mark.parametrize("scan_id", ["99999999-9999-4999-8999-999999999999", "../etc/passwd", "bad id"])
def test_show_refuses_an_unknown_or_invalid_id(monkeypatch, tmp_path, capsys, scan_id):
    _store_scans(monkeypatch, tmp_path, [
        _stored_scan(_SHOW_ID, "example.com", "domain", "2026-06-01T09:30:00"),
    ])

    code, captured = _run_show(capsys, scan_id)

    assert code == 1
    assert captured.out == ""
    assert captured.err.startswith("No stored scan with ID")


def test_show_reads_a_running_scan_as_stored(monkeypatch, tmp_path, capsys):
    _store_scans(monkeypatch, tmp_path, [
        _stored_scan(_SHOW_ID, "example.com", "domain", "2026-06-01T09:30:00", status="running", results=None),
    ])

    code, captured = _run_show(capsys, _SHOW_ID)

    assert code == 0
    assert "Status:    running" in captured.out
    assert captured.out.rstrip().endswith("No results stored.")


def test_show_keeps_control_characters_off_the_terminal(monkeypatch, tmp_path, capsys):
    _store_scans(monkeypatch, tmp_path, [
        _stored_scan(_SHOW_ID, "evil\n\x1b[31mname", "username", "2026-06-01T09:30:00"),
    ])

    code, captured = _run_show(capsys, _SHOW_ID)

    assert code == 0
    assert "\x1b" not in captured.out
    assert "Target:    evil??[31mname" in captured.out
