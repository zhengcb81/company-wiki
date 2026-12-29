"""AUTO-1 contract tests for the isolated automation control-plane models."""

import hashlib
import importlib
import json
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
MODELS_PATH = ROOT / "src" / "company_wiki" / "automation" / "models.py"


def load_models():
    assert MODELS_PATH.is_file(), "AUTO-1 requires an isolated automation/models.py"
    return importlib.import_module("company_wiki.automation.models")


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def test_models_file_exists_before_contract_import():
    assert MODELS_PATH.is_file(), "expected red: automation models are not implemented"


def test_canonical_json_is_unicode_preserving_and_order_stable():
    m = load_models()
    left = m.canonical_json({"z": [3, 2], "公司": "北方华创", "a": {"b": True}})
    right = m.canonical_json({"a": {"b": True}, "公司": "北方华创", "z": [3, 2]})
    assert left == right
    assert left == '{"a":{"b":true},"z":[3,2],"公司":"北方华创"}'
    assert m.canonical_json_hash(json.loads(left)) == digest(left)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), {1: "non-string-key"}, {"x": object()}])
def test_canonical_json_rejects_non_json_or_ambiguous_values(value):
    m = load_models()
    with pytest.raises((TypeError, ValueError)):
        m.canonical_json(value)


def test_canonical_json_text_must_already_be_canonical():
    m = load_models()
    with pytest.raises(ValueError, match="canonical"):
        m.require_canonical_json('{"b": 2, "a": 1}')
    assert m.require_canonical_json('{"a":1,"b":2}') == '{"a":1,"b":2}'


@pytest.mark.parametrize(
    "timestamp",
    [
        "2026-07-12 06:00:00Z",
        "2026-07-12T06:00:00+00:00",
        "2026-07-12T06:00:00.123Z",
        "2026-02-30T06:00:00Z",
        "2026-07-12T06:00Z",
    ],
)
def test_utc_timestamp_rejects_offsets_fractional_seconds_and_invalid_dates(timestamp):
    m = load_models()
    with pytest.raises(ValueError, match="UTC"):
        m.require_utc_timestamp(timestamp)


def test_utc_timestamp_accepts_exact_schema_format():
    m = load_models()
    assert m.require_utc_timestamp("2026-07-12T06:00:00Z") == "2026-07-12T06:00:00Z"
