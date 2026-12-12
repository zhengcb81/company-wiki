"""Select one PR's local tests or reuse a verified release workflow on GitHub."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen

from .changed_unit_tests import select_unit_tests
from .ci_selection import parse_shard
from .pytest_scratch import PARENT_BASETEMP_ENV, short_scratch_root

_WINDOWLESS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def planning_file(path: str) -> bool:
    # docs also contains schemas, prompts, fixtures and scripts. Only the
    # planning package and prose are free of release inputs.
    return ("/" not in path or path.startswith((".planning/", "docs/"))) and (
        Path(path).suffix in {".md", ".rst", ".adoc"}
    )


def module_targets(root: Path, paths: set[str]) -> list[str]:
    changes = {p for p in paths if not planning_file(p)}
    if not changes:
        return []
    # Preserve known direct and transitive consumers. The old selector returns
    # tests/unit as the *release* fallback when no local consumer is provable.
    python_changes = {p for p in changes if p.endswith(".py")}
    files = select_unit_tests(root, python_changes, known_only=True)[0] if python_changes else []
    selected = {p for p in files if (root / p).is_file()}
    for path in changes:
        if path.startswith((".github/", ".githooks/")) or path == ".pre-commit-config.yaml":
            selected.update(("tests/unit/test_commit_policy.py", "tests/unit/test_pre_push_gate.py",
                             "tests/unit/test_ci_batch.py"))
        if path.startswith("tools/feedback_loop/"):
            selected.update(("tests/contract/test_redaction_compliance.py",
                             "tests/contract/test_s6_observation_boundary.py"))
        if path == ".github/workflows/source-system.yml" or path.startswith(
            ("integration/", "tools/run_source_system_tests")
        ):
            selected.add("tests/unit/test_source_system_runner_scope.py")
        if path.startswith(("config/", "config.yaml", "config_template.json")):
            selected.add("tests/test_config_doctor.py")
        if path.startswith(("requirements", "uv.lock", "pyproject.toml")):
            selected.add("tests/unit/test_runtime_dependencies.py")
        if path.startswith("tools/anti_trick_gate_spec/"):
            selected.update(p.relative_to(root).as_posix()
                            for p in (root / "tools/anti_trick_gate_spec/tests").glob("test_*.py"))
        if path.startswith("src/company_wiki/"):
            package = path.split("/")[2]
            owner_tests = root / "tests" / package
            if owner_tests.is_dir():
                selected.update(p.relative_to(root).as_posix() for p in owner_tests.rglob("test_*.py"))
    if not selected:
        selected.add("tests/contract/test_module_owner_isolation.py")
    return sorted(selected)


def module_runners(root: Path, paths: set[str]) -> list[str]:
    windows_terms = ("windows_native", "win32", "os.name == \"nt\"", "os.name == 'nt'",
                     "CREATE_NO_WINDOW", "WinDLL")
    for name in paths:
        path = root / name
        if "windows" in name.lower() or name.endswith((".bat", ".ps1", ".cmd")):
            return ["ubuntu-latest", "windows-latest"]
        if path.is_file() and name.endswith(".py"):
            content = path.read_text(encoding="utf-8-sig")
            if any(term in content for term in windows_terms):
                return ["ubuntu-latest", "windows-latest"]
    return ["ubuntu-latest"]


def prepare_module(base: str) -> None:
    # Compare only the PR, even when its target branch has advanced.
    fork = subprocess.check_output(["git", "merge-base", base, "HEAD"], text=True).strip()
    subprocess.run(["git", "diff", "--check", fork, "HEAD"], check=True)
    changed = subprocess.check_output(["git", "diff", "--no-renames", "--name-only", "-z", fork, "HEAD"])
    paths = {os.fsdecode(p) for p in changed.split(b"\0") if p}
    selected = module_targets(Path.cwd(), paths)
    if dest := os.environ.get("GITHUB_OUTPUT"):
        with Path(dest).open("a", encoding="utf-8") as stream:
            print(f"run={'true' if selected else 'false'}", file=stream)
            print(f"targets={json.dumps(selected)}", file=stream)
            print(f"runners={json.dumps(module_runners(Path.cwd(), paths | set(selected)))}", file=stream)
    if not selected:
        print("Documentation-only change; diff check passed.")
    else:
        print("Related test files:", *selected, sep="\n", flush=True)


def run_module() -> int:
    import pytest

    # Pop CWP_TARGETS before pytest runs: large PRs can exceed Windows'
    # 32,767-char per-variable limit, which breaks tests that snapshot/restore
    # os.environ (e.g. synthetic_environment -> os.environ.update(original)).
    selected = json.loads(os.environ.pop("CWP_TARGETS"))
    if not selected:
        return 0
    policy = json.loads(Path(".github/ci-test-policy.json").read_text(encoding="utf-8"))
    native = policy["platforms"]["windows" if os.name == "nt" else "linux"]["markexpr"]
    special = " or ".join(policy["suites"].values())
    marks = f"({native}) and not ({special})"
    if "p4_fixture" in policy.get("suites", {}).values():
        # P4's conftest installs a process-wide socket guard in pytest_sessionstart
        # before -m filtering runs; skip its directory when p4_fixture is deferred.
        non_p4 = [
            path
            for path in selected
            if not path.replace("\\", "/").startswith("tests/integration/test_p4_contract/")
        ]
        if not non_p4:
            print(f"All {len(selected)} selected cases belong to a release fixture or another platform.")
            return 0
        selected = non_p4
    class Deferred:
        count = 0

        def pytest_deselected(self, items):
            self.count += len(items)

    deferred = Deferred()
    use_xdist = (
        len(selected) >= 4
        and importlib.util.find_spec("xdist") is not None
        and os.environ.get("PYTEST_DISABLE_PLUGIN_AUTOLOAD") != "1"
    )
    pytest_args = ["-q", "-m", marks]
    if use_xdist:
        workers = "2" if os.name == "nt" else "auto"
        pytest_args.extend(["-n", workers, "--dist=loadfile"])
    pytest_args.extend(["--", *selected])
    result = pytest.main(pytest_args, plugins=[deferred])
    if result == pytest.ExitCode.NO_TESTS_COLLECTED and use_xdist and not deferred.count:
        # xdist performs collection inside workers; confirm deselections locally.
        pytest.main(["--collect-only", "-q", "-m", marks, "--", *selected], plugins=[deferred])
    if result == pytest.ExitCode.NO_TESTS_COLLECTED and deferred.count:
        print(f"All {deferred.count} selected cases belong to a release fixture or another platform.")
        return 0
    return int(result)


def discover_release_files(root: Path, roots: list[str], *, exclude_p4: bool = True) -> list[str]:
    files: set[str] = set()
    for rel_root in roots:
        base = root / rel_root
        if not base.is_dir():
            continue
        for candidate in base.rglob("test_*.py"):
            if "__pycache__" in candidate.parts:
                continue
            rel = candidate.relative_to(root).as_posix()
            if exclude_p4 and rel.startswith("tests/integration/test_p4_contract/"):
                continue
            files.add(rel)
    return sorted(files)


def shard_files(files: list[str], shard: tuple[int, int]) -> list[str]:
    index, count = shard
    if count <= 1:
        return list(files)
    return [
        path for path in files
        if int.from_bytes(hashlib.sha256(path.encode("utf-8")).digest()[:8], "big") % count == index
    ]


def _exec_pytest_manifest(manifest_path: Path) -> int:
    import pytest

    payload = json.loads(manifest_path.read_text(encoding="utf-8"))

    class Deferred:
        count = 0

        def pytest_deselected(self, items):
            self.count += len(items)

    deferred = Deferred()
    result = pytest.main(payload["args"], plugins=[deferred])
    if result == pytest.ExitCode.NO_TESTS_COLLECTED and payload.get("use_xdist") and not deferred.count:
        pytest.main(
            ["--collect-only", "-q", "-m", payload["marks"], "--", *payload["files"]],
            plugins=[deferred],
        )
    if result == pytest.ExitCode.NO_TESTS_COLLECTED and deferred.count:
        print(f"All {deferred.count} selected cases belong to a release fixture or another platform.")
        return 0
    return int(result)


def run_release(suite: str = "native", shard: tuple[int, int] = (0, 1)) -> int:
    root = Path.cwd()
    policy = json.loads((root / ".github/ci-test-policy.json").read_text(encoding="utf-8"))
    platform = "windows" if os.name == "nt" else "linux"
    selection = policy["platforms"][platform]
    native = selection["markexpr"]
    suites = policy.get("suites", {})
    autoload_disabled = os.environ.get("PYTEST_DISABLE_PLUGIN_AUTOLOAD") == "1"
    if suite == "native":
        special = " or ".join(suites.values())
        marks = f"({native}) and not ({special})" if special else native
        exclude_p4 = "p4_fixture" in suites.values()
        files = shard_files(
            discover_release_files(root, selection["roots"], exclude_p4=exclude_p4),
            shard,
        )
        use_xdist = (
            len(files) >= 4
            and importlib.util.find_spec("xdist") is not None
            and not autoload_disabled
        )
    else:
        if suite not in suites:
            raise ValueError(f"Unknown release suite: {suite!r}")
        marks = f"({native}) and ({suites[suite]})"
        suite_roots = (
            ["tests/integration/test_p4_contract"]
            if suite == "p4"
            else selection["roots"]
        )
        files = shard_files(
            discover_release_files(root, suite_roots, exclude_p4=False),
            shard,
        )
        use_xdist = False
    if not files:
        print(f"No test files matched suite={suite} shard={shard[0]}/{shard[1]}.")
        return 0
    pytest_args = ["-q", "--tb=short", "-m", marks]
    if not autoload_disabled and importlib.util.find_spec("pytest_timeout") is not None:
        pytest_args.append("--timeout=180")
    if use_xdist:
        workers = "2" if os.name == "nt" else "auto"
        pytest_args.extend(["-n", workers, "--dist=loadfile"])
    scratch_parent = short_scratch_root(root)
    with TemporaryDirectory(prefix=".cwci-", dir=scratch_parent) as scratch:
        basetemp = str(Path(scratch) / "t")
        manifest = Path(scratch) / "pytest-args.json"
        manifest.write_text(
            json.dumps(
                {
                    "marks": marks,
                    "use_xdist": use_xdist,
                    "files": files,
                    "args": [*pytest_args, "--basetemp", basetemp, "--", *files],
                },
                ensure_ascii=True,
            ),
            encoding="utf-8",
        )
        repo_root = str(Path(__file__).resolve().parents[1])
        child_env = {**os.environ, PARENT_BASETEMP_ENV: basetemp}
        existing_pp = child_env.get("PYTHONPATH", "")
        if repo_root not in existing_pp.split(os.pathsep):
            child_env["PYTHONPATH"] = f"{repo_root}{os.pathsep}{existing_pp}" if existing_pp else repo_root
        completed = subprocess.run(
            [sys.executable, "-B", "-m", "tools.ci_batch", "_exec-pytest", str(manifest)],
            env=child_env,
            stdin=subprocess.DEVNULL,
            creationflags=_WINDOWLESS,
        )
        return completed.returncode


def input_key(tree: bytes, peers: list[str]) -> str:
    if any(not re.fullmatch(r"[0-9a-f]{40}", pin) for pin in peers):
        raise ValueError("Cross-repository releases need immutable full commit SHAs.")
    digest = hashlib.sha256()
    for row in sorted(filter(None, tree.split(b"\0"))):
        if not planning_file(os.fsdecode(row.split(b"\t", 1)[1])):
            digest.update(row + b"\0")
    for sha in peers:
        digest.update(b"peer=" + sha.encode("ascii") + b"\0")
    return digest.hexdigest()


def github_json(endpoint: str):
    repo = os.environ["GITHUB_REPOSITORY"]
    api = os.environ["GITHUB_API_URL"]
    url = f"{api}/repos/{repo}/{endpoint}"
    request = Request(url, headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
                                    "Accept": "application/vnd.github+json"})
    with urlopen(request, timeout=15) as response:
        return json.load(response)


def api_pages(endpoint: str, key: str):
    separator = "&" if "?" in endpoint else "?"
    page = 1
    while True:
        items = github_json(f"actions/{endpoint}{separator}per_page=100&page={page}")[key]
        yield from items
        if len(items) < 100:
            return
        page += 1


def matches_revision(sha: str, peers: list[str], key: str) -> bool:
    if sha == os.environ["GITHUB_SHA"]:
        return True
    tree = github_json(f"git/trees/{sha}?recursive=1")
    if tree.get("truncated", True):
        return False
    rows = (f"{item['mode']} {item['type']} {item['sha']}\t{item['path']}".encode("utf-8")
            for item in tree["tree"] if item["type"] != "tree")
    return input_key(b"\0".join(rows), peers) == key


def previous_release(workflow: str, key: str, peers: list[str], pages=api_pages, matches=matches_revision) -> str:
    runs = pages(f"workflows/{workflow}/runs?event=workflow_dispatch&status=success", "workflow_runs")
    for run in runs:
        # A module check, a PR, and a successful reuse-only workflow never
        # become the source of a new release receipt.
        if run["event"] != "workflow_dispatch" or run["conclusion"] != "success":
            continue
        if (run.get("head_repository") or {}).get("full_name") != os.environ["GITHUB_REPOSITORY"]:
            continue
        if any(job["name"] == f"Verified release {key}" and job["conclusion"] == "success"
               for job in pages(f"runs/{run['id']}/jobs?filter=latest", "jobs")):
            if matches(run["head_sha"], peers, key):
                return run["html_url"]
    return ""


def release_plan(workflow: str, peers: list[str]) -> None:
    tree = subprocess.check_output(["git", "ls-tree", "-rz", "HEAD"])
    key = input_key(tree, peers)
    try:
        prior = previous_release(workflow, key, peers)
    except OSError as exc:
        print(f"::warning::Release history unavailable ({type(exc).__name__}); running this batch.")
        prior = ""
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        print(f"key={key}\nrun={'false' if prior else 'true'}", file=output)
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as summary:
        print(f"Reusing verified release {prior}" if prior else f"Testing release inputs `{key}`.", file=summary)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    module = commands.add_parser("module")
    module.add_argument("base")
    commands.add_parser("run-module")
    run_rel = commands.add_parser("run-release")
    run_rel.add_argument("--suite", default="native")
    run_rel.add_argument("--shard", metavar="SHARD/COUNT", type=parse_shard, default=(0, 1))
    exec_pytest = commands.add_parser("_exec-pytest")
    exec_pytest.add_argument("manifest", type=Path)
    plan = commands.add_parser("release")
    plan.add_argument("workflow", choices=["ci.yml", "source-system.yml"])
    plan.add_argument("peers", nargs="*")
    args = parser.parse_args()
    if args.mode == "module":
        prepare_module(args.base)
    elif args.mode == "run-module":
        return run_module()
    elif args.mode == "run-release":
        return run_release(args.suite, args.shard)
    elif args.mode == "_exec-pytest":
        return _exec_pytest_manifest(args.manifest)
    else:
        release_plan(args.workflow, args.peers)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
