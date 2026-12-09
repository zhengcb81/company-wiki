"""Real-process probe: attempt to finish a stale/fenced automation attempt.

Used by D3 kill-recovery tests to verify that after a worker is killed mid-flight
and cold recovery settles the attempt, a late/stale worker carrying the old
``(attempt_id, lease_token, runtime_generation)`` is fenced off by SQLite and
cannot mutate the recovered state.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from company_wiki.automation.models import HandlerMetrics, HandlerOutcome, HandlerResult
from company_wiki.automation.store import (
    AutomationStore,
    LeaseLostError,
    RuntimeGateClosedError,
    RuntimeGenerationError,
)


def main(argv: list[str]) -> int:
    db_path, attempt_id, lease_token, generation_text, finished_at = argv
    store = AutomationStore(Path(db_path))
    result = HandlerResult(
        outcome=HandlerOutcome.SUCCEEDED,
        result={"stale": True},
        artifacts=(),
        effects=(),
        metrics=HandlerMetrics(tokens=1, cost_usd=0.0, duration_ms=1),
        error=None,
    )
    payload: dict[str, object] = {"fenced": False, "error_type": None}
    try:
        store.finish_attempt(
            attempt_id=attempt_id,
            lease_token=lease_token,
            runtime_generation=int(generation_text),
            finished_at=finished_at,
            result=result,
        )
    except (LeaseLostError, RuntimeGenerationError, RuntimeGateClosedError) as exc:
        payload["fenced"] = True
        payload["error_type"] = type(exc).__name__
    sys.stdout.write(json.dumps(payload, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
