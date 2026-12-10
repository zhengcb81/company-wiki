"""CLI entry: ``python -m company_wiki.source_catalog.financial_statements.cli``.

Reads one ``financial-statements-request/1`` JSON on stdin, writes one
``financial-statements-response/1`` JSON on stdout. Exit codes: 0 = a valid
response envelope (complete/partial/not_found/unavailable), 2 = request or
config error (error envelope on stdout), 1 = unexpected failure.

``--fixture-root`` enables offline replay of frozen real responses (gzip
fixtures plus manifest) through the same bounded transport — useful for
hermetic end-to-end runs and normalization replay without network access.
``--import-capture`` publishes an operator's retained provider observations
using the recorded capture time and original byte identity, with no network.
"""

from __future__ import annotations

from company_wiki import runtime_feedback
from company_wiki.diagnostic_redaction import redact_text

import argparse
import json
import os
from pathlib import Path
import sys
from typing import Any, Callable, Sequence

import httpx

from ..config import CatalogConfigError, load_catalog_config
from ..catalog_facade import SourceCatalog
from ..canonical_writer import CanonicalImportError, CanonicalSourceWriter
from ..download_budget import AcquisitionBudget
from .contracts import (
    STATEMENTS_RESPONSE_SCHEMA_VERSION,
    RequestValidationError,
    StatementsRequest,
)
from .hk_provider import EastMoneyHKStatementsProvider
from .service import FinancialStatementsService, handle_reuse_only_request
from .normalize import NormalizeProtocolError
from .provider_contracts import StatementProviderError, StatementsProvider
from .sec_provider import SecEdgarStatementsProvider
from .sina_provider import SinaStatementsProvider

from .fixture_transport import FixtureFileTransport
from ..bounded_http import BudgetedHTTPTransport


def _parser() -> argparse.ArgumentParser:
    parser = runtime_feedback.ArgumentParser(
        prog="company-wiki-financial-statements",
        description="A-share historical financial statements via company-wiki.",
    )
    parser.add_argument(
        "--wiki-root",
        type=Path,
        required=True,
        help="company-wiki connection root containing config/source_catalog.yaml",
    )
    parser.add_argument(
        "--fixture-root",
        type=Path,
        default=None,
        help="offline replay root (manifest.json + *.json.gz fixtures); no network",
    )
    write_mode = parser.add_mutually_exclusive_group()
    write_mode.add_argument(
        "--replay-source",
        default=None,
        metavar="SOURCE_ID",
        help=(
            "re-normalize one already-committed provider page from its "
            "company-wiki source id, with zero network; reads the same "
            "request JSON on stdin for identity"
        ),
    )
    write_mode.add_argument(
        "--import-capture", type=Path, metavar="OBSERVATIONS",
        help="publish retained response observations and original bytes for the requested company",
    )
    return parser


def _fixture_client_factory(
    fixture_root: Path,
) -> Callable[[AcquisitionBudget], httpx.Client]:
    fixture = FixtureFileTransport(fixture_root)

    def factory(budget: AcquisitionBudget) -> httpx.Client:
        return httpx.Client(
            transport=BudgetedHTTPTransport(
                httpx.MockTransport(fixture), budget
            )
        )

    return factory


def _provider(fixture_root: Path | None) -> SinaStatementsProvider:
    if fixture_root is None:
        return SinaStatementsProvider()
    return SinaStatementsProvider(
        http_client_factory=_fixture_client_factory(fixture_root)
    )


def _providers(fixture_root: Path | None) -> dict[str, StatementsProvider]:
    """One live provider per served market; CN stays the legacy default."""
    if fixture_root is None:
        return {
            "CN": SinaStatementsProvider(),
            "HK": EastMoneyHKStatementsProvider(),
            "US": SecEdgarStatementsProvider(),
        }
    factory = _fixture_client_factory(fixture_root)
    return {
        "CN": SinaStatementsProvider(http_client_factory=factory),
        "HK": EastMoneyHKStatementsProvider(http_client_factory=factory),
        "US": SecEdgarStatementsProvider(http_client_factory=factory),
    }


def _error_envelope(status: str, message: str, **extra: Any) -> dict[str, Any]:
    payload = {
        "schema_version": STATEMENTS_RESPONSE_SCHEMA_VERSION,
        "status": status,
        "error": redact_text(message),
    }
    payload.update(extra)
    return payload


def execute(argv: Sequence[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    args = _parser().parse_args(argv)
    runtime_feedback.checkpoint("load-request", input_path=args.wiki_root)
    try:
        request_payload = json.loads(sys.stdin.read())
    except json.JSONDecodeError as exc:
        runtime_feedback.refusal("failed", "invalid_request_json")
        json.dump(_error_envelope("request_error", f"invalid request JSON: {exc}"), sys.stdout)
        sys.stdout.write("\n")
        return 2
    try:
        request = StatementsRequest.from_payload(request_payload)
    except RequestValidationError as exc:
        runtime_feedback.refusal("blocked", exc.code)
        json.dump(_error_envelope(exc.code, str(exc)), sys.stdout)
        sys.stdout.write("\n")
        return 2

    wiki_root_text = os.fspath(args.wiki_root)
    if wiki_root_text.startswith("~"):
        try:
            if os.name == "nt" and any(
                key in os.environ and not os.environ[key].strip()
                for key in ("USERPROFILE", "HOME", "HOMEDRIVE", "HOMEPATH")
            ) and not any(
                os.environ.get(key, "").strip() for key in ("USERPROFILE", "HOME")
            ):
                raise RuntimeError("user profile directory is unavailable")
            expanded_root = args.wiki_root.expanduser()
            if not expanded_root.is_absolute():
                raise RuntimeError("user profile directory is unavailable")
        except RuntimeError:
            runtime_feedback.refusal("unavailable", "source_catalog_config_invalid")
            json.dump(
                _error_envelope("config_error", "user profile directory is unavailable"),
                sys.stdout,
            )
            sys.stdout.write("\n")
            return 2
    else:
        expanded_root = args.wiki_root
    root = expanded_root.resolve(strict=True)
    config_path = root / "config" / "source_catalog.yaml"
    if not config_path.is_file():
        runtime_feedback.refusal("unavailable", "source_catalog_config_missing")
        json.dump(
            _error_envelope("config_error", "wiki root lacks config/source_catalog.yaml"),
            sys.stdout,
        )
        sys.stdout.write("\n")
        return 2
    try:
        config = load_catalog_config(config_path, project_root=root)
    except (CatalogConfigError, OSError) as exc:
        runtime_feedback.refusal("unavailable", "source_catalog_config_invalid")
        json.dump(_error_envelope("config_error", f"invalid source catalog config: {exc}"), sys.stdout)
        sys.stdout.write("\n")
        return 2

    if args.import_capture is not None:
        catalog = SourceCatalog(config)
        try:
            service = FinancialStatementsService(
                catalog=catalog, writer=CanonicalSourceWriter(catalog), provider=None,
            )
            response = service.import_capture(request, args.import_capture)
        except (CanonicalImportError, NormalizeProtocolError, StatementProviderError, OSError, ValueError) as exc:
            runtime_feedback.refusal("failed", "statement_capture_import_refused")
            json.dump(_error_envelope("request_error", f"capture import refused: {exc}"), sys.stdout)
            sys.stdout.write("\n")
            return 2
        finally:
            catalog.close()
        json.dump(response, sys.stdout, ensure_ascii=False, indent=1)
        sys.stdout.write("\n")
        return 0

    if args.replay_source is not None:
        # W19-R8: normalization recovery from a committed SourceRef, offline.
        # Checked before the reuse-only branch so the flag is never silently
        # ignored (W19-R13); replay may publish, so the writable store opens.
        catalog = SourceCatalog(config)
        service = FinancialStatementsService(
            catalog=catalog,
            writer=CanonicalSourceWriter(catalog),
            provider=None,
        )
        try:
            replayed = service.replay_source(
                request=request, source_id=args.replay_source
            )
        except (ValueError, KeyError) as exc:
            runtime_feedback.refusal("failed", "statement_replay_refused")
            json.dump(
                _error_envelope("request_error", f"replay refused: {exc}"),
                sys.stdout,
            )
            sys.stdout.write("\n")
            return 2
        replayed["schema_version"] = STATEMENTS_RESPONSE_SCHEMA_VERSION
        replayed["request"] = request.to_public_dict()
        json.dump(replayed, sys.stdout, ensure_ascii=False, indent=1)
        sys.stdout.write("\n")
        return 0

    # Read-only requests never open the writable store: no database is
    # created or migrated on a reuse-only path.
    if request.intent == "reuse_only":

        response = handle_reuse_only_request(request, config)
        json.dump(response, sys.stdout, ensure_ascii=False, indent=1)
        sys.stdout.write("\n")
        return 0
    catalog = SourceCatalog(config)
    provider_error = None
    provider: StatementsProvider | None
    try:
        providers = _providers(args.fixture_root)
        provider = providers["CN"]
    except (FileNotFoundError, OSError, json.JSONDecodeError) as exc:
        # A broken fixture root must not break pure-reuse runs; any actual
        # fetch attempt then reports provider_unavailable honestly.
        providers = {}
        provider = None
        provider_error = exc
    service = FinancialStatementsService(
        catalog=catalog,
        writer=CanonicalSourceWriter(catalog),
        provider=provider,
        providers=providers,
    )
    try:
        response = service.handle_request(request)
    except Exception as exc:  # noqa: BLE001 - surfaced as an honest envelope
        runtime_feedback.refusal("failed", "financial_statements_failed")
        json.dump(_error_envelope("fatal", f"{type(exc).__name__}: {exc}"), sys.stdout)
        sys.stdout.write("\n")
        return 1
    runtime_feedback.document_results("financial-statements", response, error=provider_error)
    json.dump(response, sys.stdout, ensure_ascii=False, indent=1)
    sys.stdout.write("\n")
    return 0





main = runtime_feedback.entry("financial-statements")(execute)


__all__ = ["execute", "main"]
