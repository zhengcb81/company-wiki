# Legacy Wiki archive (frozen)

This directory holds the frozen legacy Wiki / investment-research / valuation
assets that were retired from the active `company-wiki` tree by Card 3D.

**Frozen — do not add callers.** `company-wiki` is the source-material supply
layer (raw originals, immutable hashes, normalized documents, EvidenceSpan,
quality, read-only export). Investment research, ratings, valuation and formal
research conclusions belong to `StockWiki`; income-forecast state belongs to
`revenue-forecast`. The scripts and modules here are kept only for historical
reference and are not part of any current entry point, CLI, scheduler, test
suite or cross-repo call path.

## What was archived

- `scripts/` — the legacy Wiki / research / valuation writers and one-off
  probes (94 files), plus the deprecated `scripts/models/` package.
- `src/company_wiki/` — `graph_adapter.py`, `legacy_research_ingest.py`,
  `wiki_repository.py`, `routing.py`.
- `src/company_wiki/app/` — `legacy_deployment.py`, `legacy_scheduler.py`.
- `src/company_wiki/source_catalog/` — dead governance gates
  (`canary_registry.py`, `dropbox_governance.py`, `authorization.py`,
  `archive_retired_evidence.py`, `prune_retired_evidence.py`).
- `tests/` — the tests that exclusively pinned the archived scripts/modules.
- `tools/` — `dropbox_governance_replay.py` (depends on the archived governance
  module).
- `config/` — `metrics.yaml` (legacy pipeline metrics; no active reader).

## What remains active in `scripts/`

`config_doctor.py`, `background_summary_worker.py`,
`narrative_batch_configured.py`, `narrative_evidence_pilot.py`,
`narrative_summary_review_pilot.py`, `secret_audit.py`, `legacy_observer.py`,
`recovery_baseline.py`, `host_assumption_guard.py`, `config.py`,
`llm_client.py`, `prompts.py`, `writer_policy.py`, `common.py`,
`source_policy.py`.

The archived legacy control tools `snapshot_manifest.py` and
`wr109_step6_capture.py` are permanently retired in
`scripts/writer_policy.py` and are not active control tools.

The single RootPolicy serializer now lives in
`src/company_wiki/source_catalog/policy.py`; `policy_2x.py` and `policy_3x.py`
are compatibility shims. The legacy `privacy_class` label is accepted for
config compatibility but is not part of any hashed snapshot.

## Reference verification

Before moving, every archived stem/module was searched across the six active
repositories (`company-wiki`, `filing-fetch`, `StockWiki`,
`revenue-forecast`, `invest-quick-scan`, `investment-dashboard`).  The only
remaining matches are historical review/audit snapshots, test-only
`sitecustomize.py` guards, comments, and the active writer-policy blocklist;
no active production import or external CLI call path was found.  The archived
legacy control tools `snapshot_manifest.py` and `wr109_step6_capture.py` were
removed from `scripts/writer_policy.py`'s control allowlist and are now
permanently retired.
