"""Fresh-process probe of reader substitution through RF's public commands."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

CWP = Path(os.environ["CWP_V2_CODE_ROOT"])
for directory in [CWP / "src", CWP / "tests", CWP / "integration/revenue_forecast"]:
    sys.path.insert(0, str(directory))

from e2e_support.rf_public_cli import run_rf  # noqa: E402
from support.narrative_transport_fixture import published_fixture  # noqa: E402


def _reader_bridge(path, entry, journal):
    path.write_text(
        "from pathlib import Path\n"
        f"from company_wiki.app.cli import {entry} as main\n"
        f"with Path({str(journal)!r}).open('a', encoding='utf-8') as calls:\n"
        f"    calls.write({path.stem + chr(10)!r})\n"
        "raise SystemExit(main())\n",
        encoding="utf-8",
    )
    return json.dumps([sys.executable, "-B", str(path)])


def _filing_peer(root, source_ref, identity):
    scripts = root / "scripts"
    scripts.mkdir(parents=True)
    candidate = {
        "status": "source_candidate",
        "source_ref": source_ref,
        "byte_verification": "pending_verified_open",
        "document_kind": identity["document_kind"],
        "fiscal_year": identity["fiscal_year"],
        "fiscal_period": identity["fiscal_period"],
        "resolution_outcome": "reused_existing",
        "download_events": 0,
    }
    response = {"schema_version": "2.0", "status": "source_candidate", "filing": candidate}
    (scripts / "fetch_filing.py").write_text(
        "import json,sys\n"
        "request = json.load(sys.stdin)\n"
        "assert '--source-ref-v2' in sys.argv and '--allow-download' not in sys.argv\n"
        f"assert request['document_kind'] == {identity['document_kind']!r}\n"
        f"print({json.dumps(response)!r})\n",
        encoding="utf-8",
    )


def _response(entry, cwd, arguments, request):
    completed = run_rf(entry, cwd=cwd, arguments=arguments, request=request, pythonpath=CWP / "src")
    assert completed.returncode == 0, completed.stderr.decode("utf-8", errors="replace")
    return json.loads(completed.stdout)


def main():
    root = Path.cwd()
    baseline = sorted(path.name for path in root.iterdir())
    entries = {"raw": "source_read", "narrative": "narrative_read"}
    with TemporaryDirectory(prefix="reader bridges ", dir=root) as temporary:
        scratch = Path(temporary)
        journal = scratch / "calls.txt"
        commands = {
            name: _reader_bridge(scratch / f"{name}.py", entry, journal)
            for name, entry in entries.items()
        }
        with published_fixture(root) as fixture:
            database = fixture.catalog.store.database_path
            before = hashlib.sha256(database.read_bytes()).hexdigest()
            source_ref = fixture.source_ref.to_dict()
            identity = fixture.expected_source
            filing_peer = scratch / "filing peer"
            _filing_peer(filing_peer, source_ref, identity)

            reference = _response("narrative_source_preparation.py", root, (
                "--company-wiki-catalog-config", fixture.config_path, "--operation", "reference",
            ), {"schema_version": "narrative-reference-request/1", "source_ref": source_ref})
            narrative_request = {
                "schema_version": "narrative-read-request/1", "narrative_ref": reference,
                "as_of_date": "2026-09-01", "expected_source": identity,
            }
            request_file = scratch / "read-request.json"
            request_file.write_text(json.dumps(narrative_request), encoding="utf-8")
            request = {
                "schema_version": "1.1", "company_query": identity["security_id"],
                "market": identity["market"], "document_kind": identity["document_kind"],
                "fiscal_year": identity["fiscal_year"], "fiscal_period": identity["fiscal_period"],
                "as_of_date": "2026-09-01",
            }
            arguments = (
                "--company-wiki-catalog-config", fixture.config_path, "--filing-fetch-root", filing_peer,
                "--result-envelope", "--narrative-request-file", request_file, "--timeout-seconds", "30",
            )
            default = _response("source_preparation.py", root, arguments, request)
            assert not journal.exists()
            substituted = _response("source_preparation.py", root, (*arguments,
                "--source-reader-command-json", commands["raw"],
                "--narrative-reader-command-json", commands["narrative"],
            ), request)
            assert journal.read_text(encoding="utf-8").splitlines() == ["raw", "narrative"]
            raw_sha256 = hashlib.sha256(fixture.raw_bytes).hexdigest()
            for response in (default, substituted):
                source = response["source"]
                assert source["capture"]["snapshot_sha256"] == raw_sha256
                assert source["company_wiki_trace"]["source_ref"] == source_ref
                assert source["reuse_receipt"]["download_calls"] == 0
                assert response["narrative"]["narrative_ref"] == reference
            for key in ("status", "narrative_ref", "quality_status", "selection", "citation_trace"):
                assert default["narrative"][key] == substituted["narrative"][key], key
            assert hashlib.sha256(database.read_bytes()).hexdigest() == before
            result = {"status": "pass", "source_sha256": source_ref["content_sha256"],
                "artifact_sha256": reference["artifact_sha256"], "same_semantics": True,
                "changed_cwd_and_command_location": True, "producer_database_unchanged": True}
    assert sorted(path.name for path in root.iterdir()) == baseline
    result["fixture_restored"] = True
    print(json.dumps(result))


if __name__ == "__main__":
    main()
