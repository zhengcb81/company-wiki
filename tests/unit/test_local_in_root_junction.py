"""Native Windows local-discovery scope and loop controls."""

from dataclasses import replace
import os
from pathlib import Path
import subprocess

import pytest

from company_wiki.source_catalog.local_reconcile import prepare_local_source
from company_wiki.source_catalog.source_group_scope import SourceRegistrationScope
from unit.test_local_source_boundaries import NAME, TITLE, cn_lake, cn_request, original_with_text


pytestmark = [
    pytest.mark.windows_native,
    pytest.mark.skipif(os.name != "nt", reason="requires native Windows directory junction"),
]


def _junction(alias: Path, target: Path) -> None:
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    fixture_environment = {
        **os.environ,
        "CWP_TEST_JUNCTION_ALIAS": os.fspath(alias),
        "CWP_TEST_JUNCTION_TARGET": os.fspath(target),
    }
    subprocess.run(
        [
            os.fspath(shell), "-NoProfile", "-NonInteractive", "-Command",
            "New-Item -ItemType Junction -Path $env:CWP_TEST_JUNCTION_ALIAS "
            "-Target $env:CWP_TEST_JUNCTION_TARGET | Out-Null",
        ],
        env=fixture_environment,
        creationflags=subprocess.CREATE_NO_WINDOW,
        check=True,
        capture_output=True,
        timeout=15,
    )


@pytest.mark.parametrize("layout", ["inside", "inside-cycle", "outside"])
def test_exact_discovery_uses_only_in_root_real_junctions(tmp_path, monkeypatch, layout):
    cat, root = cn_lake(tmp_path)
    try:
        company = root / NAME
        company.mkdir()
        target = tmp_path / "external-holder" if layout == "outside" else company / "local-holder"
        target.mkdir()
        raw = company / "raw"
        original = original_with_text(NAME + "\n" + TITLE + "\n\u8bc1\u5238\u4ee3\u7801\uff1a600999")
        file = target / "snapshot.pdf"
        file.write_bytes(original.data)
        _junction(raw, target)
        if layout == "inside-cycle":
            _junction(target / "back-to-issuer", company)
        assert raw.resolve(strict=True) == target.resolve(strict=True)

        raw_open = Path.open

        def guard(path, *args, **kwargs):
            if layout == "outside":
                assert path.resolve() != file, "an escaped alias must not open original bytes"
            return raw_open(path, *args, **kwargs)

        monkeypatch.setattr(Path, "open", guard)
        result = prepare_local_source(cat, replace(cn_request(), mode="exact"))
        assert result["download_events"] == 0
        if layout == "outside":
            assert result["status"] == "not_found" and result["source_ref"] is None
            assert cat.reader.fetchone("SELECT COUNT(*) FROM documents")[0] == 0
            assert SourceRegistrationScope.all_company_paths(root, NAME) == []
        else:
            assert result["status"] == "ready", result
            assert result["source_ref"]["content_sha256"] == original.ref.content_sha256
            assert cat.reader.fetchone("SELECT COUNT(*) FROM documents")[0] == 1
            assert SourceRegistrationScope.all_company_paths(root, NAME) == [raw / "snapshot.pdf"]
    finally:
        cat.close()
