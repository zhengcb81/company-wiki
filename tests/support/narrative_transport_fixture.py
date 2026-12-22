"""Isolated, real pipeline fixture for the narrative transport boundary."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import shutil
from typing import Any, Iterator

from company_wiki.automation.narrative_batch_request import NarrativeBatchItem
from company_wiki.automation.narrative_contracts import SourceRefValue
from company_wiki.automation.summary_pipeline import ModelTierSpec, summarize_item
from company_wiki.automation.summary_store import SummaryLedger
from company_wiki.source_catalog import SourceCatalog
from company_wiki.source_catalog.models import CatalogConfig, RootSpec
from company_wiki.source_catalog.narrative_artifact_store import (
    LocalNarrativeObjectStore,
    NarrativeArtifactStore,
)
from company_wiki.source_catalog.source_reader import SourceVersionReader
from support.narrative_model_fixture import ReplayNarrativeModel

TXT = (
    b"Full Conference Call Transcript\n"
    b"CEO: We launched a new product and expanded overseas capacity.\n"
    b"Questions & Answers\nAnalyst: Is commercial launch on schedule?\n"
)
EXPECTED_KEYS = (
    "canonical_entity_id",
    "market",
    "security_id",
    "document_kind",
    "fiscal_year",
    "fiscal_period",
)


def _pdf_bytes(text: str) -> bytes:
    import pytest

    fitz = pytest.importorskip("fitz")
    doc = fitz.open()
    try:
        page = doc.new_page()
        page.insert_text((72, 72), text, fontsize=12)
        return bytes(doc.tobytes())
    finally:
        doc.close()


def _new_catalog(root: Path, specs: list[dict[str, Any]]) -> tuple[SourceCatalog, SourceVersionReader, dict]:
    companies_root = root / "companies"
    catalog_dir = root / "catalog"
    by_sha: dict[str, bytes] = {}
    for spec in specs:
        doc_kind = str(spec.get("document_kind") or "annual_report")
        entity_name = str(spec.get("entity_name") or "Acme")
        directory = companies_root / entity_name
        if doc_kind == "investor_call_transcript":
            directory = directory / "raw" / "investor_relations" / "transcripts"
        elif doc_kind == "annual_report":
            directory = directory / "raw" / "financial_reports" / "annual"
        elif doc_kind in {"prospectus", "equity_offering_prospectus"}:
            directory = directory / "raw" / "prospectus"
        else:
            directory = directory / "raw" / "investor_relations"
        directory.mkdir(parents=True, exist_ok=True)
        file_path = directory / str(spec["name"])
        data = spec["data"]
        assert isinstance(data, bytes)
        file_path.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        sidecar: dict[str, Any] = {
            "schema_version": "1.0",
            "canonical_entity_id": "ent-acme",
            "display_name": "Acme",
            "market": "US",
            "security_id": "ACME",
            "document_kind": doc_kind,
            "fiscal_year": 2026,
            "period_end": "2026-06-30",
            "filing_date": "2026-08-01",
            "provider": "fixture",
            "provider_document_id": str(spec["name"]),
            "content_sha256": digest,
            "source_url": f"https://fixtures.invalid/sources/{spec['name']}",
            "source_title": spec.get("title") or file_path.stem,
            "language": str((spec.get("sidecar_overrides") or {}).get("language", "en")),
            "retrieved_at": "2026-08-02T00:00:00Z",
            "collector_name": "narrative_runtime_fixture",
            "collector_version": "1.0.0",
        }
        sidecar.update(dict(spec.get("sidecar_overrides") or {}))
        sidecar["content_sha256"] = digest
        file_path.with_name(file_path.name + ".source.json").write_text(
            json.dumps(sidecar, ensure_ascii=False, sort_keys=True), encoding="utf-8"
        )
        by_sha[digest] = data
    config = CatalogConfig(
        project_root=root,
        catalog_dir=catalog_dir,
        roots=(
            RootSpec(
                root_id="company_raw",
                path=companies_root,
                kind="company_raw",
                priority=10,
                adapter_id="company_raw_v1",
                read_only=False,
                reusable_for_filing=True,
                canonical_write_target="companies",
            ),
        ),
        reusable_root_kinds=("company_raw",),
    )
    catalog = SourceCatalog(config)
    catalog.scan()
    reader = SourceVersionReader(catalog)
    indexed = {}
    for digest, data in by_sha.items():
        row = catalog.reader.fetchone(
            """SELECT d.document_id, d.primary_source_id AS source_id
                 FROM documents d JOIN sources s ON s.source_id=d.primary_source_id
                WHERE d.source_status='active' AND s.content_sha256=?""",
            (digest,),
        )
        assert row is not None
        ref = reader.query_ref(row["document_id"], row["source_id"], digest)
        indexed[row["document_id"]] = (data, ref)
    return catalog, reader, indexed


@dataclass
class TransportFixture:
    root: Path
    config_path: Path
    raw_path: Path
    raw_bytes: bytes
    catalog: SourceCatalog
    reader: SourceVersionReader
    artifacts: NarrativeArtifactStore
    source_ref: SourceRefValue
    payload: bytes
    version: object
    expected_source: dict

    def read_request(self, narrative_ref: object, *, as_of_date: str = "2026-09-01") -> dict:
        return {
            "schema_version": "narrative-read-request/1",
            "narrative_ref": narrative_ref.to_dict(),
            "as_of_date": as_of_date,
            "expected_source": dict(self.expected_source),
        }


@contextmanager
def published_fixture(
    tmp_path: Path,
    *,
    kind: str = "txt",
    published: bool = True,
    source_spec: dict[str, object] | None = None,
    scoped_policy: bool = False,
) -> Iterator[TransportFixture]:
    """Create scratch raw/catalog and publish through the Wave 3A inline pipeline."""
    del scoped_policy
    baseline = tuple(sorted(p.name for p in tmp_path.iterdir()))
    root = tmp_path / "nt"
    assert not root.exists()
    root.mkdir()
    catalog = None
    try:
        transcript = kind in {"txt", "json"}
        if kind == "json":
            data = json.dumps(
                [
                    {
                        "symbol": "ACME",
                        "year": 2026,
                        "quarter": 2,
                        "date": "2026-08-01 12:00:00",
                        "content": TXT.decode("utf-8"),
                    }
                ],
                ensure_ascii=False,
            ).encode("utf-8")
        elif kind in {"pdf", "skip"}:
            data = _pdf_bytes(
                "This policy describes meeting administration procedures."
                if kind == "skip"
                else "Company launched a new product and expanded overseas capacity for customers."
            )
        else:
            data = TXT
        suffix = "json" if kind == "json" else "txt" if transcript else "pdf"
        source_kind = (
            "investor_call_transcript"
            if transcript
            else ("ir_policy" if kind == "skip" else "annual_report")
        )
        title = "投资者关系管理办法（2025年8月）.pdf" if kind == "skip" else "ACME business update"
        spec: dict[str, Any] = {
            "name": f"source.{suffix}",
            "data": data,
            "title": title,
            "document_kind": source_kind,
            "sidecar_overrides": {"fiscal_period": "Q2" if transcript else "FY"},
        }
        if source_spec is not None:
            spec.update(source_spec)
            data = spec["data"]
            assert isinstance(data, bytes)
            if "language" in spec:
                spec["sidecar_overrides"] = {
                    **dict(spec.get("sidecar_overrides") or {}),
                    "language": spec["language"],
                }
        catalog, reader, indexed = _new_catalog(root, [spec])
        _, source = next(iter(indexed.values()))
        source_ref = SourceRefValue.from_dict(
            {
                "schema_version": source.schema_version,
                "document_id": source.document_id,
                "source_id": source.source_id,
                "content_sha256": source.content_sha256,
                "byte_size": source.byte_size,
                "mime_type": source.mime_type,
            }
        )
        metadata = reader.describe_version(source)
        artifacts = NarrativeArtifactStore(
            catalog.store, LocalNarrativeObjectStore(catalog.config.catalog_dir)
        )
        ledger = SummaryLedger(root / ".source_catalog" / "automation.sqlite3")
        tier = ModelTierSpec(
            provider="replay",
            model_options={
                "model_id": "fixture-v1",
                "endpoint": "https://example.invalid/v1/chat/completions",
                "api_key_env": "TEST_API_KEY",
            },
            pricing_version="replay/1",
            input_micro_usd_per_million_tokens=0,
            output_micro_usd_per_million_tokens=0,
            model_override=ReplayNarrativeModel(),
        )
        outcome = summarize_item(
            NarrativeBatchItem("raw", source_ref=source_ref),
            run_id="transport-fixture-run",
            reader=reader,
            artifacts=artifacts,
            ledger=ledger,
            tiers=[tier],
            isolate_pdf=False,
        )
        assert outcome.artifact_ref is not None, outcome
        with catalog.store.transaction() as connection:
            connection.execute(
                "UPDATE narrative_artifact_versions SET created_at=?, activated_at=? WHERE artifact_version_id=?",
                (
                    "2026-09-28T22:02:00Z",
                    "2026-09-28T22:03:00Z",
                    outcome.artifact_ref["artifact_version_id"],
                ),
            )
        version, payload = artifacts.read_visible(
            document_id=source.document_id,
            source_id=source.source_id,
            source_sha256=source.content_sha256,
        )
        if not published:
            with catalog.store.transaction() as connection:
                connection.execute(
                    "UPDATE narrative_artifact_versions SET status='prepared' WHERE artifact_version_id=?",
                    (version.artifact_version_id,),
                )
        raw_path = next((root / "companies").rglob(str(spec["name"])))
        config_dir = root / "config"
        config_dir.mkdir()
        config_path = config_dir / "source_catalog.yaml"
        config_path.write_text(
            json.dumps(
                {
                    "schema_version": "1.0",
                    "catalog_dir": str(catalog.config.catalog_dir),
                    "roots": [
                        {
                            "root_id": "company_raw",
                            "path": str(root / "companies"),
                            "kind": "company_raw",
                            "priority": 10,
                            "adapter_id": "company_raw_v1",
                            "read_only": True,
                            "reusable_for_filing": True,
                        }
                    ],
                    "reusable_root_kinds": ["company_raw"],
                }
            ),
            encoding="utf-8",
        )
        fixture = TransportFixture(
            root,
            config_path,
            raw_path,
            data,
            catalog,
            reader,
            artifacts,
            source_ref,
            payload,
            version,
            {key: metadata[key] for key in EXPECTED_KEYS},
        )
        yield fixture
        assert hashlib.sha256(raw_path.read_bytes()).hexdigest() == source.content_sha256
    finally:
        if catalog is not None:
            catalog.close()
        assert root.resolve().parent == tmp_path.resolve()
        shutil.rmtree(root)
        assert tuple(sorted(p.name for p in tmp_path.iterdir())) == baseline
