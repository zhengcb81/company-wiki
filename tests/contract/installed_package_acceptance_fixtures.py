"""Dedicated fixtures for the clean-room installed-package acceptance proof.

The proof builds the real wheel from the repository's publish layout, installs
exactly that wheel into a disposable virtual environment outside the checkout,
and runs the installed console scripts from an empty working directory.  No
checkout path, no inherited ``PYTHONPATH`` and no production configuration is
reachable from the proof, and every artefact is removed afterwards.

The dependency environment is borrowed from the host interpreter's site
packages, exactly like the repository's other installed-entrypoint contract,
and the borrowed locations are reported so a reader can tell where a module
came from.  A second proof removes every distribution outside the wheel's own
base requirements, which is what makes "the base entry points need no optional
SDK" an executable statement instead of a comment.
"""

from __future__ import annotations

import email
import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import tomllib
import zipfile
from pathlib import Path

from packaging.requirements import InvalidRequirement, Requirement

from contract.test_installed_public_entrypoints import BASE_CONSOLE


#: Files that make up the published layout of this repository.
PUBLISH_FILES = ("pyproject.toml", "README.md", "LICENSE", "LICENSE.txt")

#: Source files inside the package that are deliberately not runtime payload.
#: ``reading_defaults.json`` is the compile-time input of the reading catalog
#: compiler and ``layout_hints/README.md`` is package documentation; the
#: runtime artifact of the first one is ``reading_catalog.json``, which ships.
NON_RUNTIME_PACKAGE_FILES = (
    "document_understanding/profiles/reading_defaults.json",
    "document_understanding/layout_hints/README.md",
)

#: The console scripts the repository publishes as its base command surface.
#: The repository owns that list; this proof reads it instead of repeating it.
BASE_CONSOLE_SCRIPTS = tuple(sorted(BASE_CONSOLE))

_REQUIREMENT_NAME = re.compile(r"^\s*([A-Za-z0-9._-]+)")


class MissingHostDistribution(RuntimeError):
    """A declared dependency is not installed in the host environment.

    The dependency closure of the proof is read from the host's installed
    metadata.  A declared distribution that the host does not have would make
    the closure smaller than a real install, so the proof refuses to continue
    instead of quietly reaching the wrong conclusion.
    """


def _normalized(name: str) -> str:
    """The comparable form of a distribution name (PEP 503)."""
    return re.sub(r"[-_.]+", "-", name).lower()


def requirement_name(requirement: str) -> str:
    """The distribution name of one requirement string."""
    match = _REQUIREMENT_NAME.match(requirement)
    return match.group(1) if match else ""


def repository_root() -> Path:
    return Path(__file__).resolve().parents[2]


def declared_console_scripts(root: Path | None = None) -> dict[str, str]:
    """The console scripts this repository declares, read from the metadata."""
    project = root or repository_root()
    data = tomllib.loads((project / "pyproject.toml").read_text(encoding="utf-8"))
    return dict(data["project"]["scripts"])


def copy_publish_layout(source: Path, destination: Path) -> Path:
    """Copy the publish layout, and only the publish layout, to ``destination``."""
    destination.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source / "pyproject.toml", destination / "pyproject.toml")
    for name in PUBLISH_FILES[1:]:
        candidate = source / name
        if candidate.is_file():
            shutil.copyfile(candidate, destination / name)
    shutil.copytree(
        source / "src", destination / "src",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.egg-info"),
    )
    return destination


def run_process(
    argv: list[str], *, cwd: Path, env: dict[str, str], timeout: int = 300,
    binary: bool = False, input_data: str | bytes | None = None,
) -> subprocess.CompletedProcess:
    """Run one command with captured streams and no inherited console window.

    ``binary`` keeps stdout and stderr as bytes, which a command that carries
    source bytes on stdout needs.
    """
    return subprocess.run(
        argv, cwd=cwd, stdin=subprocess.DEVNULL if input_data is None else None,
        input=input_data, capture_output=True,
        encoding=None if binary else "utf-8", errors=None if binary else "replace",
        timeout=timeout, check=False, env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def clean_environment(cwd: Path, **extra: str) -> dict[str, str]:
    """An environment that cannot reach the checkout or the production state."""
    env = {
        key: os.environ[key]
        for key in ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATH", "TEMP", "TMP")
        if key in os.environ
    }
    for variable in ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP"):
        env.pop(variable, None)
    env.update(
        HOME=str(cwd), USERPROFILE=str(cwd), PYTHONUTF8="1",
        PYTHON_DOTENV_DISABLED="1", PIP_CONFIG_FILE=os.devnull,
        PIP_NO_INDEX="1", PIP_DISABLE_PIP_VERSION_CHECK="1",
    )
    env.update(extra)
    return env


def venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def console_script(python: Path, name: str) -> Path:
    return python.with_name(name + (".exe" if os.name == "nt" else ""))


def wheel_metadata(wheel: Path) -> email.message.Message:
    """The installed distribution's own metadata, read from the wheel."""
    with zipfile.ZipFile(wheel) as archive:
        entry = next(name for name in archive.namelist() if name.endswith(".dist-info/METADATA"))
        return email.message_from_string(archive.read(entry).decode("utf-8"))


def base_requirements(wheel: Path) -> list[str]:
    """The wheel's base requirements, as this environment would install them.

    A requirement that is only declared for an optional extra, or whose
    condition does not hold for this interpreter, is not part of the base
    install.
    """
    return [
        parsed.name
        for value in wheel_metadata(wheel).get_all("Requires-Dist", [])
        if (parsed := parse_requirement(value)) is not None and applies_here(parsed)
    ]


def parse_requirement(requirement: str):
    """One ``Requires-Dist`` value as a parsed requirement, or ``None``."""
    try:
        return Requirement(requirement)
    except InvalidRequirement:
        return None


def applies_here(requirement) -> bool:
    """Whether a parsed requirement's condition holds for this interpreter."""
    return requirement.marker is None or requirement.marker.evaluate()


def optional_requirements(wheel: Path) -> list[set[str]]:
    """The wheel's declared extras, one set per extra.

    The extras are read from the same parsed requirements the closure uses,
    and a requirement counts as extra-conditioned only when the marker
    actually reads the ``extra`` variable — a value that happens to contain
    the word (``os_name == "extra"``) is not one.
    """
    groups: list[set[str]] = []
    for value in wheel_metadata(wheel).get_all("Requires-Dist", []):
        parsed = parse_requirement(value)
        if parsed is None or parsed.marker is None:
            continue
        if not marker_reads_extra(parsed.marker):
            continue
        groups.append({parsed.name})
    return groups


def marker_reads_extra(marker) -> bool:
    """Whether a parsed marker actually reads the ``extra`` variable.

    ``packaging`` changed the shape of ``Marker._markers`` between versions
    (variable objects today, ``('var', name)`` pairs before), so both shapes
    are recognised instead of reaching into one of them.
    """
    for node in getattr(marker, "_markers", []):
        if not isinstance(node, tuple):
            continue
        for part in node:
            if type(part).__name__ == "Variable" and str(part) == "extra":
                return True
        if len(node) == 2 and node[0] == "var" and str(node[1]) == "extra":
            return True
    return False


def requirement_closure(roots: list[str], *, strict: bool = True) -> set[str]:
    """Every distribution reachable from ``roots`` through declared requirements.

    The closure follows the same conditions a real install would: a
    requirement that is only declared for an optional extra, or whose
    condition does not hold here, does not join it.  With ``strict`` (the
    default) a declared distribution that the host does not have is an error:
    the closure would otherwise be smaller than a real install, and the names
    of the missing distribution would end up in the refused set, so the proof
    would fail for a reason that has nothing to do with the package.  A
    tolerant closure is used where a missing distribution cannot affect the
    conclusion.
    """
    closure: set[str] = set()
    pending = [_normalized(name) for name in roots]
    while pending:
        name = pending.pop()
        if name in closure:
            continue
        try:
            declared = importlib.metadata.requires(name) or []
        except importlib.metadata.PackageNotFoundError as exc:
            if strict:
                raise MissingHostDistribution(name) from exc
            continue
        closure.add(name)
        for value in declared:
            parsed = parse_requirement(value)
            if parsed is None or not applies_here(parsed):
                continue
            pending.append(_normalized(parsed.name))
    return closure


def import_names_of(distributions: set[str]) -> set[str]:
    """The importable top-level names the given distributions provide."""
    mapping = importlib.metadata.packages_distributions()
    wanted = {_normalized(name) for name in distributions}
    names = set()
    for module, providers in mapping.items():
        if providers and {_normalized(name) for name in providers} & wanted:
            names.add(module.split(".")[0])
    return names


def blocked_import_names(allowed: set[str]) -> list[str]:
    """The top-level names a negative environment must refuse.

    Only real module names are refused: a distribution's own ``__main__``
    entry is not a dependency, and refusing it would break the interpreter
    before the command under test even starts.
    """
    mapping = importlib.metadata.packages_distributions()
    permitted = {name.lower() for name in allowed}
    refused = set()
    for module, providers in mapping.items():
        top = module.split(".")[0]
        if top.lower() in permitted or not top.isidentifier() or top.startswith("__"):
            continue
        refused.add(top)
    return sorted(refused)


_BLOCKER = '''
"""Refuse every distribution outside the wheel's own base requirements."""

import json
import sys
from pathlib import Path

_HERE = Path(__file__).parent
_ALLOWED = set(json.loads((_HERE / "allowed_imports.json").read_text(encoding="utf-8")))
_REFUSED = set(json.loads((_HERE / "refused_imports.json").read_text(encoding="utf-8")))
_MESSAGE = "optional dependency outside the declared install: "


class RefuseOptionalDependency:
    def find_spec(self, fullname, path=None, target=None):
        top = fullname.split(".")[0]
        if top not in _REFUSED or top in _ALLOWED:
            return None
        if top in sys.stdlib_module_names or top in sys.modules:
            return None
        raise ImportError(_MESSAGE + fullname)
        return None


def install():
    sys.meta_path.insert(0, RefuseOptionalDependency())
'''


def install_negative_environment(python: Path, allowed: set[str], refused: set[str]) -> Path:
    """Make the virtual environment provide only the declared dependencies.

    The refusal is installed inside the disposable environment, so the
    commands under test still start with a plain environment: no inherited
    ``PYTHONPATH`` and no checkout on ``sys.path``.
    """
    site_packages = _site_packages(python)
    (site_packages / "_acceptance_environment.py").write_text(_BLOCKER, encoding="utf-8")
    (site_packages / "allowed_imports.json").write_text(
        json.dumps(sorted(allowed), ensure_ascii=True), encoding="utf-8",
    )
    (site_packages / "refused_imports.json").write_text(
        json.dumps(sorted(refused), ensure_ascii=True), encoding="utf-8",
    )
    (site_packages / "zzz_acceptance_environment.pth").write_text(
        "import _acceptance_environment; _acceptance_environment.install()\n", encoding="utf-8",
    )
    return site_packages


def remove_negative_environment(site_packages: Path) -> None:
    for name in (
        "_acceptance_environment.py", "allowed_imports.json",
        "refused_imports.json", "zzz_acceptance_environment.pth",
    ):
        (site_packages / name).unlink(missing_ok=True)


def _site_packages(python: Path) -> Path:
    # ``-I`` would drop the UTF-8 mode that keeps a non-ASCII path readable.
    completed = run_process(
        [str(python), "-B", "-c",
         "import sysconfig; print(sysconfig.get_path('purelib'))"],
        cwd=python.parent, env=clean_environment(python.parent),
    )
    return Path(completed.stdout.strip())


def make_clean_room(prefix: str = "cwp-install-acceptance-") -> Path:
    """A scratch root outside the checkout, removed by the caller."""
    return Path(tempfile.mkdtemp(prefix=prefix))


def remove_tree(root: Path, *, attempts: int = 4) -> str | None:
    """Remove a disposable tree and report whether it survived.

    Windows refuses to remove a directory that a just-exited process still
    holds, so the removal is retried.  The surviving path is returned instead
    of being swallowed, so the caller can hand it to the reader.
    """
    for attempt in range(attempts):
        if not root.exists():
            return None
        try:
            shutil.rmtree(root)
        except OSError:
            time.sleep(0.5 * (attempt + 1))
    return str(root) if root.exists() else None
