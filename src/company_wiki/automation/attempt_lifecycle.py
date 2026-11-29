"""Domain listeners for a lease-fenced attempt completion."""

from __future__ import annotations

import sqlite3

from .models import Attempt, HandlerResult, Job
from .narrative_run_transactions import (
    freeze_select_generation_in_transaction,
    settle_failed_summary_output_in_transaction,
)


class NarrativeAttemptLifecycle:
    def before_finish(
        self, connection: sqlite3.Connection, *, attempt: Attempt, job: Job,
        result: HandlerResult, finished_at: str,
    ) -> None:
        freeze_select_generation_in_transaction(connection, job, result)

    def after_finish(
        self, connection: sqlite3.Connection, *, attempt: Attempt, job: Job,
        result: HandlerResult, finished_at: str,
    ) -> None:
        settle_failed_summary_output_in_transaction(
            connection, attempt, job, result, finished_at=finished_at,
        )
