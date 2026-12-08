"""Connection-local persistence for one deterministic automation DAG.

The caller owns the SQLite transaction. This module owns only the DAG schema
rules, so ``AutomationStore`` remains the transaction boundary without growing
another unrelated set of row helpers.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from company_wiki.catalog_storage import (
    insert_job_dependency,
    insert_materialized_job,
    is_storage_integrity_error,
    select_dependency_required_status,
    select_job_by_id_or_key,
    select_materialized_dependencies,
    select_materialized_event,
)

from .models import Event, Job, JobStatus, MaterializedDAG

if TYPE_CHECKING:
    import sqlite3


class DAGPersistenceError(RuntimeError):
    """Base error translated to the stable AutomationStore error taxonomy."""


class DAGConflictError(DAGPersistenceError):
    pass


class DAGIntegrityError(DAGPersistenceError):
    pass


class DAGEventNotFoundError(DAGPersistenceError):
    pass


@dataclass(frozen=True)
class DAGPutResult:
    jobs_created: int
    jobs_existing: int
    dependencies_created: int
    dependencies_existing: int


_IMMUTABLE_JOB_FIELDS = (
    "job_id",
    "job_key",
    "job_type",
    "subject_type",
    "subject_id",
    "input_hash",
    "policy_version",
    "handler_version",
    "priority",
    "max_attempts",
    "created_from_event_id",
    "created_at",
)


def _validate(event: Event, dag: MaterializedDAG) -> None:
    dependent_ids = {child for child, _parent in dag.dependencies}
    for job in dag.jobs:
        if job.created_from_event_id != event.event_id:
            raise DAGIntegrityError("DAG job does not belong to the materialized event")
        expected_status = (
            JobStatus.PLANNED if job.job_id in dependent_ids else JobStatus.READY
        )
        if job.status is not expected_status:
            raise DAGIntegrityError(
                f"job {job.job_id} must start as {expected_status.value}"
            )


def _require_exact_event(connection: sqlite3.Connection, event: Event) -> None:
    row = select_materialized_event(connection, event.event_id)
    if row is None:
        raise DAGEventNotFoundError(f"event {event.event_id} not found")
    expected = event.to_dict()
    if any(row[name] != value for name, value in expected.items()):
        raise DAGConflictError(
            f"event {event.event_id} payload or metadata changed before materialization"
        )


def _same_job(row: sqlite3.Row, planned: Job) -> bool:
    if any(row[name] != getattr(planned, name) for name in _IMMUTABLE_JOB_FIELDS):
        return False
    if row["risk_class"] != planned.risk_class.value:
        return False
    existing_status = JobStatus(row["status"])
    if existing_status is JobStatus.DETECTED:
        return False
    return not (
        planned.status is JobStatus.READY
        and existing_status is JobStatus.PLANNED
    )


def _insert_job(connection: sqlite3.Connection, job: Job) -> bool:
    try:
        insert_materialized_job(connection, job.to_dict())
        return True
    except Exception as exc:
        if not is_storage_integrity_error(exc):
            raise
        row = select_job_by_id_or_key(
            connection, job_id=job.job_id, job_key=job.job_key
        )
        if row is not None and _same_job(row, job):
            return False
        raise DAGConflictError(
            f"job {job.job_key} already exists with different materialized content"
        ) from exc


def _insert_dependency(
    connection: sqlite3.Connection,
    *,
    job_id: str,
    depends_on_job_id: str,
) -> bool:
    try:
        insert_job_dependency(
            connection,
            job_id=job_id,
            depends_on_job_id=depends_on_job_id,
            required_status=JobStatus.SUCCEEDED.value,
        )
        return True
    except Exception as exc:
        if not is_storage_integrity_error(exc):
            raise
        row = select_dependency_required_status(
            connection, job_id=job_id, depends_on_job_id=depends_on_job_id
        )
        if row is not None and row["required_status"] == JobStatus.SUCCEEDED.value:
            return False
        raise DAGConflictError(
            f"dependency ({job_id}, {depends_on_job_id}) conflicts"
        ) from exc


def _require_exact_dependencies(
    connection: sqlite3.Connection,
    dag: MaterializedDAG,
) -> None:
    expected = set(dag.dependencies)
    rows = select_materialized_dependencies(
        connection, tuple(job.job_id for job in dag.jobs)
    )
    actual = {(row["job_id"], row["depends_on_job_id"]) for row in rows}
    if actual != expected:
        raise DAGConflictError("materialized dependency set differs from stored DAG")


def write_materialized_dag(
    connection: sqlite3.Connection,
    event: Event,
    dag: MaterializedDAG,
) -> DAGPutResult:
    """Write all jobs and edges using the transaction owned by the caller."""

    _validate(event, dag)
    _require_exact_event(connection, event)
    job_results = tuple(_insert_job(connection, job) for job in dag.jobs)
    dependency_results = tuple(
        _insert_dependency(
            connection,
            job_id=job_id,
            depends_on_job_id=depends_on_job_id,
        )
        for job_id, depends_on_job_id in dag.dependencies
    )
    _require_exact_dependencies(connection, dag)
    return DAGPutResult(
        jobs_created=sum(job_results),
        jobs_existing=len(job_results) - sum(job_results),
        dependencies_created=sum(dependency_results),
        dependencies_existing=len(dependency_results) - sum(dependency_results),
    )


__all__ = [
    "DAGConflictError",
    "DAGEventNotFoundError",
    "DAGIntegrityError",
    "DAGPutResult",
    "write_materialized_dag",
]
