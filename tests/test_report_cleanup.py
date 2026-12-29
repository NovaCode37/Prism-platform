import asyncio
from pathlib import Path

import pytest

from web import app


@pytest.mark.parametrize("invalid", ["nested/path", "not a scan", "nested\\path"])
def test_report_storage_accepts_only_simple_ids(invalid):
    with pytest.raises(ValueError, match="Invalid scan ID"):
        app._scan_path(invalid)


def test_finish_does_not_render_a_report(monkeypatch, tmp_path):
    monkeypatch.setattr(app, "_SCANS_DIR", str(tmp_path))
    monkeypatch.setitem(app._scans, "offline", {"status": "running"})
    monkeypatch.setattr(app, "generate_html_report", lambda *a, **k: pytest.fail("unexpected report"))
    asyncio.run(app._execute_scan("offline", "example.test", "domain", ["offline_fixture"]))
    stored = app._scans["offline"]
    assert stored["status"] == "completed"
    assert "report_path" not in stored["results"]


@pytest.mark.parametrize("ext", ["html", "pdf"])
@pytest.mark.parametrize("fail", [False, True])
def test_download_removes_even_partial_files(monkeypatch, tmp_path, ext, fail):
    paths = []
    scan = {"target": "example.test", "scan_type": "domain", "results": {"sample": True}}
    exported = tmp_path / "report_example.test.html"
    exported.write_bytes(b"explicit CLI export")

    def generate(*args, output_path, lang):
        assert lang == "de"
        path = Path(output_path)
        paths.append(path)
        path.write_bytes(b"rendered")
        if fail:
            raise RuntimeError("partial report")
        return str(path)

    monkeypatch.setattr(app, f"generate_{ext}_report", generate)
    if fail:
        with pytest.raises(RuntimeError, match="partial report"):
            app._render_download(scan, "de", ext)
    else:
        response = app._render_download(scan, "de", ext)
        assert response.body == b"rendered"
        assert response.headers["content-disposition"].endswith(f'.{ext}"')
        assert response.headers["cache-control"] == "no-store"
    assert not paths[0].parent.exists()
    assert exported.read_bytes() == b"explicit CLI export"
    assert "report_path" not in scan["results"]
