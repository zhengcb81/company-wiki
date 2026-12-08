"""Real-transport probe: the product's bounded HTTP client against one URL.

Run as a child process so a truncation, an oversize body or a broken content
coding is exercised across a real TCP connection inside the production
``BudgetedHTTPTransport`` rather than through an in-process double.
"""

from __future__ import annotations

import json
import sys

import httpx

from company_wiki.source_catalog.bounded_http import BudgetedHTTPTransport
from company_wiki.source_catalog.download_budget import AcquisitionBudget


def main(argv: list[str]) -> int:
    url, limit = argv[0], int(argv[1])
    budget = AcquisitionBudget.from_limits(
        max_response_bytes=limit, max_seconds=15, max_cost_usd="0"
    )
    result: dict[str, object] = {
        "ok": False,
        "bytes": 0,
        "status": None,
        "content_type": None,
        "error_type": None,
        "error": None,
    }
    try:
        transport = BudgetedHTTPTransport(httpx.HTTPTransport(), budget)
        with httpx.Client(transport=transport, timeout=15.0) as client:
            with client.stream("GET", url) as response:
                result["status"] = response.status_code
                result["content_type"] = response.headers.get("content-type")
                received = bytearray()
                for chunk in response.iter_bytes():
                    received.extend(chunk)
                result["bytes"] = len(received)
                result["ok"] = True
    except Exception as exc:  # noqa: BLE001 - the probe reports the failure type
        result["error_type"] = type(exc).__name__
        result["error"] = str(exc)
    sys.stdout.write(json.dumps(result, ensure_ascii=True, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
