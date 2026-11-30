"""Clean-room acceptance of the published wheel and its public commands.

The repository's own installed-entrypoint contract starts every declared
console script from a foreign directory, but it borrows the host's complete
site packages, so it cannot tell a declared extra from an undeclared
dependency.  This module proves the same surface in a clean room and closes
the three gaps that a packaging consumer actually hits:

* the wheel must carry every runtime resource of the published package;
* the seven base console commands must start in an environment that provides
  only the wheel's own base requirements;
* the installed commands must really work — read a local source version,
  refuse an invalid request with the published structured error, cold-read
  the original failure by run and attempt, and replay a
  finite summary batch offline without paying a provider twice.

Every run happens outside the checkout, with no inherited ``PYTHONPATH``, no
production configuration and no production catalog.

The checkout-leak check deliberately refuses any directory that could serve
this project's code, including a non-editable copy of it in the borrowed
site packages; a host that has ``company_wiki`` installed that way has to
run this module with that install removed, which is a host requirement, not
a product property.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import sys
import warnings
import zipfile

import pytest

from contract.installed_package_acceptance_fixtures import (
    BASE_CONSOLE_SCRIPTS,
    NON_RUNTIME_PACKAGE_FILES,
    base_requirements,
    blocked_import_names,
    clean_environment,
    console_script,
    copy_publish_layout,
    declared_console_scripts,
    import_names_of,
    install_negative_environment,
    make_clean_room,
    optional_requirements,
    remove_negative_environment,
    remove_tree,
    requirement_closure,
    repository_root,
    run_process,
    venv_python,
)
from support.narrative_batch_fixtures import (  # noqa: F401 - pytest fixture
    KEY_ENV, loopback_model_server, prepare_source_catalog,
)


#: The published read receipt schema and the refusal codes it carries.
READ_RECEIPT_SCHEMA_VERSION = "2.1"

#: A refusal that records the module a command could not import.
_MISSING_MODULE = re.compile(r"No module named '([^']+)'")

#: The refusal codes the public read transport publishes.
READ_REFUSAL_REASONS = frozenset({
    "expected_version_mismatch", "invalid_request", "reader_unavailable",
    "source_not_found", "read_policy_mismatch",
})


@pytest.fixture(scope="module")
def clean_room():
    """Build the real wheel and install exactly that wheel outside the checkout."""
    root = make_clean_room()
    try:
        publish = copy_publish_layout(repository_root(), root / "publish")
        wheels = root / "wheels"
        wheels.mkdir()
        cwd = root / "cwd"
        cwd.mkdir()
        built = run_process(
            [sys.executable, "-m", "pip", "wheel", "--no-index", "--no-deps",
             "--no-build-isolation", "--wheel-dir", str(wheels), str(publish)],
            cwd=cwd, env=clean_environment(cwd),
        )
        assert built.returncode == 0, built.stderr
        wheel = next(wheels.glob("company_wiki-*.whl"))
        venv = root / "venv"
        created = run_process(
            [sys.executable, "-m", "venv", str(venv)], cwd=cwd, env=clean_environment(cwd),
        )
        assert created.returncode == 0, created.stderr
        python = venv_python(venv)
        installed = run_process(
            [str(python), "-m", "pip", "install", "--no-index", "--no-deps",
             "--no-cache-dir", str(wheel)], cwd=cwd, env=clean_environment(cwd),
        )
        assert installed.returncode == 0, installed.stderr
        # The dependency environment is borrowed from the host interpreter, and
        # the borrowed locations are part of the proof's own report.
        packages = Path(_purelib(python))
        borrowed = sorted({str(path) for path in _host_locations()})
        (packages / "acceptance_dependencies.pth").write_text(
            "".join(f"{location}\n" for location in borrowed), encoding="utf-8",
        )
        yield {
            "root": root, "wheel": wheel, "venv": venv, "python": python,
            "cwd": cwd, "packages": packages, "dependency_sources": borrowed,
        }
    finally:
        survivor = remove_tree(root)
        if survivor is not None:
            warnings.warn(
                f"the disposable environment survived the cleanup and has to be "
                f"removed by hand: {survivor}",
                RuntimeWarning, stacklevel=2,
            )


def _purelib(python: Path) -> str:
    # ``-I`` would drop the UTF-8 mode that keeps a non-ASCII path readable.
    completed = run_process(
        [str(python), "-B", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
        cwd=python.parent, env=clean_environment(python.parent),
    )
    return completed.stdout.strip()


def _host_locations() -> set[Path]:
    import sysconfig

    return {
        Path(sysconfig.get_path(name)) for name in ("purelib", "platlib")
    }


def _installed(clean_room, name: str, *arguments: str, env: dict[str, str] | None = None,
               binary: bool = False):
    """Run one installed console script from the empty working directory."""
    return run_process(
        [str(console_script(clean_room["python"], name)), *arguments],
        cwd=clean_room["cwd"], env=env or clean_environment(clean_room["cwd"]),
        binary=binary,
    )


def test_wheel_carries_every_runtime_resource_of_the_published_package(clean_room):
    """The published wheel ships the package as it is published.

    Only the two declared non-runtime inputs may stay behind; every other
    file of the package has to be installed, otherwise the install silently
    loses a schema, a policy or a resource.
    """
    package_root = repository_root() / "src" / "company_wiki"
    published = {
        str(path.relative_to(package_root)).replace("\\", "/")
        for path in package_root.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"
    }
    with zipfile.ZipFile(clean_room["wheel"]) as archive:
        installed = {
            name[len("company_wiki/"):]
            for name in archive.namelist() if name.startswith("company_wiki/")
        }
    assert published - installed == set(NON_RUNTIME_PACKAGE_FILES)
    assert not installed - published


def test_every_declared_console_script_starts_in_the_clean_room(clean_room):
    """All published console scripts print their usage from an empty directory.

    The dependency environment is the deployment one: the wheel's base
    requirements plus the optional families the repository installs for a
    deployment.  The commands that need an optional family are proved
    separately, in the base-only environment of the next test, so this test
    never hides a command that only starts because the host happens to have
    every optional SDK installed.
    """
    for name in sorted(declared_console_scripts()):
        completed = _installed(clean_room, name, "--help")
        assert completed.returncode == 0, (name, completed.returncode, completed.stderr)
        assert "usage" in (completed.stdout + completed.stderr).lower(), name


def test_base_console_commands_start_without_the_optional_sdks(clean_room):
    """The base commands need nothing outside the wheel's base requirements.

    Every distribution that is not part of the base closure is refused inside
    the disposable environment.  The seven commands the repository publishes
    as its base surface have to start there — that is the executable form of
    "the base dependencies cover the base commands", and it is what fails if
    a declared dependency is demoted to an extra again.  The commands outside
    that surface may start or may miss a distribution, and a missed one has
    to be declared in an extra: an optional SDK that nobody declared cannot
    slip in either.
    """
    requirements = base_requirements(clean_room["wheel"])
    closure = requirement_closure(requirements)
    allowed = import_names_of(closure) | {"company_wiki"}
    refused = set(blocked_import_names(allowed))
    assert refused, "the host environment offers no distribution to compare"
    declared_extras = _declared_extra_import_names(clean_room["wheel"])
    site_packages = install_negative_environment(clean_room["python"], allowed, refused)
    try:
        for name in sorted(declared_console_scripts()):
            before = _diagnostic_state(clean_room)
            completed = _installed(clean_room, name, "--help")
            if name in BASE_CONSOLE_SCRIPTS:
                assert completed.returncode == 0, (
                    name, completed.returncode, completed.stderr)
                assert "usage" in (completed.stdout + completed.stderr).lower(), name
                continue
            if completed.returncode == 0:
                assert "usage" in (completed.stdout + completed.stderr).lower(), name
                continue
            refused_here = (
                _refused_modules(completed.stderr)
                | _diagnostic_refusals(clean_room, before)
            )
            assert refused_here, (name, "the command failed without naming a refused distribution",
                                  completed.stderr)
            for module in refused_here:
                assert module in declared_extras, (name, module, sorted(declared_extras))
    finally:
        remove_negative_environment(site_packages)


def test_no_public_command_imports_an_undeclared_dependency(clean_room):
    """Every distribution a public command imports is declared by the project.

    The declared universe is the base requirements plus every optional extra
    the project publishes, because a distribution that is declared in an extra
    is declared, not undeclared.  This test therefore proves that no command
    relies on something the project never mentions; it does not prove that
    the base surface is free of extras, which is what the base-only test
    above proves.

    The closure is tolerant of an optional family the host does not have:
    a family that is not installed cannot be what a command misses here, and
    if a command did miss it the command's own stderr is part of the failure.
    Only this proof's own refusal message counts, so a command that reports a
    handled import error for an absent module is not mistaken for a refusal.
    """
    declared = set(base_requirements(clean_room["wheel"]))
    for group in _optional_requirements(clean_room["wheel"]):
        declared |= group
    universe = import_names_of(
        requirement_closure(sorted(declared), strict=False)
    ) | {"company_wiki"}
    refused = set(blocked_import_names(universe))
    assert refused, "the host environment offers no distribution to compare"
    site_packages = install_negative_environment(clean_room["python"], universe, refused)
    try:
        for name in sorted(declared_console_scripts()):
            completed = _installed(clean_room, name, "--help")
            refused_here = _blocker_refusals(completed.stderr)
            assert not refused_here, (name, refused_here, completed.stderr)
            assert completed.returncode == 0, (name, completed.returncode, completed.stderr)
            assert "usage" in (completed.stdout + completed.stderr).lower(), name
    finally:
        remove_negative_environment(site_packages)


def test_installed_package_serves_the_modules_and_the_resources(clean_room):
    """The import and the packaged resources come from this installation."""
    probe = (
        "import importlib.resources, json, os, sys\n"
        "import company_wiki\n"
        "print(company_wiki.__file__)\n"
        "print(json.dumps(sorted(sys.path)))\n"
        "print(os.getcwd())\n"
        "raw = importlib.resources.files("
        "'company_wiki.source_contract.schemas').joinpath("
        "'evidence_span.v1.schema.json').read_text(encoding='utf-8')\n"
        "print(json.dumps({'bytes': len(raw.encode('utf-8')),"
        " 'keys': sorted(json.loads(raw))}))\n"
    )
    completed = run_process(
        [str(clean_room["python"]), "-B", "-c", probe],
        cwd=clean_room["cwd"], env=clean_environment(clean_room["cwd"]),
    )
    assert completed.returncode == 0, completed.stderr
    lines = completed.stdout.splitlines()
    installed_module = Path(lines[0]).resolve()
    assert installed_module.is_relative_to(clean_room["venv"].resolve()), installed_module
    assert "site-packages" in installed_module.parts
    assert Path(lines[2]).resolve() == clean_room["cwd"].resolve(), lines[2]
    entries = json.loads(lines[1])
    venv = clean_room["venv"].resolve()
    leaked = [
        entry for entry in entries if entry
        and not Path(entry).resolve().is_relative_to(venv)
        and _serves_a_checkout(entry)
    ]
    assert not leaked, (leaked, entries)
    schema = json.loads(lines[3])
    assert schema["bytes"] > 0, schema
    assert "$schema" in schema["keys"], schema


def _serves_a_checkout(entry: str) -> bool:
    """Whether a path could serve this project's code from a checkout.

    The reviewed worktree is only one of them: the host may carry an editable
    install of the same project that points at a different directory, and
    that directory would be just as able to serve the code under test.  The
    path under the disposable install itself is not a checkout.
    """
    try:
        resolved = Path(entry).resolve()
    except OSError:
        return False
    if not resolved.is_dir():
        return False
    if resolved.is_relative_to(repository_root().resolve()):
        return True
    return (resolved / "company_wiki" / "__init__.py").is_file()


def test_installed_source_read_returns_the_verified_bytes(clean_room):
    """A local source version is read through the installed command."""
    from support.narrative_batch_fixtures import prepare_source_catalog

    data = clean_room["root"] / "data" / "read"
    data.mkdir(parents=True, exist_ok=True)
    state = prepare_source_catalog(data, one_source=True)
    try:
        config = _public_catalog_config(state)
        reference, _language, _kind = next(iter(state.indexed.values()))
        completed = _installed(
            clean_room, "company-wiki-source-read",
            "--config", str(config),
            "--document-id", reference.document_id,
            "--source-id", reference.source_id,
            "--content-sha256", reference.content_sha256,
            binary=True,
        )
        assert completed.returncode == 0, completed.stderr
        expected = state.raw_paths["call-en.txt"].read_bytes()
        assert completed.stdout == expected
        receipt = json.loads(completed.stderr.decode("utf-8").strip().splitlines()[-1])
        assert receipt["schema_version"] == READ_RECEIPT_SCHEMA_VERSION
        assert receipt["status"] == "ok"
        assert receipt["content_sha256"] == reference.content_sha256
        assert receipt["byte_size"] == len(expected)
        # The stored original is immutable: reading it does not rewrite it.
        assert hashlib.sha256(expected).hexdigest() == reference.content_sha256
    finally:
        state.catalog.close()


def test_installed_source_read_refusal_keeps_its_published_code(clean_room):
    """An invalid request is refused with the published structured error."""
    from support.narrative_batch_fixtures import prepare_source_catalog

    data = clean_room["root"] / "data" / "refusal"
    data.mkdir(parents=True, exist_ok=True)
    state = prepare_source_catalog(data, one_source=True)
    try:
        config = _public_catalog_config(state)
        reference, _language, _kind = next(iter(state.indexed.values()))
        common = (
            "--config", str(config),
            "--document-id", reference.document_id,
            "--source-id", reference.source_id,
        )
        unknown = _installed(
            clean_room, "company-wiki-source-read", *common,
            "--content-sha256", "0" * 64,
        )
        assert unknown.returncode == 2, (unknown.returncode, unknown.stderr)
        receipt = json.loads(unknown.stderr.strip().splitlines()[-1])
        assert receipt["schema_version"] == READ_RECEIPT_SCHEMA_VERSION
        assert receipt["reason"] in READ_REFUSAL_REASONS, receipt
        assert receipt["status"] in {"unavailable", "blocked", "not_found"}, receipt
        assert unknown.stdout == ""

        malformed = _installed(
            clean_room, "company-wiki-source-read", *common,
            "--content-sha256", "not-a-digest",
        )
        assert malformed.returncode == 2, (malformed.returncode, malformed.stderr)
        refusal = json.loads(malformed.stderr.strip().splitlines()[-1])
        assert refusal["schema_version"] == READ_RECEIPT_SCHEMA_VERSION
        assert refusal["status"] == "blocked", refusal
        assert refusal["reason"] == "invalid_request", refusal
    finally:
        state.catalog.close()


def test_installed_source_read_failure_survives_the_original_process(clean_room):
    """The installed operator reads the original cause without rerunning the source read."""
    root = clean_room["root"] / "cold-read"
    run_id = "installed-source-read"
    attempt_id = "missing-catalog-config"
    environment = clean_environment(
        clean_room["cwd"], LOCALAPPDATA=str(root), XDG_STATE_HOME=str(root),
        RESEARCH_FEEDBACK_DIR=str(root / "observations"),
    )
    missing_config = root / "missing.json"
    refused = _installed(
        clean_room, "company-wiki-source-read",
        "--config", str(missing_config), "--document-id", "fixture-document",
        "--source-id", "fixture-source", "--content-sha256", "a" * 64,
        env={**environment, "RESEARCH_FEEDBACK_RUN_ID": run_id,
             "RESEARCH_FEEDBACK_ATTEMPT_ID": attempt_id},
    )
    assert (refused.returncode, refused.stdout) == (2, "")
    receipt = json.loads(refused.stderr)
    assert (receipt["reason"], receipt["schema_version"], receipt["status"]) == (
        "reader_unavailable", READ_RECEIPT_SCHEMA_VERSION, "unavailable",
    )

    trace_command = [
        str(clean_room["python"]), "-I", "-m", "company_wiki.runtime_trace",
        "--run-id", run_id, "--attempt-id",
    ]
    cold = run_process([*trace_command, attempt_id], cwd=clean_room["cwd"], env=environment)
    assert (cold.returncode, cold.stderr) == (0, ""), cold.stderr
    trace = json.loads(cold.stdout)
    assert (trace["status"], trace["run_id"], trace["attempt_id"]) == (
        "available", run_id, attempt_id,
    )
    diagnostic, = trace["diagnostics"]
    assert (diagnostic["owner"], diagnostic["step_id"], diagnostic["run_id"],
            diagnostic["attempt_id"], diagnostic["reason"]) == (
        "company-wiki", "source-read", run_id, attempt_id, receipt["reason"],
    )
    assert any(cause["type"] == "FileNotFoundError" for cause in diagnostic["exceptions"])
    assert any(
        event["step"] == "failure" and event["operation"] == "source-read" and event["attempt_id"] == attempt_id
        for event in trace["events"]
    )
    other = run_process(
        [*trace_command, "other-attempt"], cwd=clean_room["cwd"], env=environment,
    )
    assert (other.returncode, other.stderr) == (0, ""), other.stderr
    unrelated = json.loads(other.stdout)
    assert unrelated["status"] == "not_found"
    assert unrelated["events"] == unrelated["diagnostics"] == []
    assert not missing_config.exists()



def test_installed_base_narrative_read_replays_verified_txt_bytes(clean_room):
    """Read the already published TXT artifact without loading optional parsers."""
    from support.narrative_transport_fixture import published_fixture

    requirements = base_requirements(clean_room["wheel"])
    allowed = import_names_of(requirement_closure(requirements)) | {"company_wiki"}
    refused = set(blocked_import_names(allowed))
    assert "lxml" in refused, "the host must actually deny the optional XML backend"
    site_packages = install_negative_environment(clean_room["python"], allowed, refused)
    seed_root = clean_room["root"] / "base-narrative"
    seed_root.mkdir()
    profile = clean_room["root"] / "base-narrative-profile"
    environment = clean_environment(profile)

    try:
        with published_fixture(seed_root, kind="txt") as fixture:
            database = fixture.catalog.store.database_path
            protected = {
                path: path.read_bytes()
                for path in (database, fixture.raw_path, *fixture.root.rglob("*-wal"))
            }

            def invoke(operation, payload):
                return run_process(
                    [str(console_script(clean_room["python"], "company-wiki-narrative-read")),
                     "--config", str(fixture.config_path), "--operation", operation],
                    cwd=clean_room["cwd"], env=environment, binary=True,
                    input_data=json.dumps(payload).encode("utf-8"),
                )

            referenced = invoke("reference", {
                "schema_version": "narrative-reference-request/1",
                "source_ref": fixture.source_ref.to_dict(),
            })
            assert referenced.returncode == 0, (
                referenced.stderr, _diagnostic_refusals({"cwd": profile}, set()),
            )
            reference = json.loads(referenced.stdout)
            assert reference["source_ref"] == fixture.source_ref.to_dict()
            assert json.loads(referenced.stderr)["status"] == "metadata_only"

            result = invoke("read", {
                "schema_version": "narrative-read-request/1",
                "narrative_ref": reference, "as_of_date": "2026-09-01",
                "expected_source": fixture.expected_source,
            })
            assert result.returncode == 0, result.stderr
            assert result.stdout == fixture.payload
            assert hashlib.sha256(result.stdout).hexdigest() == reference["artifact_sha256"]
            receipt = json.loads(result.stderr)
            assert receipt["schema_version"] == "narrative-read-receipt/1"
            assert receipt["replay_status"] == "verified"
            assert receipt["narrative_ref"] == reference
            assert {path: path.read_bytes() for path in protected} == protected
    finally:
        remove_negative_environment(site_packages)



def test_installed_narrative_batch_replays_the_same_run_offline(
    clean_room, loopback_model_server,  # noqa: F811 - pytest fixture
):
    """A finite summary batch completes offline and replays without paying twice.

    The batch reads its document-work ceiling from deployment configuration:
    the test synthesizes the deployment's budget policy next to the clean room
    and points the published environment variable at it, because the ceiling
    is deployment configuration and never package data.  A plain install
    without that configuration cannot run the batch at all — that gap belongs
    to the configuration owner and is recorded separately, not hidden here.
    """
    from company_wiki.automation.models import RuntimeState
    from company_wiki.automation.narrative_batch_request import NarrativeBatchRequest
    from company_wiki.automation.policy import PolicyConfig
    from company_wiki.automation.registry import create_default_registry
    from company_wiki.automation.scheduler import AutomationScheduler
    from company_wiki.automation.store import AutomationStore
    from support.narrative_batch_fixtures import foreign_ready_jobs

    data = clean_room["root"] / "data" / "batch"
    data.mkdir(parents=True, exist_ok=True)
    state = prepare_source_catalog(data, one_source=True)
    store = AutomationStore(data / "automation.db")
    try:
        store.set_runtime_gate(RuntimeState.ENABLED, updated_at="2026-09-28T22:00:00Z")
        foreign_ready_jobs(state, store, AutomationScheduler(
            store, create_default_registry(),
            PolicyConfig(allow_llm=True, allow_network=True),
        ))
        store.set_runtime_gate(RuntimeState.PAUSED, updated_at="2026-09-28T22:00:00Z")
        config = _public_catalog_config(state)
        references = [reference for reference, _l, _k in state.indexed.values()]
        request = NarrativeBatchRequest.from_dict({
            "schema_version": "narrative-batch-request/1", "run_id": "installed-acceptance",
            "sources": [{"schema_version": r.schema_version, "document_id": r.document_id,
                         "source_id": r.source_id, "content_sha256": r.content_sha256,
                         "byte_size": r.byte_size, "mime_type": r.mime_type} for r in references],
            "profile": "P2", "max_seconds": 60, "max_tokens": 200_000, "max_cost_usd": "2",
            "model": {"model_id": "stub-model", "endpoint": loopback_model_server.endpoint,
                      "api_key_env": KEY_ENV, "max_output_tokens": 400,
                      "timeout_seconds": 5, "allow_local_http": True},
            "pricing": {"version": "fixture-price/1",
                        "input_micro_usd_per_million_tokens": 1_000_000,
                        "output_micro_usd_per_million_tokens": 2_000_000},
        })
        request_path = data / "request.json"
        request_path.write_text(json.dumps(request.to_dict(), ensure_ascii=False), encoding="utf-8")
        budget = _budget_policy(clean_room)
        env = clean_environment(
            clean_room["cwd"], COMPANY_WIKI_BUDGET_CONFIG=str(budget),
            **{KEY_ENV: os.environ[KEY_ENV]},
        )
        command = (
            "company-wiki-narrative-batch",
            "--project-root", str(data),
            "--catalog-config", str(config),
            "--automation-db", str(store.db_path),
            "--work-dir", str(data / "run-work"),
            "--request", str(request_path),
        )
        first = _installed(clean_room, *command, env=env)
        assert first.returncode == 0, (first.returncode, first.stderr)
        result = json.loads(first.stdout.strip().splitlines()[-1])
        assert result["status"] == "completed", result
        assert result["documents"][0]["artifact_ref"] is not None, result
        assert result["budget"]["tokens"] > 0, result
        assert len(loopback_model_server.requests) == 1, loopback_model_server.requests

        replay = _installed(clean_room, *command, env=env)
        assert replay.returncode == 0, (replay.returncode, replay.stderr)
        repeated = json.loads(replay.stdout.strip().splitlines()[-1])
        assert repeated["documents"] == result["documents"], repeated
        assert repeated["budget"] == result["budget"], repeated
        # The replay is served by the stored run: the provider is not paid twice.
        assert len(loopback_model_server.requests) == 1, loopback_model_server.requests
    finally:
        state.catalog.close()


def _refused_modules(text: str) -> set[str]:
    """The distributions a negative environment refused, read from the failure.

    The same refusal reaches the wire as ``ImportError: <message>`` and the
    diagnostic channel as the bare message, so both forms are recognised.  A
    plain absent-module message counts as well: in the base-only environment
    that is exactly an undeclared dependency, which is the thing this proof
    must catch.
    """
    refused = set()
    for line in text.splitlines():
        marker = "optional dependency outside the declared install: "
        if marker in line:
            name = line.split(marker, 1)[1].strip().strip("'\"")
            if name:
                refused.add(name)
        missing = _MISSING_MODULE.search(line)
        if missing:
            refused.add(missing.group(1).split(".")[0])
    return refused


def _blocker_refusals(text: str) -> set[str]:
    """Only the negative environment's own refusals, nothing else.

    Used where the environment is expected to provide everything a command
    declares: a command that reports a handled import error for an absent
    module is not a refusal of this proof, and counting it would turn the
    proof against its own host instead of against the package.
    """
    refused = set()
    for line in text.splitlines():
        marker = "optional dependency outside the declared install: "
        if marker in line:
            name = line.split(marker, 1)[1].strip().strip("'\"")
            if name:
                refused.add(name)
    return refused


def _diagnostic_state(clean_room) -> set[str]:
    """The diagnostic receipts the clean room has already produced."""
    observations = (
        clean_room["cwd"] / ".local" / "state" / "company-wiki" / "observations"
    )
    if not observations.is_dir():
        return set()
    return {path.name for path in observations.glob("*.diagnostic.json")}


def _diagnostic_refusals(clean_room, before: set[str]) -> set[str]:
    """The refusals a command recorded off the wire.

    A machine-stderr command keeps its terminal failure out of stderr by
    design, so its refusal is read from the diagnostic channel the command
    itself writes under its own home directory.
    """
    observations = (
        clean_room["cwd"] / ".local" / "state" / "company-wiki" / "observations"
    )
    if not observations.is_dir():
        return set()
    refused: set[str] = set()
    for path in sorted(observations.glob("*.diagnostic.json")):
        if path.name in before:
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        for exception in payload.get("exceptions", []):
            for message in exception.get("messages", []):
                refused |= _refused_modules(str(message))
    return refused


def _public_catalog_config(state) -> Path:
    """Place the catalog config where a public reader infers the project root."""
    config = state.root / "config" / "catalog.json"
    config.parent.mkdir(exist_ok=True)
    config.write_bytes(state.config_path.read_bytes())
    return config


def _budget_policy(clean_room) -> Path:
    """Synthesize the deployment's budget policy next to the acceptance data.

    The ceiling is deployment configuration and never package data, so an
    installed package is pointed at it through the published environment
    variable instead of through a path inside the wheel.  The values mirror
    the repository's own budget contract and are written by that contract's
    fixture, so the proof neither reads nor depends on a production file.
    """
    from unit.test_resource_budget_policy import write_policy

    return write_policy(clean_room["root"] / "data", name="resource_budget.yaml")


def _optional_requirements(wheel: Path) -> list[set[str]]:
    """The wheel's declared extras, read with the same parsed requirements."""
    return optional_requirements(wheel)


def _declared_extra_import_names(wheel: Path) -> set[str]:
    """The import names the project's optional extras provide.

    The closure is tolerant here: an optional family the host does not have
    installed cannot be the reason a command refuses to start, so its absence
    says nothing about the project.
    """
    declared: set[str] = set()
    for group in _optional_requirements(wheel):
        declared |= group
    return import_names_of(requirement_closure(sorted(declared), strict=False))
