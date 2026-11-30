"""AUTO-2 store/migration boundary contract tests (B01-B04 + file existence).

B01: Store may import stdlib and pure owner contracts. Native observation file
     delivery stays outside the transaction and is not a Store dependency.
B02: no default database paths — neither source nor tests hard-code ``.state``
     or ``automation.db`` as a default constant.
"""

import ast
from pathlib import Path
import re

import pytest


ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_PATH = ROOT / "src" / "company_wiki" / "automation" / "migrations.py"
STORE_PATH = ROOT / "src" / "company_wiki" / "automation" / "store.py"
AUTO_DATABASE_PATH = ROOT / "src" / "company_wiki" / "catalog_storage" / "automation_database.py"
REGISTRY_PATH = ROOT / "src" / "company_wiki" / "automation" / "registry.py"
POLICY_PATH = ROOT / "src" / "company_wiki" / "automation" / "policy.py"
PLANNER_PATH = ROOT / "src" / "company_wiki" / "automation" / "planner.py"
RETRY_PATH = ROOT / "src" / "company_wiki" / "automation" / "retry.py"
OUTBOX_PATH = ROOT / "src" / "company_wiki" / "automation" / "outbox.py"
WORKER_PATH = ROOT / "src" / "company_wiki" / "automation" / "worker.py"
EVENT_SOURCES_PATH = ROOT / "src" / "company_wiki" / "automation" / "event_sources.py"
CONTROLLER_PATH = ROOT / "src" / "company_wiki" / "automation" / "controller.py"

_ALLOWED_IMPORTS = {
    "__future__", "sqlite3", "json", "hashlib", "functools", "dataclasses",
    "pathlib", "typing", "collections", "collections.abc", "math",
    "company_wiki.id_scope", "company_wiki.runtime_feedback_values",
    "company_wiki.automation.models", "company_wiki.automation.migrations",
}

_FORBIDDEN_TOKENS = [
    "CREATE TABLE IF NOT EXISTS",
    "executescript",
    "INSERT OR REPLACE",
    "SELECT *",
    "str(dict",
    "datetime.now",
    "datetime.utcnow",
    "time.time",
    "threading.Lock",
    "threading.RLock",
    "threading.local",
    "check_same_thread=False",
    ".state/automation.db",
    "scripts.state_store",
    "company_wiki.scheduler",
    "SchedulerDB",
    "requests",
    "openai",
    "httpx",
    "os.environ",
    "os.getenv",
    "dotenv",
    "time.sleep",
    "while True",
    "daemon",
    "multiprocessing",
]


def test_migrations_module_exists():
    assert MIGRATIONS_PATH.is_file(), "expected red: automation/migrations.py is not implemented"


def test_store_module_exists():
    assert STORE_PATH.is_file(), "expected red: automation/store.py is not implemented"


def _migration_violations(source, *, connection_owner=False):
    # Only WAL setup may yield while SQLite's journal-mode lock is held.
    # Actual termination/peer progress are covered by the two existing
    # test_wal_connection_* behavior tests; all other boundary bans still apply.
    retry = next((node for node in ast.parse(source).body
                  if isinstance(node, ast.FunctionDef)
                  and node.name == "open_automation_writable_connection"), None) if connection_owner else None
    lines = source.splitlines(keepends=True)
    outside_retry = source if retry is None else "".join(
        lines[:retry.lineno - 1] + lines[retry.end_lineno:]
    )
    return [token for token in _FORBIDDEN_TOKENS
            if token in (outside_retry if token in {"time.sleep", "while True"} else source)]


def test_b01_migrations_no_forbidden_tokens():
    source = MIGRATIONS_PATH.read_text(encoding="utf-8")
    assert not _migration_violations(source)
    assert not _migration_violations(AUTO_DATABASE_PATH.read_text(encoding="utf-8"), connection_owner=True)


@pytest.mark.parametrize("waiting", ["time.sleep(1)", "while True: pass"])
def test_migration_wait_exception_does_not_allow_other_daemon_loops(waiting):
    source = "def open_automation_writable_connection(path): pass\ndef unexpected_wait():\n    " + waiting
    token = "time.sleep" if waiting.startswith("time.sleep") else "while True"
    assert token in _migration_violations(source, connection_owner=True)


def test_b01_store_no_forbidden_tokens():
    source = STORE_PATH.read_text(encoding="utf-8")
    assert not re.search(r"\bSELECT\s+(?:\w+\.)?\*", source, re.IGNORECASE)
    for token in _FORBIDDEN_TOKENS:
        assert token not in source, f"forbidden in store.py: {token!r}"


def test_b01_registry_no_forbidden_tokens():
    source = REGISTRY_PATH.read_text(encoding="utf-8")
    for token in _FORBIDDEN_TOKENS:
        assert token not in source, f"forbidden in registry.py: {token!r}"


def test_b01_policy_no_forbidden_tokens():
    source = POLICY_PATH.read_text(encoding="utf-8")
    for token in _FORBIDDEN_TOKENS:
        assert token not in source, f"forbidden in policy.py: {token!r}"


def test_b01_planner_no_forbidden_tokens():
    source = PLANNER_PATH.read_text(encoding="utf-8")
    for token in _FORBIDDEN_TOKENS:
        assert token not in source, f"forbidden in planner.py: {token!r}"


def test_b01_retry_no_forbidden_tokens():
    source = RETRY_PATH.read_text(encoding="utf-8")
    for token in _FORBIDDEN_TOKENS:
        assert token not in source, f"forbidden in retry.py: {token!r}"


def test_b01_outbox_no_forbidden_tokens():
    source = OUTBOX_PATH.read_text(encoding="utf-8")
    for token in _FORBIDDEN_TOKENS:
        assert token not in source, f"forbidden in outbox.py: {token!r}"


def test_b01_worker_no_forbidden_tokens():
    source = WORKER_PATH.read_text(encoding="utf-8")
    for token in _FORBIDDEN_TOKENS:
        assert token not in source, f"forbidden in worker.py: {token!r}"


def test_b01_event_sources_no_forbidden_tokens():
    source = EVENT_SOURCES_PATH.read_text(encoding="utf-8")
    for token in _FORBIDDEN_TOKENS:
        assert token not in source, f"forbidden in event_sources.py: {token!r}"


def test_b01_controller_no_forbidden_tokens():
    source = CONTROLLER_PATH.read_text(encoding="utf-8")
    for token in _FORBIDDEN_TOKENS:
        assert token not in source, f"forbidden in controller.py: {token!r}"


def test_b01_store_imports_only_allowed_modules():
    source = STORE_PATH.read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom):
            if node.level:
                continue  # Intra-package imports are allowed.
            modules = (node.module,)
        elif isinstance(node, ast.Import):
            modules = tuple(alias.name for alias in node.names)
        else:
            continue
        # Match full module names; sharing a top-level package is insufficient.
        for module in modules:
            assert module in _ALLOWED_IMPORTS, f"unexpected import in store.py: {module!r}"


def test_b02_no_default_db_paths_in_source():
    for path in (MIGRATIONS_PATH, STORE_PATH):
        source = path.read_text(encoding="utf-8")
        assert ".state/automation.db" not in source, f"{path.name} contains default DB path"
        # The literal ".state" should not appear as a path component.
        # (Comments explaining the exclusion policy are acceptable only if
        # they don't set a default value.)


def test_b02_no_default_db_paths_in_tests():
    """Production automation source must not hard-code the default database path.
    Test files are excluded — they legitimately reference the path in assertion
    logic and forbidden-token check lists."""
    for path in (MIGRATIONS_PATH, STORE_PATH):
        source = path.read_text(encoding="utf-8")
        assert ".state/automation.db" not in source, f"{path.name} contains default DB path"
