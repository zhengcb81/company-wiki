"""Minimal synthetic StockWiki proof CLI for offline P5-02 E2E tests.

Speaks the frozen ``stockwiki.dashboard_issuer_proof/1`` wire contract
(``read --root <dir>`` with JSON request on stdin and canonical receipt-hashed
envelope on stdout) using synthetic entity data stored under ``<root>/entities.json``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any


def _receipt_sha256(envelope: dict[str, Any]) -> str:
    body = {k: v for k, v in envelope.items() if k != "receipt_sha256"}
    canonical = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    read_p = sub.add_parser("read")
    read_p.add_argument("--root", type=Path, required=True)
    args = parser.parse_args(argv)

    request = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    entity_id = request["entity_id"]
    listing_id = request.get("listing_id")
    as_of = request["as_of"]

    entities_path = args.root / "entities.json"
    entities: dict[str, Any] = (
        json.loads(entities_path.read_text(encoding="utf-8")) if entities_path.is_file() else {}
    )
    record = entities.get(entity_id)

    if record is None:
        envelope: dict[str, Any] = {
            "schema_version": "stockwiki.dashboard_issuer_proof/1",
            "authority": "stockwiki",
            "state": "not_found",
            "reason_codes": ["entity_not_found"],
            "query": {"entity_id": entity_id, "listing_id": listing_id, "as_of": as_of},
            "selected_listing_id": None,
            "identity_revision": None,
            "library_revision": "not_provided_no_global_revision",
            "owner_package": None,
        }
    else:
        envelope = {
            "schema_version": "stockwiki.dashboard_issuer_proof/1",
            "authority": "stockwiki",
            "state": "available",
            "reason_codes": [],
            "query": {"entity_id": entity_id, "listing_id": listing_id, "as_of": as_of},
            "selected_listing_id": record["selected_listing_id"],
            "identity_revision": record["identity_revision"],
            "library_revision": "not_provided_no_global_revision",
            "owner_package": record["owner_package"],
        }

    envelope["receipt_sha256"] = _receipt_sha256(envelope)
    sys.stdout.write(json.dumps(envelope, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
