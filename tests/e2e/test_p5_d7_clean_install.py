"""D7: the delivered wheel runs every public entry point in an empty working directory.

The checkout's conftest puts ``src`` on ``sys.path`` and CI installs from
requirements, so a passing test in this suite never proves the packaging.  This
module builds the real wheel offline, installs exactly that wheel into a fresh
venv, and drives the whole D1 mini-chain through the *installed* console scripts
from an empty directory with ``PYTHONPATH`` removed.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import sysconfig
import tomllib
from pathlib import Path

import pytest

pytestmark = [pytest.mark.e2e]

ROOT = Path(__file__).resolve().parents[2]
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CONFIG_TEXT = (
    'schema_version: "1.0"\n'
    'catalog_dir: "${PROJECT_ROOT}/.source_catalog"\n'
    "roots:\n"
    "  - root_id: company_raw\n"
    "    kind: company_raw\n"
    '    path: "${PROJECT_ROOT}/companies"\n'
)


def _declared_scripts() -> dict[str, str]:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return dict(data["project"]["scripts"])


def _clean_env(cwd: Path) -> dict[str, str]:
    environment = {
        key: os.environ[key]
        for key in ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATH", "TEMP", "TMP", "PATHEXT")
        if key in os.environ
    }
    environment.update(
        HOME=str(cwd),
        USERPROFILE=str(cwd),
        PYTHONUTF8="1",
        PYTHON_DOTENV_DISABLED="1",
        COMPANY_WIKI_NETWORK="blocked",
        COMPANY_WIKI_REAL_LLM="0",
        NO_PROXY="*",
        PIP_CONFIG_FILE=os.devnull,
        PIP_NO_INDEX="1",
        PIP_DISABLE_PIP_VERSION_CHECK="1",
    )
    if os.name == "nt":
        environment.update({"HOMEDRIVE": str(cwd)[:2], "HOMEPATH": str(cwd)[2:]})
    return environment


def _run(argv: list[str], cwd: Path, timeout: int = 240) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv,
        cwd=str(cwd),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
        env=_clean_env(cwd),
        creationflags=CREATE_NO_WINDOW,
    )


def _venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _script(python: Path, name: str) -> Path:
    return python.with_name(name + (".exe" if os.name == "nt" else ""))


@pytest.fixture(scope="module")
def installed(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    scratch = tmp_path_factory.mktemp("p5-installed-wheel")
    wheels = scratch / "wheels"
    wheels.mkdir()
    empty_cwd = scratch / "cwd"
    empty_cwd.mkdir()
    source = scratch / "source"
    source.mkdir()
    shutil.copyfile(ROOT / "pyproject.toml", source / "pyproject.toml")
    shutil.copytree(
        ROOT / "src",
        source / "src",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.egg-info"),
    )
    built = _run(
        [
            sys.executable, "-m", "pip", "wheel", "--no-index", "--no-deps",
            "--no-build-isolation", "--wheel-dir", str(wheels), str(source),
        ],
        empty_cwd,
    )
    assert built.returncode == 0, built.stderr
    candidates = list(wheels.glob("company_wiki-*.whl"))
    assert len(candidates) == 1, candidates
    venv = scratch / "venv"
    created = _run([sys.executable, "-m", "venv", str(venv)], empty_cwd)
    assert created.returncode == 0, created.stderr
    python = _venv_python(venv)
    seeded = _run(
        [str(python), "-m", "pip", "install", "--no-index", "--no-deps", "--no-cache-dir", str(candidates[0])],
        empty_cwd,
    )
    assert seeded.returncode == 0, seeded.stderr
    detected = _run(
        [str(python), "-I", "-X", "utf8", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"], empty_cwd
    )
    assert detected.returncode == 0, detected.stderr
    packages = Path(detected.stdout.strip())
    assert packages.resolve().is_relative_to(venv.resolve())
    dependencies = sorted({sysconfig.get_path(name) for name in ("purelib", "platlib")})
    (packages / "fixture_dependencies.pth").write_text(
        "".join(f"{location}\n" for location in dependencies), encoding="utf-8"
    )
    return {"venv": venv, "python": python, "cwd": empty_cwd, "wheel": candidates[0]}


def test_the_wheel_exposes_exactly_the_declared_console_scripts(installed) -> None:
    import zipfile

    with zipfile.ZipFile(installed["wheel"]) as archive:
        entry_points = archive.read("company_wiki-0.1.0.dist-info/entry_points.txt").decode("utf-8")
    section = entry_points.split("[console_scripts]", 1)[-1]
    shipped = {}
    for line in section.splitlines():
        text = line.strip()
        if not text or text.startswith("["):
            continue
        name, _, target = text.partition("=")
        shipped[name.strip()] = target.strip()
    declared = _declared_scripts()
    assert shipped == declared, (set(shipped) ^ set(declared))
    for name in declared:
        assert _script(installed["python"], name).is_file(), name


def test_every_console_entry_point_starts_from_an_empty_directory(installed) -> None:
    for name in _declared_scripts():
        done = _run([str(_script(installed["python"], name)), "--help"], installed["cwd"])
        assert done.returncode == 0, (name, done.returncode, done.stderr[-800:])
        assert "usage" in (done.stdout + done.stderr).lower(), name


MODULE_ENTRY_POINTS = (
    "company_wiki.source_catalog.processed_document_cli",
    "company_wiki.source_catalog.public_canonical_browser_cli",
)


def test_the_module_entry_points_start_from_an_empty_directory(installed) -> None:
    for module in MODULE_ENTRY_POINTS:
        done = _run(
            [str(installed["python"]), "-I", "-B", "-m", module, "--help"], installed["cwd"]
        )
        assert done.returncode == 0, (module, done.returncode, done.stderr[-800:])
        assert "usage" in (done.stdout + done.stderr).lower(), module


def test_the_installed_chain_runs_without_the_checkout_on_the_path(installed, tmp_path: Path) -> None:
    project = tmp_path / "project"
    (project / "config").mkdir(parents=True)
    (project / "companies" / "ACME").mkdir(parents=True)
    (project / "config" / "source_catalog.yaml").write_text(CONFIG_TEXT, encoding="utf-8", newline="\n")
    body = "# ACME 2025 annual report\n\nRevenue for fiscal 2025 was 123 million CNY.\n"
    (project / "companies" / "ACME" / "annual-report-2025.md").write_text(
        body, encoding="utf-8", newline="\n"
    )
    config = project / "config" / "source_catalog.yaml"
    catalog = _script(installed["python"], "company-wiki-source-catalog")

    scan = _run([str(catalog), "--config", str(config), "scan"], installed["cwd"])
    assert scan.returncode == 0, scan.stderr[-1500:]
    report = json.loads(scan.stdout)
    assert report["files_hashed"] == 1 and report["errors"] == 0

    status = _run([str(catalog), "--config", str(config), "status"], installed["cwd"])
    assert status.returncode == 0, status.stderr[-800:]
    counts = json.loads(status.stdout)
    assert counts["documents"] == 1 and counts["sources"] == 1

    index = _script(installed["python"], "company-wiki-company-sources")
    request = json.dumps(
        {
            "schema_version": "company-wiki-company-source-index-request/1",
            "company": {"entity": "ticker:ACME", "market": None, "security_id": None},
            "as_of_date": "2026-12-31",
            "document_kinds": [],
            "page_size": 10,
            "cursor": None,
        }
    )
    listed = subprocess.run(
        [str(index), "--config", str(config)],
        cwd=str(installed["cwd"]),
        env=_clean_env(installed["cwd"]),
        input=request.encode("utf-8"),
        capture_output=True,
        timeout=240,
        check=False,
        creationflags=CREATE_NO_WINDOW,
    )
    assert listed.returncode == 0, listed.stderr.decode("utf-8", "replace")[-800:]
    payload = json.loads(listed.stdout.decode("utf-8"))
    assert payload["status"] == "ok"
    ref = payload["sources"][0]["source_ref"]

    reader = _script(installed["python"], "company-wiki-source-read")
    read = subprocess.run(
        [
            str(reader), "--config", str(config), "--document-id", ref["document_id"],
            "--source-id", ref["source_id"], "--content-sha256", ref["content_sha256"],
        ],
        cwd=str(installed["cwd"]),
        env=_clean_env(installed["cwd"]),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=240,
        check=False,
        creationflags=CREATE_NO_WINDOW,
    )
    assert read.returncode == 0, read.stderr.decode("utf-8", "replace")[-800:]
    assert read.stdout == body.encode("utf-8")
    assert not (installed["cwd"] / "src").exists()

    probe = (
        "import company_wiki, sys; print(company_wiki.__file__);"
        "print('\\n'.join(sys.path))"
    )
    resolved = _run([str(installed["python"]), "-B", "-c", probe], installed["cwd"])
    assert resolved.returncode == 0, resolved.stderr
    module_path = Path(resolved.stdout.splitlines()[0]).resolve()
    assert module_path.is_relative_to(installed["venv"].resolve()), module_path
    assert "site-packages" in module_path.parts
