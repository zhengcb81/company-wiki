"""On-demand real-world acquisition & identity canary (NOT part of offline CI).

Verifies high-risk live boundaries that offline mocks cannot catch:
1. ``config/source_catalog.yaml`` production health via ``config_doctor``;
2. CNINFO fulltext-pollution fallback (``002322`` -> ``9900009448``) and BSE
   migration refusal (``872808`` -> ``920808``) + TTL directory cache seeding;
3. US dual-class SEC CIK issuer equivalence (``GOOGL`` <-> ``GOOG``).
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SID_SRC = PROJECT_ROOT.parent / "StockInfoDLSimple" / "v2-clean-rewrite" / "src"


def _check_config_doctor() -> dict[str, Any]:
    proc = subprocess.run(
        [sys.executable, str(PROJECT_ROOT / "scripts" / "config_doctor.py")],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    return {"ok": proc.returncode == 0, "returncode": proc.returncode}


def _check_us_dual_class_cik() -> dict[str, Any]:
    sys.path.insert(0, str(PROJECT_ROOT / "src"))
    from company_wiki.source_catalog.security_identity import SecurityMasterStore

    store = SecurityMasterStore(PROJECT_ROOT / ".source_catalog" / "security_master")
    eq = store.same_market_issuer_equivalent("US", "GOOGL", "GOOG")
    diff = store.same_market_issuer_equivalent("US", "GOOGL", "AAPL")
    return {"ok": bool(eq) and not bool(diff), "googl_eq_goog": eq, "googl_eq_aapl": diff}


def _check_cninfo_live_boundaries() -> dict[str, Any]:
    if not SID_SRC.is_dir():
        return {"ok": False, "error": f"StockInfoDLSimple src not found at {SID_SRC}"}
    sys.path.insert(0, str(SID_SRC))
    from stockinfo_dl.adapters.cninfo_api import CninfoAnnouncementClient, CninfoApiError
    from stockinfo_dl.adapters.cninfo_identity import (
        LocalOrgIdCache,
        OrgIdIdentityResolver,
        RuntimeOrgIdCache,
        RuntimeStockDirectoryCache,
    )

    with tempfile.TemporaryDirectory(prefix="cwp-canary-sid-") as tmp:
        tmp_path = Path(tmp)
        dir_cache = RuntimeStockDirectoryCache(cache_file=tmp_path / "dir.json")
        rt_cache = RuntimeOrgIdCache(cache_file=tmp_path / "rt.json")
        resolver = OrgIdIdentityResolver(
            client=CninfoAnnouncementClient(),
            cache=LocalOrgIdCache(mapping_file=tmp_path / "absent.json"),
            runtime_cache=rt_cache,
            directory_cache=dir_cache,
        )
        org_002322 = resolver.resolve_org_id("002322")
        dir_seeded = dir_cache.path.is_file()
        # Fresh resolver must resolve 600872 straight from the seeded TTL directory cache.
        fresh_dir = RuntimeStockDirectoryCache(cache_file=tmp_path / "dir.json")
        org_600872_cached = fresh_dir.lookup("600872")
        bse_migrated_refused = False
        try:
            fresh_dir.lookup("872808")
        except CninfoApiError as exc:
            bse_migrated_refused = exc.error_code == "stock_code_migrated" and "920808" in str(exc)
        return {
            "ok": (
                org_002322 == "9900009448"
                and dir_seeded
                and org_600872_cached == "gssh0600872"
                and bse_migrated_refused
            ),
            "002322_org_id": org_002322,
            "directory_cache_seeded": dir_seeded,
            "600872_from_ttl_cache": org_600872_cached,
            "872808_migration_refused": bse_migrated_refused,
        }


def main() -> int:
    report = {
        "config_doctor": _check_config_doctor(),
        "us_dual_class_cik": _check_us_dual_class_cik(),
        "cninfo_live_boundaries": _check_cninfo_live_boundaries(),
    }
    all_ok = all(bool(section.get("ok")) for section in report.values())
    print(json.dumps({"ok": all_ok, "checks": report}, ensure_ascii=False, indent=2))
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
