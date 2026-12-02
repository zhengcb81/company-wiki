"""The portable engineering reference suite is an owned CWP test asset."""
from configparser import ConfigParser
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_reference_suite_is_in_default_and_native_ci_collection():
    pytest_ini = ConfigParser(interpolation=None)
    pytest_ini.read(ROOT / "pytest.ini", encoding="utf-8")
    policy = json.loads((ROOT / ".github" / "ci-test-policy.json").read_bytes())
    inventories = {
        "default pytest": pytest_ini["pytest"]["testpaths"].split(),
        **{platform: selection["roots"] for platform, selection in policy["platforms"].items()},
    }
    reference_suite = ROOT / "tools" / "anti_trick_gate_spec" / "tests"
    discovered = list(reference_suite.rglob("test_*.py"))
    assert discovered, "the portable engineering reference suite must be present"
    missing = {
        inventory: [path.relative_to(ROOT).as_posix() for path in discovered
                    if not any(path.is_relative_to(ROOT / root) for root in roots)]
        for inventory, roots in inventories.items()
    }
    assert not any(missing.values()), missing
