"""Real-subprocess harness for the S6 Phase 5 offline seven-dimension E2E matrix.

Every helper here keeps the three Phase 5 invariants:

* the command under test is a **real child process** (``python -B -m <module>``
  or an installed console script), never an in-process call,
* network reachability is a **real TCP connection** to a
  ``127.0.0.1:0 ThreadingHTTPServer`` double, never a monkeypatched transport,
* all writable state lives under the caller's ``tmp_path``.

Platform differences are expressed as in-body branches; the suite installs no
conditionally-skipped case, because the offline CI policy allows zero runtime
skips and the platform marker budgets carry no headroom.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Iterator

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC = REPO_ROOT / "src"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
IS_WINDOWS = os.name == "nt"

_DROPPED_ENV = frozenset(
    {
        "OPENAI_API_KEY",
        "DEEPSEEK_API_KEY",
        "MINIMAX_API_KEY",
        "MIMO_API_KEY",
        "TAVILY_API_KEY",
        "COMPANY_WIKI_WRITE_MODE",
        "COMPANY_WIKI_LEGACY_WRITERS",
        "RESEARCH_FEEDBACK_TASK_ID",
        "RESEARCH_FEEDBACK_RUN_ID",
        # A pytest-only marker the product uses to stay quiet under test; the
        # child must behave exactly like an operator invocation.
        "PYTEST_CURRENT_TEST",
    }
)

SOURCE_CATALOG = "company_wiki.source_catalog.cli"
SOURCE_QUERY = "company_wiki.source_catalog.source_query_cli"
SOURCE_READ = "company_wiki.source_catalog.source_reader_cli"
SOURCE_EXPORT_V2 = "company_wiki.source_catalog.source_export_v2_cli"
COMPANY_SOURCES = "company_wiki.source_catalog.company_source_index_cli"
PROCESSED_DOCUMENT = "company_wiki.source_catalog.processed_document_cli"
CANONICAL_BROWSER = "company_wiki.source_catalog.public_canonical_browser_cli"
ANNOUNCEMENT_COLLECT = "company_wiki.source_catalog.announcement_cli"


def _is_dropped(name: str) -> bool:
    upper = name.upper()
    return (
        upper in _DROPPED_ENV
        or upper.endswith("_API_KEY")
        # The suite's own session redirects diagnostics; the child must resolve
        # the same default state root an operator invocation uses.
        or upper.startswith("RESEARCH_FEEDBACK_")
    )


def p5_environment(
    root: Path,
    *,
    extra: dict[str, str] | None = None,
    blank_user_home: bool = False,
    state_root: Path | None = None,
) -> dict[str, str]:
    """Hermetic child environment whose writable roots all sit under ``root``."""
    root = Path(root)
    home = root / "home"
    scratch = root / "tmp"
    state = Path(state_root) if state_root is not None else root / "state"
    for directory in (home, scratch, state):
        directory.mkdir(parents=True, exist_ok=True)
    environment = {key: value for key, value in os.environ.items() if not _is_dropped(key)}
    environment.update(
        {
            "PYTHONPATH": str(SRC),
            "PYTHONUTF8": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHON_DOTENV_DISABLED": "1",
            "COMPANY_WIKI_NETWORK": "blocked",
            "COMPANY_WIKI_REAL_LLM": "0",
            "NO_PROXY": "*",
            "TEMP": str(scratch),
            "TMP": str(scratch),
            "TMPDIR": str(scratch),
        }
    )
    if blank_user_home:
        # Present but blank: the configuration token resolver must report an
        # unavailable user profile instead of silently reading the host home.
        environment.update({"USERPROFILE": "", "HOME": "", "HOMEDRIVE": "", "HOMEPATH": ""})
    else:
        environment.update({"HOME": str(home), "USERPROFILE": str(home)})
        if IS_WINDOWS:
            text = str(home)
            environment.update({"HOMEDRIVE": text[:2], "HOMEPATH": text[2:]})
    if not IS_WINDOWS:
        environment.pop("HOMEDRIVE", None)
        environment.pop("HOMEPATH", None)
    environment["LOCALAPPDATA"] = str(state)
    environment["XDG_STATE_HOME"] = str(state)
    if extra:
        environment.update({key: str(value) for key, value in extra.items()})
    return environment


def run_module(
    module: str,
    argv: list[str],
    *,
    cwd: Path,
    environment: dict[str, str],
    stdin: bytes | None = None,
    timeout: int = 180,
) -> subprocess.CompletedProcess[bytes]:
    """Run one public module CLI as a real, windowless child process."""
    return subprocess.run(
        [sys.executable, "-B", "-m", module, *argv],
        cwd=str(cwd),
        env=environment,
        input=stdin,
        stdin=subprocess.DEVNULL if stdin is None else None,
        capture_output=True,
        timeout=timeout,
        check=False,
        creationflags=CREATE_NO_WINDOW,
    )


def decode(stream: bytes) -> str:
    return stream.decode("utf-8", "replace")


def json_stdout(done: subprocess.CompletedProcess[bytes]) -> Any:
    """Parse stdout as exactly one printable JSON document (protocol purity)."""
    text = decode(done.stdout)
    payloads = [line for line in text.splitlines() if line.strip()]
    assert len(payloads) == 1, f"stdout must carry exactly one JSON line, got {len(payloads)}: {text!r}"
    return json.loads(payloads[0])


def json_stderr_lines(done: subprocess.CompletedProcess[bytes]) -> list[Any]:
    """Every non-blank stderr line must be one complete JSON document."""
    parsed = []
    for line in decode(done.stderr).splitlines():
        if line.strip():
            parsed.append(json.loads(line))
    return parsed


def write_catalog_config(
    project_root: Path,
    roots: list[dict[str, Any]],
    *,
    catalog_dir: str = ".source_catalog",
    schema_version: str = "1.0",
    raw_text: str | None = None,
) -> Path:
    """Write a synthetic ``source_catalog.yaml``; production config is never used."""
    config_dir = Path(project_root) / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    path = config_dir / "source_catalog.yaml"
    if raw_text is not None:
        path.write_text(raw_text, encoding="utf-8", newline="\n")
        return path
    lines = [
        f'schema_version: "{schema_version}"',
        f'catalog_dir: "${{PROJECT_ROOT}}/{catalog_dir}"',
        "roots:",
    ]
    for root in roots:
        lines.append(f"  - root_id: {root['root_id']}")
        lines.append(f"    kind: {root['kind']}")
        lines.append(f'    path: "{root["path"]}"')
        if "priority" in root:
            lines.append(f"    priority: {root['priority']}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return path


def company_root(project_root: Path) -> list[dict[str, Any]]:
    return [{"root_id": "company_raw", "kind": "company_raw", "path": "${PROJECT_ROOT}/companies"}]


def seed_company_documents(
    project_root: Path, ticker: str, documents: dict[str, str]
) -> dict[str, Path]:
    """Create raw sources under ``companies/<ticker>/``; returns relative path -> file."""
    directory = Path(project_root) / "companies" / ticker
    directory.mkdir(parents=True, exist_ok=True)
    written: dict[str, Path] = {}
    for name, body in documents.items():
        target = directory / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8", newline="\n")
        written[f"{ticker}/{name}"] = target
    return written


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def snapshot_tree(root: Path) -> dict[str, tuple[str, int, int]]:
    """Content and metadata identity of every file under ``root``."""
    snapshot: dict[str, tuple[str, int, int]] = {}
    root = Path(root)
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        stat = path.stat()
        snapshot[str(path.relative_to(root))] = (sha256_file(path), stat.st_size, stat.st_mtime_ns)
    return snapshot


def source_refs_from_index(
    config: Path, *, cwd: Path, environment: dict[str, str], entity: str, as_of: str = "2026-12-31"
) -> list[dict[str, Any]]:
    """Read the public company-source index and return the SourceRef values."""
    request = {
        "schema_version": "company-wiki-company-source-index-request/1",
        "company": {"entity": entity, "market": None, "security_id": None},
        "as_of_date": as_of,
        "document_kinds": [],
        "page_size": 100,
        "cursor": None,
    }
    done = run_module(
        COMPANY_SOURCES,
        ["--config", str(config)],
        cwd=cwd,
        environment=environment,
        stdin=json.dumps(request).encode("utf-8"),
    )
    assert done.returncode == 0, decode(done.stderr)
    payload = json_stdout(done)
    assert payload["status"] == "ok", payload
    return [item["source_ref"] for item in payload["sources"]]


class LoopbackServer:
    """A real ``ThreadingHTTPServer`` on an ephemeral loopback port."""

    def __init__(
        self,
        responder: Callable[[BaseHTTPRequestHandler], None],
        *,
        port: int = 0,
        tls_certificate: Path | None = None,
        tls_key: Path | None = None,
    ) -> None:
        self._responder = responder
        self._port = port
        self._tls_certificate = tls_certificate
        self._tls_key = tls_key
        self.requests: list[str] = []
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        assert self._server is not None, "server is not running"
        host, port = self._server.server_address[:2]
        scheme = "https" if self._tls_certificate is not None else "http"
        return f"{scheme}://{host}:{port}"

    def start(self) -> "LoopbackServer":
        owner = self

        class _Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self) -> None:  # noqa: N802 - http.server contract
                owner.requests.append(self.path)
                try:
                    owner._responder(self)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def log_message(self, *args: Any) -> None:
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", self._port), _Handler)
        self._server.daemon_threads = True
        if self._tls_certificate is not None and self._tls_key is not None:
            import ssl

            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(str(self._tls_certificate), str(self._tls_key))
            self._server.socket = context.wrap_socket(self._server.socket, server_side=True)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=10)
        self._server = None
        self._thread = None


@contextlib.contextmanager
def loopback_server(
    responder: Callable[[BaseHTTPRequestHandler], None],
    *,
    certificate_directory: Path | None = None,
) -> Iterator[LoopbackServer]:
    server = LoopbackServer(responder).start()
    try:
        yield server
    finally:
        server.stop()


def issue_loopback_certificate(directory: Path) -> tuple[Path, Path]:
    """Self-signed certificate for ``127.0.0.1`` so an HTTPS-only client can connect."""
    import datetime as _datetime

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    now = _datetime.datetime.now(_datetime.timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - _datetime.timedelta(minutes=5))
        .not_valid_after(now + _datetime.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(_ipaddress_loopback())]), critical=False)
        .sign(key, hashes.SHA256())
    )
    key_path = directory / "loopback.key"
    cert_path = directory / "loopback.pem"
    key_path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    cert_path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    return cert_path, key_path


def _ipaddress_loopback():
    import ipaddress

    return ipaddress.ip_address("127.0.0.1")


@contextlib.contextmanager
def https_loopback_server(
    responder: Callable[[BaseHTTPRequestHandler], None],
    certificate_directory: Path,
    *,
    port: int = 0,
) -> Iterator[tuple[LoopbackServer, Path]]:
    """HTTPS loopback double plus the certificate a child process must trust."""
    certificate, key = issue_loopback_certificate(certificate_directory)
    server = LoopbackServer(
        responder, port=port, tls_certificate=certificate, tls_key=key
    ).start()
    try:
        yield server, certificate
    finally:
        server.stop()


def respond_bytes(handler: BaseHTTPRequestHandler, body: bytes, *, content_type: str) -> None:
    handler.send_response(200)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)
    handler.wfile.flush()


def respond_truncated(
    handler: BaseHTTPRequestHandler,
    body: bytes,
    *,
    content_type: str,
    promised_extra: int = 512,
) -> None:
    """Advertise more bytes than are sent, then close: a real mid-body truncation."""
    handler.send_response(200)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(body) + promised_extra))
    handler.end_headers()
    handler.wfile.write(body)
    handler.wfile.flush()
    handler.close_connection = True


def process_exited(pid: int) -> bool:
    """True when ``pid`` has terminated; works without psutil on both platforms."""
    if pid <= 0:
        return True
    if IS_WINDOWS:
        import ctypes
        from ctypes import wintypes

        synchronize = 0x00100000
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        handle = kernel32.OpenProcess(synchronize, False, pid)
        if not handle:
            return True
        try:
            return kernel32.WaitForSingleObject(handle, 0) == 0
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    return False


def wait_until(predicate: Callable[[], bool], *, timeout: float = 30.0, interval: float = 0.05) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


def terminate_process_tree(pid: int) -> None:
    """Force-kill ``pid`` and every descendant (TerminateProcess / SIGKILL semantics)."""
    if IS_WINDOWS:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(pid)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
            creationflags=CREATE_NO_WINDOW,
        )
        return
    import signal

    try:
        os.killpg(os.getpgid(pid), signal.SIGKILL)
    except ProcessLookupError:
        return
    except PermissionError:
        os.kill(pid, signal.SIGKILL)


__all__ = [
    "ANNOUNCEMENT_COLLECT",
    "CANONICAL_BROWSER",
    "COMPANY_SOURCES",
    "CREATE_NO_WINDOW",
    "IS_WINDOWS",
    "LoopbackServer",
    "PROCESSED_DOCUMENT",
    "REPO_ROOT",
    "SOURCE_CATALOG",
    "SOURCE_EXPORT_V2",
    "SOURCE_QUERY",
    "SOURCE_READ",
    "SRC",
    "company_root",
    "decode",
    "https_loopback_server",
    "issue_loopback_certificate",
    "json_stderr_lines",
    "json_stdout",
    "loopback_server",
    "p5_environment",
    "process_exited",
    "respond_bytes",
    "respond_truncated",
    "run_module",
    "seed_company_documents",
    "sha256_bytes",
    "sha256_file",
    "snapshot_tree",
    "source_refs_from_index",
    "terminate_process_tree",
    "wait_until",
    "write_catalog_config",
]
