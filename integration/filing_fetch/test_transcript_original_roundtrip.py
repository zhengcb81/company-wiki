from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
import threading
import time
from typing import Any
from urllib.parse import parse_qs, urlsplit

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from filing_fetch.transcripts.transcript_companion import resolve_companion_transcript
from filing_fetch.transcripts.transcript_tool_transport import EarningsTranscriptsTransport


_FIL_REF = {
    "schema_version": "2.0",
    "document_id": "urn:company-wiki:document:sha256:" + "a" * 64,
    "source_id": "urn:company-wiki:source:sha256:" + "a" * 64,
    "content_sha256": "a" * 64,
    "byte_size": 100,
    "mime_type": "application/pdf",
}


def _request() -> dict[str, Any]:
    return {
        "as_of_date": "2026-09-30",
        "companion_transcript": {
            "intent": "fetch_if_missing",
            "fiscal_year": 2026,
            "fiscal_quarter": 3,
            "provider": "fmp",
            "acquisition_limits": {
                "max_bytes": 1_000_000,
                "timeout_seconds": 10,
                "max_cost_usd": "0.00",
            },
        },
    }


def _filing() -> dict[str, Any]:
    return {
        "source_ref": _FIL_REF,
        "company_identity": {
            "canonical_name": "Microsoft Corporation",
            "market": "US",
            "security_id": "MSFT",
            "ticker": "MSFT",
            "exchange": "NASDAQ",
            "verified": True,
            "active": True,
        },
    }


class _QuietHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return


def _certificate(folder: Path, host: str) -> tuple[Path, ssl.SSLContext]:
    """Make a temporary CA trusted only by this fixture's provider child."""
    start = datetime.now(timezone.utc) - timedelta(minutes=5)
    end = start + timedelta(days=1)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    host_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "isolated provider test")])
    host_name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, host)])

    def builder(subject, issuer, key):
        return (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(start)
            .not_valid_after(end)
        )

    ca = (
        builder(ca_name, ca_name, ca_key)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
        .add_extension(x509.KeyUsage(
            digital_signature=False, content_commitment=False, key_encipherment=False,
            data_encipherment=False, key_agreement=False, key_cert_sign=True,
            crl_sign=True, encipher_only=False, decipher_only=False,
        ), critical=True)
        .sign(ca_key, hashes.SHA256())
    )
    leaf = (
        builder(host_name, ca_name, host_key)
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    trust_anchor, chain, host_secret = (folder / name for name in ("ca.pem", "endpoint.pem", "endpoint-key.pem"))
    trust_anchor.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    chain.write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    host_secret.write_bytes(host_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
    ))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(chain, host_secret)
    return trust_anchor, context


@contextmanager
def _local_fmp(tmp_path: Path, original: bytes):
    """Answer one fixed HTTPS provider route directly, with no forwarding."""
    host = "financialmodelingprep.com"
    endpoint = "/stable/earning-call-transcript"
    fake_key = "synthetic-d4-local-only"
    expected = {"symbol": ["MSFT"], "year": ["2026"], "quarter": ["3"], "apikey": [fake_key]}
    trust_anchor, context = _certificate(tmp_path, host)
    requests_seen: list[str] = []

    class Provider(_QuietHandler):
        def do_GET(self):
            request = urlsplit(self.path)
            if self.headers.get("Host") != host or request.path != endpoint or parse_qs(request.query) != expected:
                self.send_error(404)
                return
            requests_seen.append(request.path)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(original)))
            self.end_headers()
            self.wfile.write(original)

    class LocalConnect(_QuietHandler):
        def do_CONNECT(self):
            if self.path != f"{host}:443":
                self.send_error(403)
                return
            self.send_response(200)
            self.end_headers()
            self.connection.settimeout(5)
            with context.wrap_socket(self.connection, server_side=True) as tls:
                Provider(tls, self.client_address, self.server)

    with ThreadingHTTPServer(("127.0.0.1", 0), LocalConnect) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield (f"http://127.0.0.1:{server.server_port}", trust_anchor, fake_key, requests_seen)
        finally:
            server.shutdown()
            thread.join()


def _recorded_tool(tool: Path) -> None:
    """Record the actual public process and preserve the noisy-child regression."""
    tool.write_text(
        """import json
import os
from pathlib import Path
import subprocess
import sys

entry = Path(os.environ["ET_CODE_ROOT"]) / "transcript_tool.py"
data = sys.stdin.buffer.read()
request = json.loads(data)
assert request["provider"] == "fmp" and "download_authorized" not in request
assert request["fiscal_year"] == 2026 and request["fiscal_quarter"] == 3
assert "--include-source-payload" in sys.argv
assert "--allow-download" not in sys.argv
with Path(os.environ["ET_CALL_LOG"]).open("a", encoding="utf-8") as calls:
    calls.write("call\\n")
env = dict(os.environ)
for name in ("TEMP", "TMP", "TMPDIR"):
    env[name] = env["ET_TEMP_ROOT"]
result = subprocess.run(
    [sys.executable, "-B", str(entry), *sys.argv[1:]], input=data, env=env,
    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    check=False,
)
sys.stderr.buffer.write(b"diagnostic-noise" * 90000)
sys.stderr.buffer.flush()
raise SystemExit(result.returncode)
""",
        encoding="utf-8",
    )


def test_real_cwp_cli_import_and_unknown_publication_replay(tmp_path, monkeypatch) -> None:
    source_root = Path(os.environ["FILING_FETCH_V2_WIKI_SRC"]).resolve(strict=True)
    monkeypatch.setenv("PYTHONPATH", str(source_root))
    wiki_root = tmp_path / "company-wiki"
    (wiki_root / "companies").mkdir(parents=True)
    config = wiki_root / "config"
    config.mkdir()
    (config / "source_catalog.yaml").write_text(
        "schema_version: '1.0'\n"
        "catalog_dir: .source_catalog\n"
        "roots:\n"
        "  - root_id: company_raw\n"
        "    path: companies\n"
        "    kind: company_raw\n"
        "    priority: 10\n"
        "    adapter_id: company_raw_v1\n"
        "    read_only: false\n",
        encoding="utf-8",
    )
    tool = tmp_path / "recorded_transcript_entry.py"
    _recorded_tool(tool)
    call_log = tmp_path / "et-calls.log"
    runtime = tmp_path / "et-worker-runtime"
    runtime.mkdir()
    monkeypatch.setenv("ET_CALL_LOG", str(call_log))
    monkeypatch.setenv("ET_TEMP_ROOT", str(runtime))
    original = json.dumps(
        [{
            "symbol": "MSFT",
            "period": "Q3",
            "year": 2026,
            "date": "2026-07-22",
            "content": (
                "Management discussed customer demand, product launches, commercial execution, "
                "international expansion, data-center capacity, margins, and operating risks. "
            ) * 5,
        }],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    bootstrap = subprocess.run(
        [
            sys.executable, "-m", "company_wiki.source_catalog.cli",
            "--config", str(config / "source_catalog.yaml"),
            "scan", "--root-id", "company_raw",
        ],
        cwd=wiki_root,
        env=dict(os.environ),
        capture_output=True,
        timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=False,
    )
    assert bootstrap.returncode == 0, bootstrap.stderr.decode("utf-8", errors="replace")

    with _local_fmp(tmp_path, original) as (proxy, ca, fake_key, requests_seen):
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
            monkeypatch.setenv(name, proxy)
        monkeypatch.setenv("NO_PROXY", "")
        monkeypatch.setenv("no_proxy", "")
        monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(ca))
        monkeypatch.delenv("FMP_API_KEY_FILE", raising=False)
        monkeypatch.setenv("FMP_API_KEY", fake_key)

        def resolve():
            return resolve_companion_transcript(
                request=_request(),
                filing_handle=_filing(),
                transport=EarningsTranscriptsTransport(
                    wiki_root=wiki_root, transcript_tool=tool, deadline=time.monotonic() + 60,
                ),
            )

        first = resolve()
        assert first["status"] == "downloaded", first
        assert first["publication_date"] is None
        assert first["as_of_cutoff_verified"] is False
        assert first["provider_calls"] == 1
        original_sha256 = hashlib.sha256(original).hexdigest()
        assert first["source_ref"]["content_sha256"] == original_sha256
        assert first["source_ref"]["source_id"] == "urn:company-wiki:source:sha256:" + original_sha256
        originals = [
            path for path in (wiki_root / "companies").rglob("*")
            if path.is_file() and not path.name.endswith(".source.json")
        ]
        assert len(originals) == 1
        assert originals[0].read_bytes() == original
        assert str(wiki_root) not in json.dumps(first)
        assert list(runtime.iterdir()) == []

        second = resolve()
        assert second["status"] == "unknown_publication", second
        assert second["source_ref"] == first["source_ref"]
        assert second["as_of_cutoff_verified"] is False
        assert second["provider_calls"] == 0
        assert requests_seen == ["/stable/earning-call-transcript"]
        assert call_log.read_text(encoding="utf-8").splitlines() == ["call"]
        originals_after = [
            path for path in (wiki_root / "companies").rglob("*")
            if path.is_file() and not path.name.endswith(".source.json")
        ]
        assert originals_after == originals
