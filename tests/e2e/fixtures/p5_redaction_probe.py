"""Real-process probe: the product redactor against the frozen credential corpus.

Prints one JSON line describing whether all 32 credential vectors and all 4
benign controls behave.  Running it as a child process proves the redaction
contract holds for the packaging that ships, not only for the test interpreter.
"""

from __future__ import annotations

from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, ".")

from company_wiki.diagnostic_redaction import redact_text

from support.redaction_compliance import evaluate_redaction_compliance


def main() -> int:
    report = evaluate_redaction_compliance(redact_text)
    sys.stdout.write(
        json.dumps(
            {
                "passed": bool(report.passed),
                "total_vectors": int(report.total_vectors),
                "passed_vectors": int(report.passed_vectors),
                "total_benign": int(report.total_benign),
                "passed_benign": int(report.passed_benign),
                "leaked_vectors": list(report.leaked_vectors),
                "corrupted_benign": list(report.corrupted_benign),
            },
            ensure_ascii=True,
            sort_keys=True,
        )
        + "\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
