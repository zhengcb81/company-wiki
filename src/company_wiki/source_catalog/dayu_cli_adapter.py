"""Invoke Dayu's existing CLI and read its public storage without modifying Dayu."""

from __future__ import annotations

import codecs
from dataclasses import dataclass
from datetime import UTC, date, datetime
import hashlib
import json
import mimetypes
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from typing import Any, Sequence

from company_wiki import runtime_feedback
from company_wiki.atomic_file import atomic_replace
from company_wiki.bounded_process import ChildFailed, ChildTimeout, TransportError, run_bounded
from company_wiki.diagnostic_stream import RedactedTextStream

from .acquisition_contracts import DiscoveryPage, DownloadCandidate, DownloadReceipt
from .source_request import SourceRequest
from .store import canonical_json
from .security_code import security_codes_equivalent


_MARKETS = frozenset({"HK", "US"})
_SAFE_COMPONENT_RE = re.compile(r"[^A-Za-z0-9._-]+")
_SHA256_RE = re.compile(r"[0-9a-f]{64}")
_US_ANNUAL_FORMS = ("10-K", "20-F")
_US_QUARTERLY_FORMS = ("10-Q", "10-Q/A")
# OWNER_DECISIONS §三十 B2（owner 原话「授权扩闸到 8-K（建议）」）：SEC filing 的
# exhibit 资产复制闸门。6-K 不在其中 —— 改动前本适配器对任何 form 都只复制
# primary_document，把 6-K 放进新复制逻辑会改变 6-K 的既有行为（本卡第一不变量）。
_US_EXHIBIT_FORMS = frozenset({"8-K"})
# 对应 dayu `list_filing_files(include_exhibits=...)` 同名参数的默认值。
_INCLUDE_EXHIBITS = True

# The HKEX/SEC CLI reads its configuration from --config. SEC also accepts
# SEC_USER_AGENT from the environment. OS, proxy and trust-store settings are
# required by the configured Python executable and the HTTP stack.
_DAYU_ENVIRONMENT = frozenset({
    "SYSTEMROOT", "WINDIR", "COMSPEC", "PATH", "PATHEXT", "SYSTEMDRIVE",
    "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOMEDRIVE", "HOMEPATH",
    "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "TEMP", "TMP", "TMPDIR",
    "LANG", "LC_ALL", "LC_CTYPE", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "SEC_USER_AGENT",
})


def _child_environment() -> dict[str, str]:
    environment = {
        key: value for key, value in runtime_feedback.subprocess_environment().items() if key.upper() in _DAYU_ENVIRONMENT
    }
    environment.update(PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    return environment


class DayuCliAdapterError(RuntimeError):
    """Raised when Dayu CLI execution or its public storage contract is invalid."""


@dataclass(frozen=True)
class _DownloadedAsset:
    candidate_id: str
    source_path: Path
    content_sha256: str
    byte_size: int
    mime_type: str


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _asset_claim(
    source: Path, metadata: dict[str, Any], *, running: bool,
) -> tuple[int, str]:
    size_value = metadata.get("size")
    declared_size = size_value if type(size_value) is int and size_value > 0 else None
    digest = str(metadata.get("sha256") or "").strip().lower()
    has_digest = bool(_SHA256_RE.fullmatch(digest))
    if running and (declared_size is None or not has_digest or source.stat().st_size != declared_size):
        # Dayu publishes size/hash for a staged original before optional OCR.
        # A file's existence alone cannot tell whether its write has finished.
        raise DayuCliAdapterError("Dayu original publication is incomplete")
    size = declared_size if declared_size is not None else source.stat().st_size
    return size, digest if has_digest else _sha256_file(source)


def _required_text(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DayuCliAdapterError(f"Dayu meta {field_name} must be non-empty text")
    return value.strip()


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise DayuCliAdapterError("Dayu optional meta text must be text or null")
    normalized = value.strip()
    return normalized or None


def _safe_component(value: str) -> str:
    cleaned = _SAFE_COMPONENT_RE.sub("_", value).strip("._")
    if not cleaned:
        raise DayuCliAdapterError("Dayu source filename is unsafe")
    return cleaned[:180]


def _mime_type(filename: str, configured: Any) -> str:
    if isinstance(configured, str) and configured.strip():
        return configured.strip().lower().split(";", 1)[0]
    guessed, _encoding = mimetypes.guess_type(filename)
    return guessed or "application/octet-stream"


def _stage_asset(asset: _DownloadedAsset, allocated: Path) -> None:
    """把 exhibit 资产复制进已分配的 staging 目录（与 primary 同样的校验强度）。

    Args:
        asset: discover 阶段登记的 exhibit 资产。
        allocated: 已解析的 staging 目录。

    Raises:
        DayuCliAdapterError: 源字节与 meta 不符或落盘副本哈希不符。
    """

    source = asset.source_path
    if _sha256_file(source) != asset.content_sha256:
        raise DayuCliAdapterError("Dayu exhibit source no longer matches its meta")
    destination = (allocated / _safe_component(source.name)).resolve(strict=False)
    destination.relative_to(allocated)
    temporary = destination.with_name(destination.name + f".{os.getpid()}.tmp")
    try:
        shutil.copyfile(source, temporary)
        if _sha256_file(temporary) != asset.content_sha256:
            raise DayuCliAdapterError("staged exhibit copy hash differs from Dayu source")
        with temporary.open("r+b") as committed:
            os.fsync(committed.fileno())
        atomic_replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def _forms_for_request(request: SourceRequest) -> tuple[str, ...]:
    if request.form_type:
        return (request.form_type,)
    if request.market == "HK":
        if request.fiscal_period:
            return (request.fiscal_period,)
        if request.document_kind == "annual_report":
            return ("FY",)
        if request.document_kind == "semi_annual_report":
            return ("H1",)
        if request.document_kind == "quarterly_report":
            return ("Q1", "Q2", "Q3", "Q4")
    if request.market == "US":
        if request.document_kind == "annual_report":
            return _US_ANNUAL_FORMS
        if request.document_kind == "quarterly_report":
            return _US_QUARTERLY_FORMS
    raise DayuCliAdapterError(
        f"Dayu CLI does not support {request.market}/{request.document_kind}"
    )


class DayuCliDownloadAdapter:
    """Run ``python -m dayu.cli download`` in an isolated temporary workspace."""

    def __init__(
        self,
        *,
        name: str,
        version: str,
        market: str,
        command: Sequence[str],
        project_root: Path,
        config_root: Path,
        workspace_parent: Path,
        timeout_seconds: float = 600.0,
    ):
        if not isinstance(name, str) or not name.strip():
            raise ValueError("name must be non-empty text")
        if not isinstance(version, str) or not version.strip():
            raise ValueError("version must be non-empty text")
        normalized_market = str(market).strip().upper()
        if normalized_market not in _MARKETS:
            raise ValueError("Dayu CLI adapter market must be HK or US")
        if isinstance(command, (str, bytes)) or not command:
            raise ValueError("command must be a non-empty string sequence")
        normalized_command = tuple(command)
        if not all(isinstance(item, str) and item.strip() for item in normalized_command):
            raise ValueError("command items must be non-empty strings")
        if "company_wiki_adapter" in " ".join(normalized_command):
            raise ValueError("Dayu CLI command must not depend on a company-wiki Dayu module")
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self.name = name.strip()
        self.version = version.strip()
        self.market = normalized_market
        self.command = normalized_command
        self.project_root = project_root.resolve(strict=True)
        self.config_root = config_root.resolve(strict=True)
        if not self.config_root.is_dir():
            raise ValueError("config_root must be an existing directory")
        self.workspace_parent = workspace_parent.resolve(strict=False)
        self.timeout_seconds = float(timeout_seconds)
        self._temporary: TemporaryDirectory[str] | None = None
        self._workspace: Path | None = None
        self._assets: dict[str, _DownloadedAsset] = {}
        # §三十 B2：授权 form（8-K）登记的 exhibit 资产，fetch() 时随 primary 一并复制
        self._exhibit_assets: dict[str, tuple[_DownloadedAsset, ...]] = {}

    def discover(self, request: SourceRequest) -> tuple[DownloadCandidate, ...]:
        if not isinstance(request, SourceRequest):
            raise TypeError("request must be SourceRequest")
        if request.market != self.market:
            raise DayuCliAdapterError("request market does not match Dayu CLI adapter")
        if not request.security_id:
            raise DayuCliAdapterError("Dayu CLI download requires security_id")
        if request.fiscal_year is None:
            raise DayuCliAdapterError("Dayu CLI download requires fiscal_year")
        self.close()
        self.workspace_parent.mkdir(parents=True, exist_ok=True)
        self._temporary = TemporaryDirectory(
            prefix=f"dayu-{self.market.lower()}-",
            dir=self.workspace_parent,
        )
        self._workspace = Path(self._temporary.name).resolve(strict=True)
        forms = _forms_for_request(request)
        command = [
            *self.command,
            "download",
            "--ticker",
            request.security_id,
            "--forms",
            *forms,
            "--start",
            f"{request.fiscal_year}-01-01",
            "--end",
            request.as_of_date,
            "--base",
            str(self._workspace),
            "--config",
            str(self.config_root),
            "--quiet",
        ]
        try:
            candidates = self._run_discovery(command, request)
        except Exception:
            self.close()
            raise
        if not candidates:
            self.close()
        return candidates

    def _run_discovery(
        self, command: list[str], request: SourceRequest,
    ) -> tuple[DownloadCandidate, ...]:
        candidates: tuple[DownloadCandidate, ...] = ()

        def original_ready() -> bool:
            nonlocal candidates
            try:
                candidates = self._read_candidates(request, running=True)
            except (OSError, ValueError, DayuCliAdapterError):
                # Dayu may publish metadata and its files in separate writes.
                return False
            return bool(candidates)

        stderr_tail = ""

        def keep_tail(text: str) -> None:
            nonlocal stderr_tail
            stderr_tail = (stderr_tail + text)[-3000:]

        diagnostic = RedactedTextStream(keep_tail)
        decoder = codecs.getincrementaldecoder("utf-8")("replace")

        def observe_stderr(piece: bytes) -> None:
            diagnostic.write(decoder.decode(piece))

        failure: ChildFailed | ChildTimeout | None = None
        try:
            run_bounded(
                command, cwd=str(self.project_root), env=_child_environment(),
                timeout_seconds=self.timeout_seconds,
                # Dayu communicates originals via the workspace. Both streams
                # are diagnostic, so excess logs never reject the acquisition.
                log_tail=True, stderr_observer=observe_stderr,
                stop_when=original_ready,
            )
        except (ChildFailed, ChildTimeout) as exc:
            failure = exc
        except (OSError, TransportError) as exc:
            raise DayuCliAdapterError(f"Dayu CLI process failed: {type(exc).__name__}") from exc
        finally:
            diagnostic.write(decoder.decode(b"", final=True))
            diagnostic.finish()
        candidates = candidates or self._read_candidates(request)
        if candidates or failure is None:
            return candidates
        reason = f"exited {failure.returncode}" if isinstance(failure, ChildFailed) else "timed out"
        raise DayuCliAdapterError(f"Dayu CLI {reason}: {stderr_tail.strip() or 'no output'}") from failure

    def discover_page(
        self, request: SourceRequest, *, since_date: str | None = None,
    ) -> DiscoveryPage:
        """The legacy CLI only has a download operation, even for discovery."""
        return DiscoveryPage(
            candidates=(), coverage="partial",
            reason_codes=("provider_metadata_only_unavailable",),
        )

    def discover_page_bounded(
        self, request: SourceRequest, budget, *, since_date: str | None = None,
    ) -> DiscoveryPage:
        raise DayuCliAdapterError("Dayu CLI adapter does not support bounded acquisition")

    def fetch(
        self,
        candidate: DownloadCandidate,
        staging_dir: Path,
    ) -> DownloadReceipt:
        if not isinstance(candidate, DownloadCandidate):
            raise TypeError("candidate must be DownloadCandidate")
        if not isinstance(staging_dir, Path):
            raise TypeError("staging_dir must be pathlib.Path")
        asset = self._assets.get(candidate.candidate_id)
        if asset is None or self._workspace is None:
            raise DayuCliAdapterError("Dayu CLI candidate workspace is unavailable")
        try:
            source = asset.source_path.resolve(strict=True)
            source.relative_to(self._workspace)
            if not source.is_file():
                raise DayuCliAdapterError("Dayu primary source is not a regular file")
            digest = _sha256_file(source)
            if digest != asset.content_sha256 or source.stat().st_size != asset.byte_size:
                raise DayuCliAdapterError("Dayu primary source no longer matches its meta")
            if asset.mime_type == "application/pdf":
                with source.open("rb") as stream:
                    if stream.read(5) != b"%PDF-":
                        raise DayuCliAdapterError("Dayu PDF failed magic validation")
            staging_dir.mkdir(parents=True, exist_ok=True)
            allocated = staging_dir.resolve(strict=True)
            destination = (allocated / _safe_component(source.name)).resolve(strict=False)
            destination.relative_to(allocated)
            temporary = destination.with_name(destination.name + f".{os.getpid()}.tmp")
            try:
                shutil.copyfile(source, temporary)
                if _sha256_file(temporary) != digest:
                    raise DayuCliAdapterError("staged copy hash differs from Dayu source")
                with temporary.open("r+b") as committed:
                    os.fsync(committed.fileno())
                atomic_replace(temporary, destination)
            finally:
                temporary.unlink(missing_ok=True)
            # §三十 B2：授权 form（8-K）的 exhibit 资产随 primary 一并复制到同一
            # staging 目录；receipt 仍只描述 primary（单 receipt 契约不变）。
            for exhibit in self._exhibit_assets.get(candidate.candidate_id, ()):
                _stage_asset(exhibit, allocated)
            return DownloadReceipt(
                candidate_id=candidate.candidate_id,
                provider=candidate.provider,
                provider_document_id=candidate.provider_document_id,
                source_url=candidate.source_url,
                staged_path=str(destination),
                content_sha256=digest,
                byte_size=asset.byte_size,
                mime_type=asset.mime_type,
                retrieved_at=_utc_now(),
                http_status=200,
                adapter_name=self.name,
                adapter_version=self.version,
                etag=candidate.etag,
                last_modified=candidate.last_modified,
            )
        finally:
            self.close()

    def close(self) -> None:
        self._assets.clear()
        self._exhibit_assets.clear()
        self._workspace = None
        temporary, self._temporary = self._temporary, None
        if temporary is not None:
            temporary.cleanup()

    def _read_candidates(
        self, request: SourceRequest, *, running: bool = False,
    ) -> tuple[DownloadCandidate, ...]:
        if self._workspace is None:
            raise DayuCliAdapterError("Dayu CLI workspace is unavailable")
        portfolio = self._workspace / "portfolio"
        if not portfolio.is_dir():
            return ()
        candidates: list[DownloadCandidate] = []
        for meta_path in sorted(portfolio.glob("*/filings/*/meta.json")):
            candidate = self._candidate_from_meta(request, meta_path, running=running)
            if candidate is not None:
                candidates.append(candidate)
        return tuple(
            sorted(
                candidates,
                key=lambda item: (
                    item.provider_document_id,
                    item.filing_date,
                    item.candidate_id,
                ),
            )
        )

    def _candidate_from_meta(
        self,
        request: SourceRequest,
        meta_path: Path,
        *,
        running: bool,
    ) -> DownloadCandidate | None:
        try:
            value = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise DayuCliAdapterError(f"invalid Dayu meta {meta_path}: {exc}") from exc
        if not isinstance(value, dict):
            raise DayuCliAdapterError("Dayu filing meta must be an object")
        if value.get("is_deleted") is True:
            return None
        provider_security_id = value.get("security_id") or value.get("ticker")
        if isinstance(provider_security_id, str):
            provider_security_id = provider_security_id.strip()
        else:
            provider_security_id = None
        if request.security_id:

            if provider_security_id is None or not security_codes_equivalent(
                request.security_id,
                provider_security_id,
                left_market=self.market,
                right_market=self.market,
            ):
                return None
        elif request.identity_scope in {"listing", "issuer"}:
            # The downloaded portfolio metadata, not the caller's requested
            # company label, must identify a listing for scoped requests.
            if provider_security_id is None:
                return None
        # Accept filings where the primary PDF exists, even if post-processing (docling) failed
        primary_doc = value.get("primary_document")
        filing_dir = meta_path.parent
        pdf_exists = primary_doc and (filing_dir / primary_doc).is_file()
        if not pdf_exists:
            # HK filings may not have primary_document; check files array instead
            files = value.get("files")
            if isinstance(files, list):
                pdf_exists = any(
                    isinstance(f, dict) and f.get("source") == "original"
                    and str(f.get("name", "")).lower().endswith(".pdf")
                    for f in files
                )
        if value.get("ingest_complete") is not True and not pdf_exists:
            return None
        fiscal_year = value.get("fiscal_year")
        if isinstance(fiscal_year, bool) or not isinstance(fiscal_year, int):
            return None
        if fiscal_year != request.fiscal_year:
            return None
        fiscal_period = _optional_text(value.get("fiscal_period"))
        if request.fiscal_period and fiscal_period != request.fiscal_period:
            return None
        form_type = _required_text(value.get("form_type"), "form_type")
        allowed_forms = _forms_for_request(request)
        if form_type not in allowed_forms:
            return None
        filing_date = _required_text(value.get("filing_date"), "filing_date")
        try:
            parsed_filing_date = date.fromisoformat(filing_date)
        except ValueError as exc:
            raise DayuCliAdapterError("Dayu filing_date must be YYYY-MM-DD") from exc
        if parsed_filing_date > date.fromisoformat(request.as_of_date):
            return None
        if self.market == "HK":
            provider = _required_text(value.get("source_provider"), "source_provider").lower()
            if provider != "hkexnews":
                return None
            provider_document_id = _required_text(value.get("source_id"), "source_id")
            source_url = _required_text(value.get("source_url"), "source_url")
            file_entry = self._hk_primary_entry(value)
            language = _optional_text(value.get("source_language")) or "zh"
        else:
            provider = "sec"
            provider_document_id = _required_text(
                value.get("accession_number"), "accession_number"
            )
            file_entry = self._us_primary_entry(value)
            source_url = _required_text(file_entry.get("source_url"), "files[].source_url")
            language = "en"
        if request.provider and request.provider.lower() != provider:
            return None
        if (
            request.provider_document_id
            and request.provider_document_id != provider_document_id
        ):
            return None
        filename = _required_text(file_entry.get("name"), "files[].name")
        source_path = (meta_path.parent / filename).resolve(strict=True)
        workspace = self._workspace
        if workspace is None:
            raise DayuCliAdapterError("Dayu CLI workspace is not configured")
        source_path.relative_to(workspace)
        if not source_path.is_file():
            raise DayuCliAdapterError("Dayu meta primary file is missing")
        byte_size, content_sha256 = _asset_claim(source_path, file_entry, running=running)
        mime_type = _mime_type(filename, file_entry.get("content_type"))
        candidate_id = f"{provider}:{provider_document_id}"
        # §三十 B2：只对授权 form（8-K）且 include_exhibits 为真时登记 exhibit 资产
        exhibit_assets: tuple[_DownloadedAsset, ...] = ()
        if self.market == "US" and _INCLUDE_EXHIBITS and form_type in _US_EXHIBIT_FORMS:
            exhibit_assets = self._us_exhibit_assets(
                value, filing_dir, filename, candidate_id, running=running,
            )
            for exhibit in exhibit_assets:
                try:
                    exhibit.source_path.relative_to(workspace)
                except ValueError as exc:
                    raise DayuCliAdapterError(
                        f"Dayu exhibit source escapes the workspace: {exhibit.source_path.name}"
                    ) from exc
        title = (
            _optional_text(value.get("source_title"))
            or f"{request.entity} {form_type} {value.get('report_date') or filing_date}"
        )
        adapter_payload: dict[str, Any] = {
            "dayu_document_id": value.get("document_id"),
            "primary_filename": filename,
            "content_sha256": content_sha256,
        }
        if exhibit_assets:
            # 仅在登记到 exhibit 时加键：非授权 form / 无 exhibit 的 payload 字节不变
            adapter_payload["exhibit_filenames"] = [
                asset.source_path.name for asset in exhibit_assets
            ]
        candidate = DownloadCandidate(
            candidate_id=candidate_id,
            provider=provider,
            provider_document_id=provider_document_id,
            market=self.market,
            entity=request.entity,
            title=title,
            source_url=source_url,
            document_kind=request.document_kind,
            form_type=form_type,
            filing_date=filing_date,
            fiscal_year=fiscal_year,
            fiscal_period=fiscal_period,
            language=language,
            amended=bool(value.get("amended", False)),
            etag=_optional_text(file_entry.get("http_etag")),
            last_modified=_optional_text(file_entry.get("http_last_modified")),
            remote_size=byte_size,
            adapter_payload_json=canonical_json(adapter_payload),
            security_id=provider_security_id,
        )
        self._assets[candidate_id] = _DownloadedAsset(
            candidate_id=candidate_id,
            source_path=source_path,
            content_sha256=content_sha256,
            byte_size=byte_size,
            mime_type=mime_type,
        )
        self._exhibit_assets[candidate_id] = exhibit_assets
        return candidate

    @staticmethod
    def _hk_primary_entry(meta: dict[str, Any]) -> dict[str, Any]:
        files = meta.get("files")
        if not isinstance(files, list):
            raise DayuCliAdapterError("Dayu HK meta files must be an array")
        originals = [
            item
            for item in files
            if isinstance(item, dict) and item.get("source") == "original"
        ]
        pdf = next(
            (
                item
                for item in originals
                if str(item.get("name", "")).lower().endswith(".pdf")
            ),
            None,
        )
        if pdf is None:
            raise DayuCliAdapterError("Dayu HK meta has no original PDF")
        return pdf

    @staticmethod
    def _us_primary_entry(meta: dict[str, Any]) -> dict[str, Any]:
        primary = _required_text(meta.get("primary_document"), "primary_document")
        files = meta.get("files")
        if not isinstance(files, list):
            raise DayuCliAdapterError("Dayu SEC meta files must be an array")
        entry = next(
            (
                item
                for item in files
                if isinstance(item, dict) and item.get("name") == primary
            ),
            None,
        )
        if entry is None:
            raise DayuCliAdapterError("Dayu SEC primary document is missing from files")
        return entry

    @staticmethod
    def _us_exhibit_assets(
        meta: dict[str, Any],
        filing_dir: Path,
        primary_document: str,
        candidate_id: str,
        *,
        running: bool,
    ) -> tuple[_DownloadedAsset, ...]:
        """SEC filing 的 exhibit 资产（§三十 B2：闸门含 8-K）。

        判定与 dayu `pick_exhibit_files` 同构：`.htm/.html` 且文件名含 `dex99`/`ex99`，
        并排除 primary 自身。文件在 meta 里声明却不在磁盘上即失败（fail-closed）。

        Args:
            meta: filing 的 meta.json 对象。
            filing_dir: meta 所在的 filing 目录。
            primary_document: primary 文件名（排除项）。
            candidate_id: 所属 candidate（写入资产元数据）。
            running: 进程仍在写入时要求已有完整发布的元数据。

        Returns:
            按文件名排序的 exhibit 资产元组；无 exhibit 时为空。

        Raises:
            DayuCliAdapterError: files 不是数组，或声明的 exhibit 不在磁盘上。
        """

        files = meta.get("files")
        if not isinstance(files, list):
            raise DayuCliAdapterError("Dayu SEC meta files must be an array")
        assets: list[_DownloadedAsset] = []
        for item in files:
            if not isinstance(item, dict):
                continue
            name = _optional_text(item.get("name"))
            if name is None or name == primary_document:
                continue
            lowered = name.lower()
            if not lowered.endswith((".htm", ".html")):
                continue
            if "dex99" not in lowered and "ex99" not in lowered:
                continue
            source = (filing_dir / name).resolve(strict=False)
            if not source.is_file():
                raise DayuCliAdapterError(f"Dayu exhibit source is missing: {name}")
            claimed_size, digest = _asset_claim(source, item, running=running)
            assets.append(
                _DownloadedAsset(
                    candidate_id=candidate_id,
                    source_path=source,
                    content_sha256=digest,
                    byte_size=claimed_size if running else source.stat().st_size,
                    mime_type=_mime_type(name, item.get("content_type")),
                )
            )
        return tuple(sorted(assets, key=lambda asset: asset.source_path.name))


__all__ = [
    "DayuCliAdapterError",
    "DayuCliDownloadAdapter",
]
