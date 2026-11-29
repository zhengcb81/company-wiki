# Evidence Query v1

> Historical fixture contract (2026-10-05). The public export and CLI described
> below are retired. Explicit `company_wiki.source_catalog.evidence_query` remains
> read-compatible for historical fixtures. Canonical runtime retrieval uses
> [pinned selected narrative views](narrative-evidence-view-v1.md).

## Scope

`company_wiki.source_catalog.EvidenceQueryService` is an exact, read-only access
boundary over an existing source-catalog database. It returns source material and
provenance only. It does not normalize, download, summarize, call an LLM, read a
whole raw binary, write StockWiki, or create research conclusions.

## Exact lookup

`lookup(source_id=..., locator=...)` requires:

- a canonical source URN (`urn:company-wiki:source:sha256:` plus 64 lowercase hex);
- a canonical `loc:v1` locator whose ordered segments round-trip through
  `EvidenceCoordinates` byte-for-byte.

The database key is the exact `(source_id, locator)` pair. Unknown sources,
unknown locators, source/locator mismatch, reordered or duplicate segments,
invalid coordinates, and noncanonical integers fail explicitly. The service never
falls back to a nearby paragraph or fuzzy path match.

## Result and integrity

Every result contains schema version `1.0.0`, the complete validated EvidenceSpan,
document identity/type/date/status, source hash/size/MIME, and deterministically
ordered location references for that same source and document. It does not return
summary or artifact bodies.

The persisted `span_json` is reconstructed with `EvidenceSpan.from_dict()`. Its
source ID, locator, span ID, raw text, parser/version/status, output hash, and source
content hash must agree with the denormalized catalog columns. Any conflict is an
integrity error rather than a partial answer.

## Bounded listing

`list_spans()` accepts exactly one canonical `source_id` or `document_id`, plus a
positive `limit` no greater than 500 and a nonnegative `offset`. Ordering is stable
by source, locator, and span ID. Empty exact identities return not-found rather than
silently changing the filter.

## Physical read-only behavior

The service does not instantiate writable `CatalogStore`. It opens the existing
SQLite database with URI `mode=ro`, `PRAGMA query_only=ON`, and a bounded busy
timeout. SQLite owns the read snapshot and WAL coordination. It can establish
shared read state when a valid WAL has no SHM and its directory supports that
operation. The service fails unavailable if the native read fails. The
`immutable=1` option requires a separately verified immutable snapshot.

A missing database leaves its parent unchanged. Runtime contracts compare the
original database, any existing WAL, source and evidence files by size, mtime
and hash, and reject DML/DDL. SQLite may maintain SHM read marks or leave an
empty WAL for coordination. Tests reject every other new catalog file and
verify machine-readable CLI success and failure.

## CLI

- `evidence --source-id ... --locator ...` performs one exact lookup.
- `evidence-list (--source-id ... | --document-id ...) [--limit N] [--offset N]`
  enumerates a bounded page.

Both commands emit JSON. They use the same strict errors as the Python API and do
not call the fuzzy metadata `query` command.
