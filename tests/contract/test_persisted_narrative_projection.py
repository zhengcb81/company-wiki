"""Persisted narrative projection uses only the verified result reader."""

import subprocess
import sys
from pathlib import Path


def test_result_projection_supports_both_products_without_runtime_owners():
    script = r"""
from importlib.abc import MetaPathFinder
import json
import sys
from types import SimpleNamespace

blocked = ("sqlite3", "company_wiki.catalog_storage", "company_wiki.source_catalog",
           "company_wiki.automation", "company_wiki.app", "requests", "httpx")

class RefuseRuntime(MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname in blocked or fullname.startswith(tuple(item + "." for item in blocked)):
            raise AssertionError("result projection imported " + fullname)
        return None

sys.path.insert(0, sys.argv[1])
sys.meta_path.insert(0, RefuseRuntime())
try:
    import sqlite3
except AssertionError as error:
    assert str(error) == "result projection imported sqlite3"
else:
    raise AssertionError("the runtime block did not run")

from company_wiki.projection import read_persisted_narrative_result

location = SimpleNamespace(document_id="fixture-doc", source_id="fixture-source", content_sha256="a" * 64)
version = SimpleNamespace(artifact_version_id="fixture-artifact")
raw = {"evidence_spans": [{"text": "Overseas capacity expanded."}], "reading_level": "local"}
encoded = json.dumps(raw).encode()
values = []
expected = {
    "artifact_version_id": "fixture-artifact", "document_id": "fixture-doc", "source_id": "fixture-source",
    "source_sha256": "a" * 64, "expected_sha256": "b" * 64, "expected_size": len(encoded),
}

def read_local(**actual):
    assert actual == expected
    values.append("local")
    return version, encoded

def read_bundle(**actual):
    assert actual == expected
    values.append("bundle")
    return version, b"already verified by the owner"

reader = SimpleNamespace(read_exact=read_bundle, read_exact_read_result=read_local)
ref = SimpleNamespace(
    role="narrative_read_result", source_ref=location, artifact_version_id=version.artifact_version_id,
    artifact_sha256=expected["expected_sha256"], byte_size=len(encoded),
    to_dict=lambda: {"exact_source": location.source_id},
)
local = read_persisted_narrative_result(reader, ref)
assert local["schema_version"] == "cwp-read-result/1"
assert local["evidence_spans"] == raw["evidence_spans"] and local["model_requests"] == 0
assert local["result_ref"] == {"exact_source": location.source_id}
ref.role = "narrative_bundle"
bundle = read_persisted_narrative_result(reader, ref)
assert bundle == {
    "schema_version": "cwp-bundle-reference/1",
    "result_ref": {"exact_source": location.source_id},
    "artifact_version_id": version.artifact_version_id,
    "note": "bundle_read_via_narrative_transport",
}
assert values == ["local", "bundle"]
assert not any(module in sys.modules for module in blocked)
"""
    source = Path(__file__).resolve().parents[2] / "src"
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", script, str(source)],
        capture_output=True, text=True, encoding="utf-8", timeout=30, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert result.returncode == 0, result.stderr
