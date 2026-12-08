"""Versioned external adapter command configuration."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import math
import tempfile
from typing import Any

import yaml

from .acquisition import AdapterRegistry
from .adapter_process import JsonCommandAdapter
from .config_paths import ConfigPathTokenError, expand_tokens, project_path
from .dayu_cli_adapter import DayuCliDownloadAdapter
from .download_budget import AcquisitionLimits




class AcquisitionConfigError(ValueError):
    """Raised when the acquisition command configuration is invalid."""


@dataclass(frozen=True)
class AdapterCommandSpec:
    name: str
    version: str
    interface: str
    project_root: Path
    config_root: Path | None
    command: tuple[str, ...]
    supports_acquisition_budget: bool = False


@dataclass(frozen=True)
class AcquisitionConfig:
    schema_version: str
    staging_root: Path
    timeout_seconds: float
    cn: AdapterCommandSpec
    hk: AdapterCommandSpec
    us: AdapterCommandSpec
    request_limits: AcquisitionLimits = AcquisitionLimits()

    def build_registry(self) -> AdapterRegistry:
        def build_json(spec: AdapterCommandSpec) -> JsonCommandAdapter:
            return JsonCommandAdapter(
                name=spec.name,
                version=spec.version,
                command=spec.command,
                project_root=spec.project_root,
                timeout_seconds=self.timeout_seconds,
                supports_acquisition_budget=spec.supports_acquisition_budget,
                # External SDKs may run with a lower-integrity token than the
                # parent and cannot create nested scratch under the host's
                # isolated %TEMP%. Reuse CWP's configured writable staging
                # root for short-lived adapter scratch; it is removed per call.
                scratch_parent=self.staging_root,
            )

        def build_dayu(spec: AdapterCommandSpec, market: str) -> DayuCliDownloadAdapter:
            if spec.config_root is None:
                raise AcquisitionConfigError("dayu_cli_v1 adapter requires config_root")
            return DayuCliDownloadAdapter(
                name=spec.name,
                version=spec.version,
                market=market,
                command=spec.command,
                project_root=spec.project_root,
                config_root=spec.config_root,
                # Use system temp dir to avoid exceeding Windows MAX_PATH (260 chars)
                # when dayu creates deep nested paths inside the workspace.
                workspace_parent=Path(tempfile.gettempdir()) / "company-wiki-dayu",
                timeout_seconds=self.timeout_seconds,
            )

        if self.cn.interface != "json_command_v1":
            raise AcquisitionConfigError("CN adapter must use json_command_v1")
        def build_market(spec: AdapterCommandSpec, market: str):
            if spec.interface == "dayu_sdk_bounded_v1":
                return build_json(spec)
            if spec.interface == "dayu_cli_v1":
                return build_dayu(spec, market)
            raise AcquisitionConfigError("HK/US adapters must use a supported Dayu interface")

        return AdapterRegistry(
            cn=build_json(self.cn),
            hk=build_market(self.hk, "HK"),
            us=build_market(self.us, "US"),
        )


def _mapping(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise AcquisitionConfigError(f"{name} must be an object")
    return value


def _expand(value: Any, *, project_root: Path) -> str:
    if not isinstance(value, str) or not value.strip():
        raise AcquisitionConfigError("configured text must be non-empty")
    try:
        return expand_tokens(value, project_root=project_root, allow_python_executable=True)
    except ConfigPathTokenError as error:
        raise AcquisitionConfigError(str(error)) from error


def _path(value: Any, *, project_root: Path) -> Path:
    expanded = _expand(value, project_root=project_root)
    try:
        return project_path(expanded, project_root=project_root)
    except ConfigPathTokenError as error:
        raise AcquisitionConfigError(str(error)) from error


def _adapter(value: Any, *, project_root: Path, name: str) -> AdapterCommandSpec:
    data = _mapping(value, name)
    required_fields = {
        "name",
        "version",
        "interface",
        "project_root",
        "config_root",
        "command",
    }
    optional_fields = {"supports_acquisition_budget"}
    if not required_fields.issubset(data) or set(data) - required_fields - optional_fields:
        raise AcquisitionConfigError(
            f"{name} must contain name/version/interface/project_root/config_root/command and only known optional fields"
        )
    raw_command = data["command"]
    if not isinstance(raw_command, list) or not raw_command:
        raise AcquisitionConfigError(f"{name}.command must be a non-empty array")
    command = tuple(_expand(item, project_root=project_root) for item in raw_command)
    interface = _expand(data["interface"], project_root=project_root)
    if interface not in {"json_command_v1", "dayu_cli_v1", "dayu_sdk_bounded_v1"}:
        raise AcquisitionConfigError(f"{name}.interface is unsupported")
    raw_config_root = data["config_root"]
    if interface in {"json_command_v1", "dayu_sdk_bounded_v1"} and raw_config_root is not None:
        raise AcquisitionConfigError(f"{name}.config_root must be null for {interface}")
    if interface == "dayu_cli_v1" and raw_config_root is None:
        raise AcquisitionConfigError(f"{name}.config_root is required for dayu_cli_v1")
    supports_budget = data.get("supports_acquisition_budget", False)
    if not isinstance(supports_budget, bool):
        raise AcquisitionConfigError(f"{name}.supports_acquisition_budget must be boolean")
    if interface == "dayu_cli_v1" and supports_budget:
        raise AcquisitionConfigError(
            f"{name}.supports_acquisition_budget is only available for json_command_v1"
        )
    if interface == "dayu_sdk_bounded_v1" and not supports_budget:
        raise AcquisitionConfigError(f"{name}.dayu_sdk_bounded_v1 requires bounded acquisition")
    return AdapterCommandSpec(
        name=_expand(data["name"], project_root=project_root),
        version=_expand(data["version"], project_root=project_root),
        interface=interface,
        project_root=_path(data["project_root"], project_root=project_root),
        config_root=(
            _path(raw_config_root, project_root=project_root)
            if raw_config_root is not None
            else None
        ),
        command=command,
        supports_acquisition_budget=supports_budget,
    )


def load_acquisition_config(
    path: Path,
    *,
    project_root: Path,
) -> AcquisitionConfig:
    if not isinstance(path, Path) or not isinstance(project_root, Path):
        raise TypeError("path and project_root must be pathlib.Path")
    data = _mapping(yaml.safe_load(path.read_text(encoding="utf-8")), "config")
    required = {"schema_version", "staging_root", "timeout_seconds", "adapters"}
    if not required.issubset(data) or set(data) - required - {"request_limits"}:
        raise AcquisitionConfigError(
            "config requires schema_version/staging_root/timeout_seconds/adapters; "
            "request_limits is optional"
        )
    if str(data["schema_version"]) != "1.1":
        raise AcquisitionConfigError("schema_version must be 1.1")
    timeout = data["timeout_seconds"]
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
        raise AcquisitionConfigError("timeout_seconds must be positive")
    settings = dict(_mapping(data.get("request_limits", {}), "request_limits"))
    if type(settings.get("max_cost_usd")) in (int, float):
        settings["max_cost_usd"] = str(settings["max_cost_usd"])
    try:
        request_limits = AcquisitionLimits(**settings)
    except (TypeError, ValueError) as exc:
        raise AcquisitionConfigError(f"invalid request_limits: {exc}") from exc
    adapters = _mapping(data["adapters"], "adapters")
    if set(adapters) != {"cn", "hk", "us"}:
        raise AcquisitionConfigError("adapters must contain exact cn/hk/us fields")
    resolved_project = project_root.resolve(strict=True)
    return AcquisitionConfig(
        schema_version="1.1",
        staging_root=_path(data["staging_root"], project_root=resolved_project),
        timeout_seconds=float(timeout),
        request_limits=request_limits,
        cn=_adapter(adapters["cn"], project_root=resolved_project, name="adapters.cn"),
        hk=_adapter(adapters["hk"], project_root=resolved_project, name="adapters.hk"),
        us=_adapter(adapters["us"], project_root=resolved_project, name="adapters.us"),
    )


__all__ = [
    "AcquisitionConfig",
    "AcquisitionConfigError",
    "AdapterCommandSpec",
    "load_acquisition_config",
]
