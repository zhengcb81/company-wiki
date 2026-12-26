"""Durable coordinates of an exact selected FMP capture."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
from pathlib import Path
import re
from typing import TYPE_CHECKING, Any, Protocol

from company_wiki.atomic_file import atomic_output
from company_wiki.file_mutex import win32_filesystem_path
from company_wiki.wire_json import canonical_json, parse_json

if TYPE_CHECKING:
    from .service import SourceCatalog
    from .source_request import SourceRequest


class _TranscriptViewLike(Protocol):
    @property
    def listing(self) -> TranscriptListing | None: ...
    @property
    def record(self) -> Any: ...
    @property
    def source_ref(self) -> Any: ...
    @property
    def projection_id(self) -> str: ...


_RECORD_KEY = re.compile(r"fmp-record/1:[0-9a-f]{64}")
_SHA = re.compile(r"[0-9a-f]{64}")
_INDEX_SCHEMA = "fmp-transcript-view-scope-index/1"


def _wire(value: dict[str, Any]) -> bytes:
    return canonical_json(value).encode("utf-8")


@dataclass(frozen=True)
class TranscriptListing:
    entity: str
    market: str
    security_id: str
    exchange: str
    provider: str

    def __post_init__(self) -> None:
        if (self.provider != "fmp"
                or not all(isinstance(value, str) and value.strip() == value and value
                           for value in (self.entity, self.market, self.security_id, self.exchange))):
            raise ValueError("selected FMP capture has no exact supported listing")

    @classmethod
    def from_request(cls, request: SourceRequest, exchange: str) -> TranscriptListing:
        if request.market is None or request.security_id is None or request.provider not in {None, "fmp"}:
            raise ValueError("selected FMP capture has no exact listing")
        return cls(request.entity, request.market, request.security_id, exchange.upper(), "fmp")


class TranscriptScopeIndex:
    """Small owner-local index of one listing and fiscal period, never raw bytes."""

    def __init__(self, catalog: SourceCatalog, *, request: SourceRequest, exchange: str) -> None:
        self.listing = TranscriptListing.from_request(request, exchange)
        if (request.document_kind != "investor_call_transcript"
                or request.fiscal_year is None or request.fiscal_period not in {"Q1", "Q2", "Q3", "Q4"}):
            raise ValueError("selected FMP capture has no exact fiscal period")
        self._identity = {"listing": asdict(self.listing), "fiscal_year": request.fiscal_year,
                          "fiscal_period": request.fiscal_period}
        digest = hashlib.sha256(_wire(self._identity)).hexdigest()
        root = Path(catalog.config.catalog_dir).resolve() / "transcript-view-scopes"
        self._dir = win32_filesystem_path(root / digest)
        if win32_filesystem_path(self._dir.resolve()) != self._dir:
            raise ValueError("selected FMP scope index is not owner-local")

    def _path(self, record_key: str, parent_sha: str) -> Path:
        if _RECORD_KEY.fullmatch(record_key) is None or _SHA.fullmatch(parent_sha) is None:
            raise ValueError("selected FMP capture has invalid immutable keys")
        digest = hashlib.sha256(_wire({"record_key": record_key, "parent_sha256": parent_sha})).hexdigest()
        path = win32_filesystem_path(self._dir / (digest + ".json"))
        if win32_filesystem_path(path.resolve()) != path:
            raise ValueError("selected FMP scope entry is not owner-local")
        return path

    def _write(self, record_key: str, parent_sha: str, projection_id: str | None) -> None:
        path = self._path(record_key, parent_sha)
        path.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "schema_version": _INDEX_SCHEMA, "scope": self._identity, "record_key": record_key,
            "parent_sha256": parent_sha, "projection_id": projection_id,
        }
        data = _wire(entry) + b"\n"
        if path.exists() and path.read_bytes() == data:
            return
        with atomic_output(path, sync=True) as stream:
            stream.write(data)

    def mark_pending(self, *, record_key: str, parent_sha: str) -> None:
        """Keep evidence of an observed capture before publication can fail."""
        if not self._path(record_key, parent_sha).exists():
            self._write(record_key, parent_sha, None)

    def publish(self, view: _TranscriptViewLike) -> None:
        if view.listing != self.listing:
            raise ValueError("selected FMP view differs from its listing index")
        self._write(view.record.key, view.source_ref.content_sha256, view.projection_id)

    def lookup(self, record_key: str) -> tuple[str, str | None]:
        if not isinstance(record_key, str) or _RECORD_KEY.fullmatch(record_key) is None:
            raise ValueError("selected FMP scope lookup requires a record key")
        try:
            paths = tuple(self._dir.iterdir())
        except FileNotFoundError:
            return "not_found", None
        found: set[str] = set()
        seen, pending = False, False
        for path in paths:
            if path.suffix != ".json":
                continue
            seen = True
            try:
                path = win32_filesystem_path(path)
                value = (parse_json(path.read_text(encoding="utf-8"))
                         if win32_filesystem_path(path.resolve()) == path else None)
                if (not isinstance(value, dict) or value.get("schema_version") != _INDEX_SCHEMA
                        or value.get("scope") != self._identity
                        or path != self._path(value["record_key"], value["parent_sha256"])):
                    raise ValueError("selected FMP scope entry is invalid")
                if value["record_key"] == record_key:
                    projection = value.get("projection_id")
                    if isinstance(projection, str):
                        found.add(projection)
                    else:
                        pending = True
            except (KeyError, TypeError, OSError, ValueError):
                pending = True
        if len(found) == 1:
            return "found", next(iter(found))
        if len(found) > 1:
            return "ambiguous", None
        if pending:
            return "pending", None
        return ("scope_present" if seen else "not_found"), None
