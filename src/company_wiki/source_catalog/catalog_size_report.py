"""Read-only catalog size / health report (catalog-space-remediation Phase 4).

Measures DB file size, SQLite page/freelist counts, document and evidence-span
totals, and free disk on the DB's volume, with a warning threshold. Used for
weekly capacity monitoring (task_plan Phase 4/5.3).
"""
from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from company_wiki.catalog_storage import read_catalog_capacity

WARN_DISK_FREE_BYTES = 30 * 1_000_000_000  # 30 GB


@dataclass(frozen=True)
class SizeReport:
    database_bytes: int
    page_count: int
    freelist_count: int
    documents_total: int
    documents_retired: int
    evidence_spans_total: int
    disk_free_bytes: int
    warnings: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


def catalog_size_report(
    database_path: Path | str,
    *,
    warn_disk_free_bytes: int = WARN_DISK_FREE_BYTES,
) -> SizeReport:
    database_path = Path(database_path)
    capacity = read_catalog_capacity(database_path)

    volume = database_path.drive or database_path.anchor or str(database_path.parent)
    disk_free_bytes = int(shutil.disk_usage(volume).free)

    warnings: list[str] = []
    if disk_free_bytes < warn_disk_free_bytes:
        warnings.append(
            f"disk free {disk_free_bytes / 1e9:.1f} GB < "
            f"{warn_disk_free_bytes / 1e9:.0f} GB warning threshold"
        )
    return SizeReport(
        database_bytes=capacity.database_bytes,
        page_count=capacity.page_count,
        freelist_count=capacity.freelist_count,
        documents_total=capacity.documents_total,
        documents_retired=capacity.documents_retired,
        evidence_spans_total=capacity.evidence_spans_total,
        disk_free_bytes=disk_free_bytes,
        warnings=tuple(warnings),
    )


__all__ = ["SizeReport", "WARN_DISK_FREE_BYTES", "catalog_size_report"]
