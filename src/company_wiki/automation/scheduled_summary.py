"""Configured summary execution and usage lookup for incremental reading."""

from __future__ import annotations

import argparse
from decimal import Decimal
import json
import logging
from pathlib import Path
from typing import Any

from company_wiki.runtime_config import Config, LLMConfig

from .models import canonical_json_hash
from .narrative_batch_request import NarrativeBatchRequest, _money
from .narrative_http_model import model_options_from_config
from .summary_pipeline import ModelTierSpec, run_summary_batch
from .summary_store import DAILY_HARD_CAP_MICRO_USD, SummaryLedger

__all__ = ["ConfiguredReadingSummaries", "resolve_model_tiers"]

_logger = logging.getLogger(__name__)


class _DailySummaryBudgetExceeded(ValueError):
    error_code = "daily_summary_budget_exceeded"
    defer_items = True


def _format_micro_usd(micro_usd: int) -> str:
    return format(Decimal(micro_usd) / 1_000_000, "f")


def _load_batch_config(summary_batch_config: Path) -> dict[str, Any]:
    raw = json.loads(summary_batch_config.resolve(strict=True).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("summary batch config must be a JSON object")
    return raw


def _pricing_for_provider(batch_config: dict[str, Any], provider: str) -> dict[str, Any] | None:
    by_provider = batch_config.get("pricing_by_provider")
    if isinstance(by_provider, dict) and isinstance(by_provider.get(provider), dict):
        return by_provider[provider]
    fallback = batch_config.get("pricing")
    return fallback if isinstance(fallback, dict) else None


def resolve_model_tiers(
    *,
    llm_config_path: Path,
    batch_config: dict[str, Any],
    llm_provider: str | None = None,
    allow_local_model_http: bool = False,
) -> list[ModelTierSpec]:
    """Build ordered inline fallback tiers (e.g. minimax -> glm -> mimo) from config."""
    chain: list[LLMConfig] = Config.load_llm_chain(llm_config_path, llm_provider=llm_provider)
    model_limits = {
        key: value
        for key, value in (batch_config.get("model") or {}).items()
        if key in {"timeout_seconds", "max_request_bytes", "max_response_bytes"}
    }
    tiers: list[ModelTierSpec] = []
    for idx, llm in enumerate(chain):
        pricing = _pricing_for_provider(batch_config, llm.provider)
        if pricing is None:
            continue
        try:
            options = model_options_from_config(llm)
        except ValueError as exc:
            if idx == 0:
                raise
            _logger.warning("skipping incompatible fallback provider=%s error=%s", llm.provider, exc)
            continue
        if allow_local_model_http:
            options["allow_local_http"] = True
        merged = {**model_limits, **options}
        tiers.append(
            ModelTierSpec(
                provider=llm.provider,
                model_options=merged,
                pricing_version=str(pricing["version"]),
                input_micro_usd_per_million_tokens=int(pricing["input_micro_usd_per_million_tokens"]),
                output_micro_usd_per_million_tokens=int(pricing["output_micro_usd_per_million_tokens"]),
            )
        )
    if not tiers:
        raise ValueError("explicit versioned pricing is required")
    # Prefer providers whose API key env is populated when multiple tiers exist.
    if len(tiers) > 1:
        with_key = [
            t for t, llm in zip(tiers, chain, strict=False)
            if isinstance(llm.api_key, str) and llm.api_key.strip()
        ]
        if with_key:
            return with_key
    return tiers


class ConfiguredReadingSummaries:
    """ReadingSummaryPort backed by the 2-table SummaryLedger and inline 3-tier pipeline."""

    def run(
        self,
        args: argparse.Namespace,
        config_path: Path,
        max_seconds: int | float,
        automation_db: Path,
        *,
        run_id: str,
        sources: list[dict[str, Any]],
        saved_execution: dict[str, Any] | None = None,
        on_admitted: Any = None,
        resume_existing: bool = False,
    ) -> dict[str, Any]:
        del resume_existing
        batch_config = _load_batch_config(args.summary_batch_config)
        daily_raw = batch_config.get("daily_max_cost_usd")
        daily_cap = min(_money(daily_raw), DAILY_HARD_CAP_MICRO_USD) if daily_raw is not None else DAILY_HARD_CAP_MICRO_USD
        spent_today = SummaryLedger.read_daily_charged_micro_usd(automation_db)
        remaining_daily = daily_cap - spent_today
        if remaining_daily <= 0:
            raise _DailySummaryBudgetExceeded("daily_summary_budget_exceeded")

        tiers = resolve_model_tiers(
            llm_config_path=args.llm_config,
            batch_config=batch_config,
            llm_provider=getattr(args, "llm_provider", None),
            allow_local_model_http=bool(getattr(args, "allow_local_model_http", False)),
        )
        primary = tiers[0]
        batch_max_micro = min(_money(batch_config.get("max_cost_usd", "2")), remaining_daily)
        raw_req: dict[str, Any] = {
            "schema_version": "narrative-batch-request/1",
            "run_id": run_id,
            "sources": sources,
            "profile": batch_config.get("profile", "P2"),
            "max_seconds": min(float(batch_config.get("max_seconds", 600)), float(max_seconds)),
            "max_tokens": int(batch_config.get("max_tokens", 200_000)),
            "max_cost_usd": _format_micro_usd(batch_max_micro),
            "model": primary.model_options,
            "pricing": {
                "version": primary.pricing_version,
                "input_micro_usd_per_million_tokens": primary.input_micro_usd_per_million_tokens,
                "output_micro_usd_per_million_tokens": primary.output_micro_usd_per_million_tokens,
            },
        }
        if batch_config.get("selector_version"):
            raw_req["selector_version"] = batch_config["selector_version"]
        if saved_execution and isinstance(saved_execution.get("request"), dict):
            batch = NarrativeBatchRequest.from_dict(saved_execution["request"])
        else:
            batch = NarrativeBatchRequest.from_dict(raw_req)

        if callable(on_admitted):
            execution = {"request": batch.to_dict(), "work_dir": str(automation_db.parent)}
            on_admitted({**execution, "execution_sha256": canonical_json_hash(execution)})

        return run_summary_batch(
            batch,
            project_root=config_path.parents[1],
            catalog_config_path=config_path,
            db_path=automation_db,
            tiers=tiers,
            daily_cap_micro_usd=daily_cap,
            wall_seconds=float(max_seconds),
        )

    def matches_existing(self, database: Path, run_id: str, execution: object) -> bool:
        if not isinstance(execution, dict):
            return False
        request = execution.get("request")
        if not isinstance(request, dict) or request.get("run_id") != run_id:
            return False
        return self.exists(database, run_id)

    def exists(self, database: Path, run_id: str) -> bool:
        return SummaryLedger.read_run_exists(database, run_id)

    def usage(self, automation_db: Path, run_id: str) -> dict[str, Any] | None:
        snap = SummaryLedger.read_run_snapshot(automation_db, run_id)
        return snap.to_usage_dict() if snap is not None else None
