"""R4 phase-B step B05 acceptance: metadata merge keeps provenance, never a whole column.

B05's design (b-design §B05): the scanner merges document metadata from several
captures of the same content-addressed document.  It must

  1. record per-field **provenance** under the reserved key ``r4_provenance``
     (``{"schema_version": "1.0", "fields": {field: {source_id, observed_at,
     value_hash}}}``) — hashes only, **never raw text fragments**;
  2. keep every OTHER key that lives in ``documents.metadata_json`` — before
     B05 the ``prefer_new`` branch replaced the whole column, which silently
     dropped receipts written by other modules (for example the
     ``prompt_injection_review`` receipt that ``resolver`` exposes as
     ``prompt_injection_status``);
  3. leave the container shape alone, so the SQL pushdown filters that read
     ``json_extract(metadata_json, '$.acquisition.fiscal_year')`` keep working.

Cases below are RED until the merge implements the reserved key; they are the
F10 landing point for the step.  Matrix items: L08 (phase-B acceptance map, reverse-coverage
section; step B05 claims these, and the cases below are what exercises them).

Product code is NOT modified by this file.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from pathlib import Path

import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from company_wiki.source_catalog.models import RootSpec  # noqa: E402

BODY = b"%PDF-1.4 r4b05-provenance"
DIGEST = hashlib.sha256(BODY).hexdigest()
CANARY = "DO-NOT-STORE-THIS-RAW-FRAGMENT-7f3c1b9d4e2a"


@pytest.fixture(autouse=True)
def close_fixture_catalogs(monkeypatch):
    """The fixture factory owns cached readers, including assertion failures."""
    created = []
    original = _catalog

    def tracked(*args, **kwargs):
        catalog = original(*args, **kwargs)
        created.append(catalog)
        return catalog

    monkeypatch.setattr(sys.modules[__name__], "_catalog", tracked)
    try:
        yield
    finally:
        for catalog in created:
            catalog.close()


def _sidecar(
    *,
    url: str | None = "https://sec.gov/x/2025",
    market: str | None = "US",
    security_id: str | None = "ACME",
    provider_document_id: str | None = "doc-1",
    fiscal_year: int | None = 2025,
    document_kind: str | None = "annual_report",
    extra: dict | None = None,
) -> dict:
    payload = {
        "schema_version": "1.0",
        "canonical_entity_id": "ent-acme",
        "display_name": "Acme",
        "fiscal_year": fiscal_year,
        "period_end": "2025-12-31",
        "filing_date": "2026-02-20",
        "form_type": "10-K",
        "provider": "sec",
        "content_sha256": DIGEST,
    }
    if document_kind is not None:
        payload["document_kind"] = document_kind
    if url is not None:
        payload["source_url"] = url
    if market is not None:
        payload["market"] = market
    if security_id is not None:
        payload["security_id"] = security_id
    if provider_document_id is not None:
        payload["provider_document_id"] = provider_document_id
    if extra:
        payload.update(extra)
    return payload


def _write_copy(directory: Path, sidecar: dict, name: str = "2025.pdf") -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_bytes(BODY)
    (directory / f"{name}.source.json").write_text(
        json.dumps(sidecar, ensure_ascii=False), encoding="utf-8"
    )


def _roots(*specs: tuple[str, Path, int]) -> list[RootSpec]:
    return [
        RootSpec(
            root_id,
            path,
            "company_raw" if root_id == "company_raw" else "directory",
            priority=priority,
            adapter_id=(
                "company_raw_v1" if root_id == "company_raw" else "sidecar_filing_v1"
            ),
            read_only=root_id != "company_raw",
            reusable_for_filing=True,
            canonical_write_target="companies" if root_id == "company_raw" else None,
        )
        for root_id, path, priority in specs
    ]


def _catalog(tmp_path: Path, roots: list[RootSpec]):
    from company_wiki.source_catalog import CatalogConfig, SourceCatalog

    return SourceCatalog(
        CatalogConfig(
            project_root=tmp_path,
            catalog_dir=tmp_path / ".source_catalog",
            reusable_root_kinds=("company_raw", "directory"),
            roots=tuple(roots),
        )
    )


def _scan(tmp_path: Path, roots: list[RootSpec]):
    catalog = _catalog(tmp_path, roots)
    catalog.scan()
    return catalog


def _fetchone(catalog, sql: str, params: tuple = ()):
    return catalog.store.fetchone(sql, params)


def _metadata(catalog, document_id: str) -> dict:
    row = _fetchone(
        catalog, "SELECT metadata_json FROM documents WHERE document_id=?", (document_id,)
    )
    assert row is not None, document_id
    return json.loads(row["metadata_json"] or "{}")


def _sole_document_id(catalog) -> str:
    """The filing document itself — sidecars are ingested as their own sources,
    so "the first document" is not necessarily the filing."""
    rows = _fetchall(
        catalog,
        "SELECT document_id FROM documents WHERE document_kind='annual_report' "
        "ORDER BY document_id",
    )
    assert len(rows) == 1, rows
    return str(rows[0]["document_id"])


def _fetchall(catalog, sql: str, params: tuple = ()):
    return [dict(row) for row in catalog.store.fetchall(sql, params)]


def _receipt(catalog, document_id: str) -> None:
    con = sqlite3.connect(f"file:{catalog.config.database_path}?mode=rw", uri=True)
    try:
        row = con.execute(
            "SELECT metadata_json FROM documents WHERE document_id=?",
            (document_id,),
        ).fetchone()
        state = json.loads(row[0] or "{}")
        state["sibling_module_receipt"] = {
            "status": "kept",
            "reviewer": "r4b05-test",
            "recorded_at": "2026-09-12T00:00:00Z",
        }
        con.execute(
            "UPDATE documents SET metadata_json=? WHERE document_id=?",
            (json.dumps(state, sort_keys=True), document_id),
        )
        con.commit()
    finally:
        con.close()


def test_metadata_merge_consumes_the_observed_document_value_once(tmp_path, monkeypatch):
    companies = tmp_path / "companies"
    home = companies / "Acme" / "raw"
    sidecar = _sidecar()
    _write_copy(home, sidecar)
    catalog = _scan(tmp_path, _roots(("company_raw", companies, 10)))
    document_id = _sole_document_id(catalog)
    marker = "only present in persisted catalog metadata"
    state = _metadata(catalog, document_id)
    state["test_marker"] = marker
    wire = json.dumps(state, sort_keys=True)
    with catalog.store.transaction() as connection:
        connection.execute("UPDATE documents SET metadata_json=? WHERE document_id=?",
                           (wire, document_id))
    _write_copy(home, {**sidecar, "document_title": "Updated title on rescan"})
    loads = json.loads
    decoded = []

    def track(raw, *args, **kwargs):
        if raw == wire:
            decoded.append(raw)
        return loads(raw, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(json, "loads", track)
        catalog.scan()
    assert decoded == [wire]
    assert _metadata(catalog, document_id)["test_marker"] == marker


# ---------------------------------------------------------------------------
# The reserved key: present, hashed, schema-versioned, additive
# ---------------------------------------------------------------------------


def test_r4b05_merge_records_provenance_without_replacing_the_column(tmp_path):
    """A second capture with richer metadata (same bytes) enters through the
    ``prefer_new`` path: the new business metadata wins, but the column is
    merged — unrelated keys survive and ``r4_provenance`` records the fields."""
    companies = tmp_path / "companies"
    dropbox = tmp_path / "Dropbox" / "Stock"
    _write_copy(
        companies / "Acme" / "raw" / "financial_reports" / "annual",
        _sidecar(url=None, market=None, security_id=None, provider_document_id=None),
    )
    # both roots are configured up front; the second one is EMPTY for the first
    # scan and only gets its copy before the rescan below.  The second root sits
    # at the SAME priority tier, which is what lets the merge branch run.
    catalog = _catalog(
        tmp_path,
        _roots(("company_raw", companies, 10), ("dropbox_stock", dropbox, 10)),
    )
    catalog.scan()
    document_id = _sole_document_id(catalog)
    _receipt(catalog, document_id)
    stored_before = _metadata(catalog, document_id)
    assert "sibling_module_receipt" in stored_before, stored_before

    # a second copy of the SAME bytes in another root, with complete identity
    _write_copy(dropbox, _sidecar(extra={"unrelated_canary": CANARY}))
    catalog.scan()

    metadata = _metadata(catalog, document_id)
    # 1. the receipt written by another module is still there (B05's core fix)
    assert metadata.get("sibling_module_receipt", {}).get("status") == "kept", metadata
    # 2. the richer business metadata won
    assert metadata["acquisition"]["source_url"] == "https://sec.gov/x/2025", metadata
    # 3. the reserved provenance key exists, is versioned and covers fields
    provenance = metadata.get("r4_provenance")
    assert isinstance(provenance, dict), metadata
    assert provenance["schema_version"] == "1.0", provenance
    fields = provenance["fields"]
    assert fields, provenance
    for name, record in fields.items():
        assert set(record) == {"value", "sources", "conflicts"}, (name, record)
        assert isinstance(record["value"], str) and record["value"], record
        assert isinstance(record["sources"], list), (name, record)
        for source in record["sources"]:
            assert set(source) == {
                "source_id",
                "observed_at",
                "role",
                "declared",
            }, source
    # 4. hashes only: the unrelated canary text is nowhere in the provenance
    assert CANARY not in json.dumps(provenance, ensure_ascii=False)


def test_r4b05_merge_without_prefer_new_still_records_provenance(tmp_path):
    """When the stored metadata is already the richer one, the merge must keep
    it (no downgrade) and still refresh the provenance block."""
    companies = tmp_path / "companies"
    other = tmp_path / "future_lake"
    _write_copy(
        companies / "Acme" / "raw" / "financial_reports" / "annual",
        _sidecar(),
    )
    catalog = _catalog(
        tmp_path,
        _roots(("company_raw", companies, 10), ("future_lake", other, 10)),
    )
    catalog.scan()
    document_id = _sole_document_id(catalog)

    # a poorer copy of the same bytes lands in the SAME priority tier
    _write_copy(other, _sidecar(url=None, market=None, security_id=None))
    catalog.scan()

    metadata = _metadata(catalog, document_id)
    assert metadata["acquisition"]["source_url"] == "https://sec.gov/x/2025", metadata
    assert metadata.get("r4_provenance", {}).get("schema_version") == "1.0", metadata


# ---------------------------------------------------------------------------
# A real disagreement is kept, never resolved by priority
# ---------------------------------------------------------------------------


def _corrupt_metadata(catalog, document_id: str, raw: str | None) -> None:
    """Overwrite the shared column in the TEMP catalog (never a production catalog).

    The column is written by several modules, so a caller-visible malformed shape is a
    legitimate input to test - that is exactly the case B-VR06-02's second half found
    (work package b05-read-side-malformed-columns)."""
    con = sqlite3.connect(f"file:{catalog.config.database_path}?mode=rw", uri=True)
    try:
        con.execute(
            "UPDATE documents SET metadata_json=? WHERE document_id=?", (raw, document_id)
        )
        con.commit()
    finally:
        con.close()


MALFORMED_SHARED_COLUMNS = (
    ("invalid JSON", "{not json"),
    ("provenance fields as a list", json.dumps({"r4_provenance": {"fields": ["title"]}})),
    ("provenance key as a list", json.dumps({"r4_provenance": ["title"]})),
    ("payload is a JSON array", json.dumps(["r4_provenance"])),
    # RecursionError is a RuntimeError, so it escaped the first version of the guard
    # (B-VR05M-02): 5000 nested arrays is valid JSON that json.loads cannot decode.
    ("deeply nested JSON", "[" * 5000),
    # NOTE: a NULL column is NOT a reachable shape - `documents.metadata_json` is
    # declared NOT NULL (sqlite3.IntegrityError on an UPDATE attempt, measured), so the
    # reachable "empty" form is the empty string, which the read side maps to {}.
    ("empty string", ""),
)


def test_r4b05_malformed_shared_column_is_blocked_never_a_crash(tmp_path):
    """B-VR06-02's second half: the READ side must not assume the shared column's shape.

    Before this case `query_filing_candidates` raised straight out of the read path -
    JSONDecodeError for invalid JSON, AttributeError when `r4_provenance.fields` was a
    list (and for a list payload) - so a data problem became a process failure, and the
    read side and the B06 envelope disagreed about the same document (the envelope
    answered "no conflict" and labelled it verified_input, the fail-open direction)."""
    companies = tmp_path / "companies"
    _write_copy(
        companies / "Acme" / "raw" / "financial_reports" / "annual",
        _sidecar(),
        "acme-2025-annual.pdf",
    )
    catalog = _catalog(tmp_path, _roots(("company_raw", companies, 10)))
    catalog.scan()
    document_id = _sole_document_id(catalog)

    for label, raw in MALFORMED_SHARED_COLUMNS:
        _corrupt_metadata(catalog, document_id, raw)
        candidates = catalog.query_filing_candidates(
            document_kind="annual_report", source_statuses=("active",)
        )
        assert candidates, label
        candidate = candidates[0]
        if raw == "":
            # an empty column is "no metadata", not a malformed one
            assert candidate["metadata_status"] == "ok", (label, candidate)
            assert candidate["metadata_problem"] is None, (label, candidate)
            continue
        assert candidate["metadata_status"] == "blocked", (label, candidate)
        assert candidate["metadata_problem"] == "unreadable_metadata", (label, candidate)
        assert candidate["provenance"] == {}, (label, candidate)


def test_r4b05_a_well_formed_column_reports_no_problem(tmp_path):
    """The explicit problem field must stay empty for a normal document, or the new
    state would be noise instead of a signal."""
    companies = tmp_path / "companies"
    _write_copy(
        companies / "Acme" / "raw" / "financial_reports" / "annual",
        _sidecar(),
        "acme-2025-annual.pdf",
    )
    catalog = _catalog(tmp_path, _roots(("company_raw", companies, 10)))
    catalog.scan()
    candidate = catalog.query_filing_candidates(
        document_kind="annual_report", source_statuses=("active",)
    )[0]
    assert candidate["metadata_status"] == "ok", candidate
    assert candidate["metadata_problem"] is None, candidate


def test_r4b05_a_rescan_survives_a_malformed_existing_column(tmp_path):
    """B-VR05M-04: the ingest path merges metadata on a re-scan, and it caught only
    JSONDecodeError - so a VALID-JSON non-object payload (an array) fell through and
    `existing_meta.get(...)` raised AttributeError inside the scanner.  A malformed
    column means "nothing to merge", never a crash while re-indexing."""
    companies = tmp_path / "companies"
    _write_copy(
        companies / "Acme" / "raw" / "financial_reports" / "annual",
        _sidecar(),
        "acme-2025-annual.pdf",
    )
    catalog = _catalog(tmp_path, _roots(("company_raw", companies, 10)))
    catalog.scan()
    document_id = _sole_document_id(catalog)

    for label, raw in (("payload is an array", "[]"), ("deeply nested", "[" * 5000)):
        _corrupt_metadata(catalog, document_id, raw)
        catalog.scan()  # must not raise
        rows = _fetchall(
            catalog, "SELECT document_id FROM documents WHERE document_id=?", (document_id,)
        )
        assert rows, label


def test_r4b05_a_field_conflict_is_named_as_such(tmp_path):
    """B-VR05M-05 (P3): `metadata_problem="field_conflicts"` was asserted by nothing, so
    a change that collapsed the two blocked reasons would have gone unnoticed.  A real
    conflict must be distinguishable from an unreadable column."""
    companies = tmp_path / "companies"
    dropbox = tmp_path / "Dropbox" / "Stock"
    _write_copy(
        companies / "Acme" / "raw" / "financial_reports" / "annual",
        _sidecar(),
        "acme-2025-annual.pdf",
    )
    catalog = _catalog(
        tmp_path,
        _roots(("company_raw", companies, 10), ("dropbox_stock", dropbox, 10)),
    )
    catalog.scan()
    _write_copy(dropbox, _sidecar(), "acme-2025-annual-restated.pdf")
    catalog.scan()

    candidate = catalog.query_filing_candidates(
        document_kind="annual_report", source_statuses=("active",)
    )[0]
    assert candidate["metadata_status"] == "blocked", candidate
    assert candidate["metadata_problem"] == "field_conflicts", candidate
    assert candidate["conflicts"] == ["title"], candidate


def test_r4b05_malformed_column_survives_the_fiscal_year_filter(tmp_path):
    """B-VR05M-01 (P0): the SQL `json_extract` period filter runs BEFORE the Python
    guard, so `query_filing_candidates(fiscal_year=...)` raised
    `sqlite3.OperationalError: malformed JSON` for `{not json` - and even for the empty
    string the same commit called legitimate.

    The FILTERED call must now survive every shape, with the behaviour split by what the
    filter can legitimately do:
      * a column that is not valid JSON is kept VISIBLE and blocked (`NOT json_valid`):
        silently dropping it would make the blocked state unreachable for exactly the
        period queries that asked for one;
      * a column that IS valid JSON but carries malformed provenance is simply not a
        match for the requested period, so the filter excludes it - the pre-existing
        filter semantics, unchanged for well-formed rows too.
    """
    companies = tmp_path / "companies"
    _write_copy(
        companies / "Acme" / "raw" / "financial_reports" / "annual",
        _sidecar(),
        "acme-2025-annual.pdf",
    )
    catalog = _catalog(tmp_path, _roots(("company_raw", companies, 10)))
    catalog.scan()
    document_id = _sole_document_id(catalog)

    not_valid_json = (
        ("invalid JSON", "{not json"),
        ("deeply nested JSON", "[" * 5000),
        ("empty string", ""),
    )
    for label, raw in not_valid_json:
        _corrupt_metadata(catalog, document_id, raw)
        # B-VR05M2-05 correction: under a PERIOD filter an unreadable row is not a match
        # (its period cannot be established).  It must not be returned - keeping it
        # visible let a corrupted row take the limit and shadow a genuine match - and it
        # must still be reported as blocked by the UNFILTERED read.
        assert (
            catalog.query_filing_candidates(
                document_kind="annual_report", source_statuses=("active",), fiscal_year=2025
            )
            == []
        ), f"{label}: an unreadable row was returned as a period match"
        unfiltered = catalog.query_filing_candidates(
            document_kind="annual_report", source_statuses=("active",)
        )
        assert unfiltered, f"{label}: the document vanished from the unfiltered read"
        expected_status = "ok" if raw == "" else "blocked"
        assert unfiltered[0]["metadata_status"] == expected_status, (label, unfiltered[0])

    valid_json_malformed_provenance = (
        ("provenance fields as a list", json.dumps({"r4_provenance": {"fields": ["title"]}})),
        ("provenance key as a list", json.dumps({"r4_provenance": ["title"]})),
        ("payload is a JSON array", json.dumps(["r4_provenance"])),
    )
    for label, raw in valid_json_malformed_provenance:
        _corrupt_metadata(catalog, document_id, raw)
        candidates = catalog.query_filing_candidates(
            document_kind="annual_report", source_statuses=("active",), fiscal_year=2025
        )
        assert candidates == [], f"{label}: a document with no matching period was returned"
        # ... and without the period filter it is visible and blocked (other cases)
        unfiltered = catalog.query_filing_candidates(
            document_kind="annual_report", source_statuses=("active",)
        )
        assert unfiltered and unfiltered[0]["metadata_status"] == "blocked", (label, unfiltered)

    # the period filter still filters a WELL-FORMED column by period
    _corrupt_metadata(
        catalog, document_id, json.dumps({"acquisition": {"fiscal_year": 2024}})
    )
    assert (
        catalog.query_filing_candidates(
            document_kind="annual_report", source_statuses=("active",), fiscal_year=2025
        )
        == []
    ), "the fiscal_year filter stopped filtering"


def test_r4b05_an_unreadable_row_cannot_shadow_a_genuine_period_match(tmp_path):
    """B-VR05M2-05 (P3, measured by the verifier): with `NOT json_valid(...)` in the
    clause, a corrupted row could occupy `limit` and the genuine period match was
    omitted - a lost answer, worse than a row that cannot be shown to match.  Here two
    documents exist (one corrupted, one genuine 2025) and a limit=1 period query must
    return the genuine one."""
    companies = tmp_path / "companies"
    _write_copy(
        companies / "Acme" / "raw" / "financial_reports" / "annual",
        _sidecar(),
        "acme-2025-annual.pdf",
    )
    # a SECOND filing with different bytes, so it is its own document
    other_body = b"%PDF-1.4 r4b05-provenance-second-filing"
    other = companies / "Beta" / "raw" / "financial_reports" / "annual"
    other.mkdir(parents=True, exist_ok=True)
    (other / "beta-2025-annual.pdf").write_bytes(other_body)
    (other / "beta-2025-annual.pdf.source.json").write_text(
        json.dumps(
            _sidecar(
                security_id="BETA",
                provider_document_id="doc-2",
                extra={
                    "canonical_entity_id": "ent-beta",
                    "display_name": "Beta",
                    "content_sha256": hashlib.sha256(other_body).hexdigest(),
                },
            ),
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    catalog = _catalog(tmp_path, _roots(("company_raw", companies, 10)))
    catalog.scan()
    rows = _fetchall(catalog, "SELECT document_id, metadata_json FROM documents")
    assert len(rows) == 2, rows
    corrupted = sorted(row["document_id"] for row in rows)[0]
    _corrupt_metadata(catalog, corrupted, "{not json")

    candidates = catalog.query_filing_candidates(
        document_kind="annual_report", source_statuses=("active",), fiscal_year=2025,
        limit=1,
    )
    assert len(candidates) == 1, candidates
    assert candidates[0]["document_id"] != corrupted, (
        "the corrupted row was returned as the period match and shadowed the genuine one"
    )
    assert candidates[0]["metadata_status"] == "ok", candidates[0]


def test_r4b05_true_conflict_keeps_every_candidate_and_blocks_the_read_side(tmp_path):
    """Two captures of the same bytes disagree on ``title`` (different file
    names, same priority tier).  The stored value stays as the single value,
    BOTH candidates are recorded under the field, and the read contract reports
    the document as blocked instead of quietly preferring one side."""
    companies = tmp_path / "companies"
    dropbox = tmp_path / "Dropbox" / "Stock"
    _write_copy(
        companies / "Acme" / "raw" / "financial_reports" / "annual",
        _sidecar(),
        "acme-2025-annual.pdf",
    )
    catalog = _catalog(
        tmp_path,
        _roots(("company_raw", companies, 10), ("dropbox_stock", dropbox, 10)),
    )
    catalog.scan()
    document_id = _sole_document_id(catalog)
    stored_title = _fetchone(
        catalog, "SELECT title FROM documents WHERE document_id=?", (document_id,)
    )["title"]

    # same bytes, same tier, but the file name says something else
    _write_copy(dropbox, _sidecar(), "acme-2025-annual-restated.pdf")
    catalog.scan()

    metadata = _metadata(catalog, document_id)
    title_record = metadata["r4_provenance"]["fields"]["title"]
    assert title_record["conflicts"], title_record
    hashes = {item["value_hash"] for item in title_record["conflicts"]}
    assert len(hashes) == 2, title_record
    # the stored single value did not flip, and it is still the document title
    row = _fetchone(
        catalog, "SELECT title FROM documents WHERE document_id=?", (document_id,)
    )
    assert row["title"] == stored_title, row

    candidate = catalog.query_filing_candidates(
        document_kind="annual_report", source_statuses=("active",)
    )[0]
    assert candidate["metadata_status"] == "blocked", candidate["conflicts"]
    assert candidate["conflicts"] == ["title"], candidate["conflicts"]
    assert candidate["provenance"]["title"]["conflicts"], candidate["provenance"]


def test_r4b05_later_capture_fills_a_missing_column(tmp_path):
    """The capture_ready recovery path must survive: a column the stored row does
    NOT have yet is filled by a later capture (fill a gap, never overwrite)."""
    companies = tmp_path / "companies"
    dropbox = tmp_path / "Dropbox" / "Stock"
    _write_copy(
        companies / "Acme" / "raw" / "financial_reports" / "annual",
        _sidecar(fiscal_year=None),
    )
    catalog = _catalog(
        tmp_path,
        _roots(("company_raw", companies, 10), ("dropbox_stock", dropbox, 10)),
    )
    catalog.scan()
    document_id = _sole_document_id(catalog)
    con = sqlite3.connect(f"file:{catalog.config.database_path}?mode=rw", uri=True)
    con.execute(
        "UPDATE documents SET published_date=NULL WHERE document_id=?", (document_id,)
    )
    con.commit()
    con.close()

    _write_copy(dropbox, _sidecar(), "acme-2025-annual.pdf")
    catalog.scan()

    row = _fetchone(
        catalog,
        "SELECT published_date, title FROM documents WHERE document_id=?",
        (document_id,),
    )
    assert row["published_date"] == "2026-02-20", row
    metadata = _metadata(catalog, document_id)
    assert metadata["r4_provenance"]["fields"]["published_date"]["value"], metadata


def test_r4b05_conflict_record_survives_scan_order_and_agreement(tmp_path):
    """B-VR05-01 (P1): conflict preservation must not depend on scan order, and
    a later capture that AGREES must not erase a recorded conflict."""
    def build(base: Path, order: tuple[str, str]) -> dict:
        companies = base / "companies"
        dropbox = base / "Dropbox" / "Stock"
        third = base / "future_lake"
        specs = {
            "company_raw": ("company_raw", companies, 10),
            "dropbox_stock": ("dropbox_stock", dropbox, 10),
            "future_lake": ("future_lake", third, 10),
        }
        # all three roots are configured up front; only the first two hold a copy
        # for the first scan, the third one gets its copy before the rescan
        roots = _roots(specs[order[0]], specs[order[1]], specs["future_lake"])
        _write_copy(
            companies / "Acme" / "raw" / "financial_reports" / "annual",
            _sidecar(),
            "acme-2025-annual.pdf",
        )
        _write_copy(dropbox, _sidecar(), "acme-2025-annual-restated.pdf")
        catalog = _catalog(base, roots)
        catalog.scan()
        document_id = _sole_document_id(catalog)
        # a THIRD capture that agrees with whichever title was stored first
        return {
            "catalog": catalog,
            "document_id": document_id,
            "third": third,
            "stored_title": _fetchone(
                catalog, "SELECT title FROM documents WHERE document_id=?", (document_id,)
            )["title"],
        }

    records = []
    for built in (
        (tmp_path / "order_a", ("company_raw", "dropbox_stock")),
        (tmp_path / "order_b", ("dropbox_stock", "company_raw")),
    ):
        base, order = built
        entry = build(base, order)
        record = _metadata(entry["catalog"], entry["document_id"])[
            "r4_provenance"
        ]["fields"]["title"]
        # both candidates must be recorded, whichever root was scanned first
        assert len(record["conflicts"]) >= 2, record
        entry["conflict_hashes"] = sorted(
            item["value_hash"] for item in record["conflicts"]
        )
        candidate = entry["catalog"].query_filing_candidates(
            document_kind="annual_report", source_statuses=("active",)
        )[0]
        assert candidate["metadata_status"] == "blocked", candidate["conflicts"]
        records.append(entry)

    # the conflict record is IDENTICAL in both scan orders.  Which value was
    # stored first is inherently order-dependent: the design keeps a confirmed
    # value instead of re-electing it, so only the conflict is order-invariant.
    assert records[0]["conflict_hashes"] == records[1]["conflict_hashes"], records

    # an agreeing capture must not erase the recorded conflict
    first = records[0]
    _write_copy(first["third"], _sidecar(), f"{first['stored_title']}.pdf")
    first["catalog"].scan()
    record = _metadata(first["catalog"], first["document_id"])[
        "r4_provenance"
    ]["fields"]["title"]
    assert len(record["conflicts"]) >= 2, record


def test_r4b05_declaration_is_bound_to_the_value_it_labels(tmp_path):
    """B-VR05-02 (P1): a capture that replaces the metadata container without
    declaring a column must not turn the stored declared value into a "derived"
    one, which would let a later capture silently overwrite it."""
    companies = tmp_path / "companies"
    neutral = tmp_path / "neutral"
    quarterly = tmp_path / "quarterly"
    _write_copy(
        companies / "Acme" / "raw" / "financial_reports" / "annual",
        _sidecar(document_kind="annual_report"),
    )
    catalog = _catalog(
        tmp_path,
        _roots(
            ("company_raw", companies, 10),
            ("neutral", neutral, 10),
            ("quarterly", quarterly, 10),
        ),
    )
    catalog.scan()
    document_id = _sole_document_id(catalog)
    assert _fetchone(
        catalog, "SELECT document_kind FROM documents WHERE document_id=?", (document_id,)
    )["document_kind"] == "annual_report"

    # a capture that triggers prefer_new (richer identity) but declares NO kind
    _write_copy(neutral, _sidecar(document_kind=None, extra={"note": "no kind here"}))
    catalog.scan()
    assert _fetchone(
        catalog, "SELECT document_kind FROM documents WHERE document_id=?", (document_id,)
    )["document_kind"] == "annual_report"

    # now a genuinely declared, DIFFERENT kind: it must not win silently
    _write_copy(quarterly, _sidecar(document_kind="quarterly_report"))
    catalog.scan()
    row = _fetchone(
        catalog, "SELECT document_kind FROM documents WHERE document_id=?", (document_id,)
    )
    record = _metadata(catalog, document_id)["r4_provenance"]["fields"]["document_kind"]
    assert row["document_kind"] == "annual_report", record
    assert len(record["conflicts"]) == 2, record
    candidate = catalog.query_filing_candidates(
        document_kind="annual_report", source_statuses=("active",)
    )[0]
    assert candidate["metadata_status"] == "blocked", candidate["conflicts"]


def test_r4b05_unmapped_metadata_value_is_not_a_declaration(tmp_path):
    """B-VR05-04 (P2): a sidecar key the classifier IGNORES must not count as a
    declaration — otherwise it manufactures a false conflict and a false
    ``blocked``.  A key counts only when the value the scanner used is that
    value."""
    companies = tmp_path / "companies"
    dropbox = tmp_path / "Dropbox" / "Stock"
    _write_copy(
        companies / "Acme" / "raw" / "financial_reports" / "annual",
        _sidecar(document_kind="10-K"),  # not a known kind: the classifier ignores it
    )
    catalog = _catalog(
        tmp_path,
        _roots(("company_raw", companies, 10), ("dropbox_stock", dropbox, 10)),
    )
    catalog.scan()
    document_id = _sole_document_id(catalog)
    stored_kind = _fetchone(
        catalog, "SELECT document_kind FROM documents WHERE document_id=?", (document_id,)
    )["document_kind"]
    assert stored_kind != "10-K", stored_kind

    # the stored kind was path-derived, so a genuinely declared kind may correct it
    _write_copy(dropbox, _sidecar(document_kind="quarterly_report"))
    catalog.scan()

    record = _metadata(catalog, document_id)["r4_provenance"]["fields"]["document_kind"]
    assert record["conflicts"] == [], record
    row = _fetchone(
        catalog, "SELECT document_kind FROM documents WHERE document_id=?", (document_id,)
    )
    assert row["document_kind"] == "quarterly_report", record


def test_r4b05_case_variant_declared_kind_is_still_a_declaration(tmp_path):
    """B-VR01-03 (P2): the declaration test must normalise the way the
    CLASSIFIER normalises.  ``_classification`` lower-cases the sidecar's
    ``document_kind`` before mapping it, so ``"Annual_Report"`` really is that
    declaration; comparing raw strings downgraded it to "derived", which
    dropped "declared beats derived" and manufactured a conflict + ``blocked``."""
    companies = tmp_path / "companies"
    dropbox = tmp_path / "Dropbox" / "Stock"
    _write_copy(
        companies / "Acme" / "raw" / "financial_reports" / "annual",
        _sidecar(document_kind="10-K"),  # unmapped: the kind stays DERIVED
    )
    catalog = _catalog(
        tmp_path,
        _roots(("company_raw", companies, 10), ("dropbox_stock", dropbox, 10)),
    )
    catalog.scan()
    document_id = _sole_document_id(catalog)
    stored = _fetchone(
        catalog, "SELECT document_kind FROM documents WHERE document_id=?", (document_id,)
    )["document_kind"]
    assert stored == "annual_report", stored  # derived from form_type, not declared

    # a mapped kind in a different CASE is still that declaration
    _write_copy(dropbox, _sidecar(document_kind="Semi_Annual_Report"))
    catalog.scan()

    record = _metadata(catalog, document_id)["r4_provenance"]["fields"]["document_kind"]
    assert record["conflicts"] == [], record
    assert any(source.get("declared") for source in record["sources"]), record
    row = _fetchone(
        catalog, "SELECT document_kind FROM documents WHERE document_id=?", (document_id,)
    )
    assert row["document_kind"] == "semi_annual_report", record


def test_r4b05_agreeing_captures_accumulate_and_keep_their_attribution(tmp_path):
    """B-VR05-05 (P2): an agreeing capture is recorded as additional evidence,
    and the source that wrote a kept value is never replaced by "unknown".

    Note what "another source" can mean here: the catalog is content-addressed,
    so two copies of the SAME bytes are the same ``source_id`` — the second
    observation therefore accumulates as another entry (its own ``observed_at``)
    rather than as a second id."""
    companies = tmp_path / "companies"
    dropbox = tmp_path / "Dropbox" / "Stock"
    _write_copy(
        companies / "Acme" / "raw" / "financial_reports" / "annual",
        _sidecar(),
    )
    catalog = _catalog(
        tmp_path,
        _roots(("company_raw", companies, 10), ("dropbox_stock", dropbox, 10)),
    )
    catalog.scan()
    document_id = _sole_document_id(catalog)

    _write_copy(dropbox, _sidecar())  # identical metadata: full agreement
    catalog.scan()

    record = _metadata(catalog, document_id)["r4_provenance"]["fields"]["document_kind"]
    assert record["conflicts"] == [], record
    sources = record["sources"]
    # The stored value's source and the agreeing capture are both recorded (in
    # one scan run of one content-addressed document they share the source id
    # and timestamp and differ by role).  The invariants that matter: nothing is
    # attributed to "unknown", and agreement is visible.
    assert len(sources) >= 2, record
    assert all(item["source_id"] for item in sources), record  # never nulled out
    assert {item["role"] for item in sources} <= {"stored", "incoming"}, record
    assert any(item["role"] == "incoming" for item in sources), record
    assert any(item["role"] == "stored" for item in sources), record


# ---------------------------------------------------------------------------
# The container shape must survive: the SQL pushdown filters depend on it
# ---------------------------------------------------------------------------


def test_r4b05_container_shape_survives_so_json_extract_still_filters(tmp_path):
    """`query_filing_candidates` pushes `fiscal_year` down with
    `json_extract(metadata_json, '$.acquisition.fiscal_year')`; the merge must
    keep that path working (and the receipt key must not disturb it)."""
    companies = tmp_path / "companies"
    dropbox = tmp_path / "Dropbox" / "Stock"
    _write_copy(
        companies / "Acme" / "raw" / "financial_reports" / "annual",
        _sidecar(url=None, market=None, security_id=None, provider_document_id=None),
    )
    catalog = _catalog(
        tmp_path,
        _roots(("company_raw", companies, 10), ("dropbox_stock", dropbox, 10)),
    )
    catalog.scan()
    document_id = _sole_document_id(catalog)
    _receipt(catalog, document_id)

    _write_copy(dropbox, _sidecar())
    catalog.scan()

    value = _fetchone(
        catalog,
        "SELECT json_extract(metadata_json, '$.acquisition.fiscal_year') AS year "
        "FROM documents WHERE document_id=?",
        (document_id,),
    )
    assert value["year"] == 2025, value
    candidates = catalog.query_filing_candidates(
        document_kind="annual_report", source_statuses=("active",), fiscal_year=2025
    )
    assert [item["document_id"] for item in candidates] == [document_id]
    assert candidates[0]["metadata"]["acquisition"]["fiscal_year"] == 2025
