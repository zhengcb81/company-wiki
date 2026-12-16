"""Read-only access to frozen narrative ownership across supported AUTO layouts."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
import sqlite3
from typing import Any

from . import migrations
from .narrative_accounting_values import RunRecord, VerifiedModelPublication
from .narrative_run_binding import NarrativeRunError
from .narrative_run_transactions import (
    base_generation, generation_execution_finished, has_metered_request,
    read_daily_charged_micro_usd, read_failed_narrative_jobs, read_run,
    read_unfinished_runs, verified_model_publications,
)


class NarrativeRunReader:
    """Observe only the original run, wire reservations and publication evidence."""

    def __init__(self, connection: sqlite3.Connection, schema_version: int) -> None:
        self._connection = connection
        self._has_paid_response = schema_version >= 7

    @classmethod
    @contextmanager
    def open(cls, database: Path) -> Iterator[NarrativeRunReader]:
        with migrations.read_schema_snapshot(database) as (connection, schema):
            if not 5 <= schema.user_version <= migrations.SCHEMA_VERSION:
                raise NarrativeRunError("run history requires an explicitly migrated AUTO database")
            yield cls(connection, schema.user_version)

    def get_run(self, run_id: str) -> RunRecord | None:
        return read_run(self._connection, run_id)

    @staticmethod
    def bound_item_generation(run: RunRecord, item_key: str) -> dict | None:
        """Read causal source identity from an immutable run."""
        return base_generation(run, item_key, absent_item_ok=True)

    def has_metered_request(self, *, run_id: str, item_key: str, request_sha256: str) -> bool:
        """Match a request only to the frozen source item's unique summarize job."""
        return has_metered_request(
            self._connection, run_id=run_id, item_key=item_key, request_sha256=request_sha256,
        )

    def model_publications(
        self, *, run_id: str, item_key: str, request_sha256: str,
    ) -> tuple[VerifiedModelPublication, ...]:
        """Find verified effects bound to actual responses for this run and wire."""
        return verified_model_publications(
            self._connection, item_key, run_id=run_id, request_sha256=request_sha256,
        )

    def generation_execution_finished(
        self, run_id: str, *, unconfirmed_item_key: str | None = None,
    ) -> bool:
        """Inspect the whole execution in one read snapshot before releasing it."""
        return generation_execution_finished(
            self._connection, run_id, has_paid_response=self._has_paid_response,
            unconfirmed_item_key=unconfirmed_item_key,
        )

    def daily_charged_micro_usd(
        self, *, utc_day_start: str, utc_day_end: str,
    ) -> int:
        """Read conservative charged micro-USD for a UTC day window."""
        return read_daily_charged_micro_usd(
            self._connection,
            utc_day_start=utc_day_start,
            utc_day_end=utc_day_end,
        )

    def failed_narrative_jobs(self) -> list[dict[str, Any]]:
        """Read terminal failed narrative jobs with their owning run id."""
        return read_failed_narrative_jobs(self._connection)

    def unfinished_runs(
        self, *, run_id_prefix: str = "bg-sum-",
    ) -> list[dict[str, Any]]:
        """Read unfinished narrative runs matching ``run_id_prefix`` with their subjects."""
        return read_unfinished_runs(self._connection, run_id_prefix=run_id_prefix)
