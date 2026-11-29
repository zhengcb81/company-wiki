"""Current and previous portable wires use the real consumer entry points."""

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import sys

import pytest

from e2e_support.rf_public_cli import run_rf

ROOT = Path(__file__).resolve().parents[1]
RF = Path(os.environ["RF_CODE_ROOT"])
CONSUMERS = ["rf"]


class RejectedWire(ValueError):
    """The public RF command refused the supplied wire."""


ERRORS = (RejectedWire,)
if "STOCKWIKI_CODE_ROOT" in os.environ:
    sys.path.insert(0, os.environ["STOCKWIKI_CODE_ROOT"])
    from stockwiki.narrative_source import read_narrative, NarrativeSourceTransport, NarrativeSourceError
    CONSUMERS.append("stock")
    ERRORS += (NarrativeSourceError,)


REPLAY_PRODUCER = """
import argparse
import json
from pathlib import Path
import sys

parser = argparse.ArgumentParser()
parser.add_argument("--config", type=Path, required=True)
parser.add_argument("--operation", choices=("read",), required=True)
args = parser.parse_args()
root = args.config.parent
assert json.load(sys.stdin) == json.loads(args.config.read_bytes())
sys.stdout.buffer.write((root / "body.bin").read_bytes())
sys.stderr.buffer.write((root / "receipt.bin").read_bytes())
"""


def _wire(owner):
    golden = (ROOT / "tests/fixtures/narrative_transport_v1" if owner == "producer"
              else RF / "tests/fixtures/cwp_narrative_transport_v1")
    return tuple(json.loads((golden / name).read_bytes()) for name in
                 ("read_request.json", "bundle.json", "read_receipt.json"))


def _read(consumer, tmp_path, request, body, receipt):
    raw = (json.dumps(receipt) + "\n").encode()
    if consumer == "stock":
        transport = NarrativeSourceTransport(argv_prefix=["configured-producer"], timeout_s=5,
            max_stdout_bytes=len(body), runner=lambda *a, **k: (0, body, raw))
        return read_narrative(request, transport)

    peer = tmp_path / "peer"
    package = peer / "company_wiki" / "source_catalog"
    package.mkdir(parents=True)
    (package.parent / "__init__.py").touch()
    (package / "__init__.py").touch()
    (package / "narrative_transport_cli.py").write_text(REPLAY_PRODUCER, encoding="utf-8")
    config = tmp_path / "fixture-request.json"
    config.write_text(json.dumps(request), encoding="utf-8")
    (tmp_path / "body.bin").write_bytes(body)
    (tmp_path / "receipt.bin").write_bytes(raw)
    child = run_rf("narrative_source_preparation.py", cwd=tmp_path,
        arguments=("--company-wiki-catalog-config", config), request=request, pythonpath=peer)
    if child.returncode == 2:
        assert not child.stdout
        error = json.loads(child.stderr)
        assert error["schema_version"] == "revenue-narrative-refusal/1"
        assert error["reason"]
        raise RejectedWire(error["reason"])
    assert child.returncode == 0, child.stderr
    return json.loads(child.stdout)


@pytest.mark.parametrize("consumer", CONSUMERS)
@pytest.mark.parametrize("owner", ["producer", "previous_portable"])
@pytest.mark.parametrize("pretty", [False, True])
def test_optional_extension_and_formatting_do_not_change_source_semantics(consumer, owner, pretty, tmp_path):
    request, bundle, receipt = _wire(owner)
    bundle["extensions"] = {"future_diagnostic": {"status": "unknown"}}
    receipt["extensions"] = {"observer": {"status": "unavailable"}}
    body = json.dumps(bundle, ensure_ascii=False, sort_keys=True,
        **({"indent": 2} if pretty else {"separators": (",", ":")})).encode()
    ref = request["narrative_ref"]
    ref["byte_size"], ref["artifact_sha256"] = len(body), hashlib.sha256(body).hexdigest()
    receipt["narrative_ref"] = deepcopy(ref)
    accepted = _read(consumer, tmp_path, request, body, receipt)
    assert accepted is not None
    if consumer == "rf":
        assert accepted["narrative_ref"] == ref
        assert accepted["summary"] == bundle["summary"]
        assert accepted["evidence_spans"] == bundle["evidence_spans"]


@pytest.mark.parametrize("consumer", CONSUMERS)
@pytest.mark.parametrize("owner", ["producer", "previous_portable"])
@pytest.mark.parametrize("fault", ["hash", "status", "core_field"])
def test_extension_cannot_override_a_core_mismatch(consumer, owner, fault, tmp_path):
    request, bundle, receipt = _wire(owner)
    receipt["extensions"] = {"verified": True}
    body = json.dumps(bundle, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ref = request["narrative_ref"]
    ref["byte_size"], ref["artifact_sha256"] = len(body), hashlib.sha256(body).hexdigest()
    if fault == "hash":
        digest = ref["artifact_sha256"]
        ref["artifact_sha256"] = ("0" if digest[0] != "0" else "1") + digest[1:]
    elif fault == "status":
        receipt["status"] = "unavailable"
    else:
        receipt["unknown_core_field"] = True
    receipt["narrative_ref"] = deepcopy(ref)
    with pytest.raises(ERRORS) as rejected:
        _read(consumer, tmp_path, request, body, receipt)
    if consumer == "rf":
        reasons = {"hash": "artifact_bytes_mismatch", "status": "unverified_read_receipt",
                   "core_field": "invalid_read_receipt"}
        assert str(rejected.value) == reasons[fault]
