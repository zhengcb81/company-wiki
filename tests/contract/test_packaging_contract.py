"""Packaging contract: a clean install must expose the canonical src package."""

import tomllib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def load_pyproject() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_setuptools_backend_is_importable_standard_backend():
    data = load_pyproject()
    assert data["build-system"]["build-backend"] in {
        "setuptools.build_meta",
        "setuptools.build_meta:__legacy__",
    }


def test_package_discovery_uses_src_layout_and_includes_company_wiki():
    data = load_pyproject()
    setuptools = data["tool"]["setuptools"]
    assert setuptools["package-dir"] == {"": "src"}
    find = setuptools["packages"]["find"]
    assert find["where"] == ["src"]
    assert "company_wiki*" in find["include"]


def test_canonical_package_has_init_file():
    assert (ROOT / "src" / "company_wiki" / "__init__.py").is_file()


def test_pytest_has_one_configuration_source():
    data = load_pyproject()
    assert (ROOT / "pytest.ini").is_file()
    assert "pytest" not in data.get("tool", {})


def test_every_console_script_target_exists_in_the_source_tree():
    """A published entry point may not point at a module that is not there."""
    scripts = load_pyproject()["project"]["scripts"]
    assert len(scripts) == 11, sorted(scripts)
    for name, target in scripts.items():
        module, _, attribute = target.partition(":")
        assert attribute, (name, target)
        path = ROOT.joinpath("src", *module.split(".")).with_suffix(".py")
        assert path.is_file(), (name, target, str(path))


def test_base_dependencies_include_the_identity_html_parser():
    """The base commands parse exchange listing evidence while they import.

    ``company_wiki.source_catalog.security_listing_evidence`` imports the
    HTML parser at module level, and the read, query, catalog, company
    sources and export-v2 commands import it before they print their usage.
    A base install without the parser cannot start four of the seven base
    commands, so the parser is a base dependency and not an extra.
    """
    base = {
        item.split(">")[0].split("=")[0].split("[")[0].split(";")[0].strip().lower()
        for item in load_pyproject()["project"]["dependencies"]
    }
    assert "beautifulsoup4" in base, sorted(base)
