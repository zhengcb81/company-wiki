"""
统一配置管理模块
所有配置从这里加载，支持环境变量覆盖和验证

用法：
    from company_wiki.runtime_config import Config
    config = Config.load()
    print(config.llm.api_key)
"""

import os
import copy
import math
import re
import yaml
from dotenv import dotenv_values
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Optional, Dict, Any, List
import logging

from .model_config import MODEL_CONFIG_SCHEMA, repository_models_path

__all__ = [
    "Config",
    "DownloaderConfig",
    "LLMConfig",
    "LLMFallbackConfig",
    "PathsConfig",
    "ScheduleConfig",
    "SearchConfig",
    "get_config",
    "load_config",
]

WIKI_ROOT = repository_models_path().parents[1]

logger = logging.getLogger(__name__)


def _expand_user_path(value: str | Path) -> Path:
    text = os.fspath(value)
    if not text.startswith("~"):
        return Path(text)
    if os.name == "nt":
        for key in ("USERPROFILE", "HOME"):
            val = os.environ.get(key)
            if val is not None and val.strip():
                if text == "~":
                    return Path(val)
                if text.startswith(("~/", "~\\")):
                    return Path(val) / text[2:]
                break
        else:
            drive = os.environ.get("HOMEDRIVE", "").strip()
            homepath = os.environ.get("HOMEPATH", "").strip()
            if not (drive and homepath) and any(
                key in os.environ and not os.environ[key].strip()
                for key in ("USERPROFILE", "HOME", "HOMEDRIVE", "HOMEPATH")
            ):
                raise ValueError("user profile directory is unavailable")
    elif "HOME" in os.environ and not os.environ["HOME"].strip():
        raise ValueError("user profile directory is unavailable")
    try:
        expanded = Path(text).expanduser()
    except RuntimeError as exc:
        raise ValueError("user profile directory is unavailable") from exc
    if not expanded.is_absolute():
        raise ValueError("user profile directory is unavailable")
    return expanded


def project_config_path() -> Path:
    """The project configuration file that belongs to this installation.

    A checkout carries ``config.yaml`` beside the package, so that copy is
    used exactly as it is.  An installed package has no checkout beside it:
    the published ``WIKI_ROOT`` environment variable then selects the
    deployment's project root, and the missing configuration is reported
    with that variable named instead of a bare path.
    """
    default = WIKI_ROOT / "config.yaml"
    if default.is_file():
        return default
    selected = os.environ.get("WIKI_ROOT")
    if selected:
        return _expand_user_path(selected) / "config.yaml"
    return default


def _configured_downloader_directory() -> Path | None:
    configured = os.environ.get("CWP_SID_ROOT")
    if not configured or not configured.strip():
        return None
    return _expand_user_path(configured.strip())


def _configured_download_directory() -> Path | None:
    root = _configured_downloader_directory()
    return root / "downloads" if root is not None else None

_PROJECT_DOTENV_AUTHORITATIVE_KEYS = frozenset(
    {"MINIMAX_API_KEY", "MIMO_API_KEY"}
)


def _load_dotenv():
    """Load managed keys; DeepSeek's environment key takes precedence.

    MiniMax/MiMo use this project's managed keys. DeepSeek is configured in the
    user's environment; .env supplies it only when that variable is absent.
    """
    if os.environ.get("PYTHON_DOTENV_DISABLED", "").casefold() in {"1", "true", "yes"}:
        return
    # 查找 .env: 先看项目根目录，再看当前工作目录
    candidates = [
        WIKI_ROOT / ".env",
        Path.cwd() / ".env",
    ]
    for env_path in candidates:
        if not env_path.is_file():
            continue
        for key, value in dotenv_values(env_path, encoding="utf-8").items():
            if value is not None and (
                key in _PROJECT_DOTENV_AUTHORITATIVE_KEYS or key not in os.environ
            ):
                os.environ[key] = value
        logger.debug("已加载 .env: %s", env_path)
        return


# 延迟加载标记
_dotenv_loaded = False


def _ensure_dotenv():
    """确保 .env 已加载（首次调用 Config.load 时执行）"""
    global _dotenv_loaded
    if not _dotenv_loaded and not os.getenv("PYTEST_CURRENT_TEST"):
        _load_dotenv()
        _dotenv_loaded = True


def _load_model_profiles(base_dir: Optional[Path] = None) -> Dict[str, Dict[str, str]]:
    """Read the single provider table (``config/models.yaml``).

    Model ids, endpoints and credential variable names live only in that file;
    this loader never carries provider defaults of its own.
    """
    candidates = []
    if base_dir is not None:
        candidates.append(Path(base_dir) / "config" / "models.yaml")
    selected_root = os.environ.get("WIKI_ROOT")
    if selected_root:
        candidates.append(_expand_user_path(selected_root) / "config" / "models.yaml")
    candidates.append(repository_models_path())
    for path in candidates:
        if not path.is_file():
            continue
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(raw, dict) or raw.get("schema_version") != MODEL_CONFIG_SCHEMA:
            raise ValueError(
                f"model config must declare schema_version {MODEL_CONFIG_SCHEMA!r}: {path}"
            )
        providers = raw.get("providers")
        if not isinstance(providers, dict) or not providers:
            raise ValueError(f"model config defines no providers: {path}")
        profiles: Dict[str, Dict[str, str]] = {}
        for provider, row in providers.items():
            if not isinstance(row, dict):
                raise ValueError(f"provider {provider!r} must be a mapping: {path}")
            values = {}
            for name in ("api_key_env", "model", "base_url"):
                value = row.get(name)
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(f"provider {provider!r} is incomplete: {path}")
                values[name] = value.strip()
            values["base_url"] = values["base_url"].rstrip("/")
            profiles[str(provider)] = values
        return profiles
    raise ValueError(
        "config/models.yaml not found; model configuration is required. "
        "Searched: "
        + ", ".join(str(candidate) for candidate in candidates)
        + ". Set WIKI_ROOT to the project root that holds config/models.yaml, "
        "or place the model configuration next to the project configuration."
    )


@dataclass
class LLMFallbackConfig:
    """Secondary provider profile with an explicit workload policy."""

    provider: str = "glm"
    api_key: str = ""
    api_key_env: str = ""
    model: str = ""
    base_url: str = ""
    enabled: bool = True
    usage_scope: str = "general"

    def __post_init__(self) -> None:
        if not (self.model and self.base_url and self.api_key_env):
            profile = _load_model_profiles().get(self.provider)
            if profile is None:
                raise ValueError(
                    f"provider {self.provider!r} is not defined in config/models.yaml"
                )
            if not self.model:
                self.model = profile["model"]
            if not self.base_url:
                self.base_url = profile["base_url"]
            if not self.api_key_env:
                self.api_key_env = profile["api_key_env"]
        if not self.api_key:
            self.api_key = os.getenv(self.api_key_env, "")


@dataclass
class LLMConfig:
    """LLM 配置"""
    provider: str = "minimax"
    api_key: str = ""
    api_key_env: str = ""
    model: str = ""
    base_url: str = ""
    max_tokens: int = 8192
    max_document_chars: int = 800000  # ~1M tokens 的 80%，用于整篇文档分析
    temperature: float = 1.0
    reasoning_split: bool = True
    fallback: LLMFallbackConfig = field(default_factory=LLMFallbackConfig)
    fallbacks: Optional[List[LLMFallbackConfig]] = None
    generation_policy: Dict[str, Dict[str, Dict[str, str]]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        profiles: Optional[Dict[str, Dict[str, str]]] = None
        if not (self.model and self.base_url and self.api_key_env):
            profiles = _load_model_profiles()
            profile = profiles.get(self.provider)
            if profile is None:
                raise ValueError(
                    f"provider {self.provider!r} is not defined in config/models.yaml"
                )
            if not self.model:
                self.model = profile["model"]
            if not self.base_url:
                self.base_url = profile["base_url"]
            if not self.api_key_env:
                self.api_key_env = profile["api_key_env"]
        if not self.api_key:
            self.api_key = os.getenv(self.api_key_env, "")
        if self.fallbacks is None:
            chain = [self.fallback]
            if (
                self.fallback.provider == "glm"
                and self.fallback.enabled
                and self.fallback.usage_scope == "general"
            ):
                if profiles is None:
                    profiles = _load_model_profiles()
                if "mimo" in profiles:
                    chain.append(LLMFallbackConfig(provider="mimo"))
            self.fallbacks = chain
        else:
            self.fallbacks = list(self.fallbacks)

    def generation_options(self, purpose: str = "general") -> Dict[str, Any]:
        """Resolve explicit provider/purpose options without credentials or defaults."""
        policy = self.generation_policy
        if not isinstance(policy, dict):
            raise ValueError("generation_policy must be a provider mapping")
        if not isinstance(purpose, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", purpose):
            raise ValueError("generation_policy purpose must be a named workload")
        for provider, purposes in policy.items():
            if provider not in {"minimax", "glm", "mimo", "deepseek", "openai", "claude"}:
                raise ValueError("generation_policy contains an unknown provider")
            if not isinstance(purposes, dict):
                raise ValueError("generation_policy provider must contain purpose mappings")
            for name, options in purposes.items():
                if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", name):
                    raise ValueError("generation_policy purpose must be a named workload")
                if not isinstance(options, dict) or not options.keys() <= {"thinking", "reasoning_effort"}:
                    raise ValueError("generation_policy contains unsupported options")
                thinking_values = {"enabled", "disabled"}
                if provider != "deepseek":
                    thinking_values.add("adaptive")
                for key, values in (("thinking", thinking_values),
                                    ("reasoning_effort", {"low", "high", "max"})):
                    if key in options and (not isinstance(options[key], str) or options[key] not in values):
                        raise ValueError("generation_policy contains an invalid " + key)
        purposes = policy.get(self.provider, {})
        selected = {**purposes.get("general", {}), **purposes.get(purpose, {})}
        wire: Dict[str, Any] = {}
        if "thinking" in selected:
            wire["thinking"] = {"type": selected["thinking"]}
        if "reasoning_effort" in selected:
            wire["reasoning_effort"] = selected["reasoning_effort"]
        return wire


@dataclass
class SearchConfig:
    """搜索配置"""
    engine: str = "tavily"
    api_key: str = ""
    results_per_query: int = 8
    language: str = "zh"
    max_age_days: int = 7


@dataclass
class ScheduleConfig:
    """调度配置"""
    news_collection: str = "daily"
    report_check: str = "weekly"
    lint: str = "weekly"


@dataclass
class DownloaderConfig:
    """下载器配置"""
    tool_path: str = ""
    save_dir: str = ""
    browser_strategy: str = "playwright"
    pages: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class PathsConfig:
    """路径配置"""
    wiki_root: Path = WIKI_ROOT
    downloader_dir: Path | None = field(default_factory=_configured_downloader_directory)
    windows_downloads: Path | None = field(default_factory=_configured_download_directory)


@dataclass
class Config:
    """统一配置类"""
    llm: LLMConfig = field(default_factory=LLMConfig)
    search: SearchConfig = field(default_factory=SearchConfig)
    schedule: ScheduleConfig = field(default_factory=ScheduleConfig)
    downloader: DownloaderConfig = field(default_factory=DownloaderConfig)
    paths: PathsConfig = field(default_factory=PathsConfig)

    # 原始配置数据
    _raw: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def load(cls, config_path: Optional[Path] = None, *,
             llm_provider: Optional[str] = None,
             validation_scope: str = "all") -> 'Config':
        """
        加载配置

        优先级: MiniMax/MiMo 项目受管 Key；DeepSeek 环境变量优先、.env 补缺。
        模型参数来自 config/models.yaml（单一模型源），config.yaml 只选择 provider 并可逐项覆盖。

        Args:
            config_path: 配置文件路径。省略时使用本项目的 config.yaml。

        Returns:
            Config 对象

        Raises:
            FileNotFoundError: 配置文件不存在
            ValueError: 配置验证失败
        """
        if validation_scope not in ("all", "llm"):
            raise ValueError("unsupported configuration validation scope")
        llm_only = validation_scope == "llm"

        # 同一项目配置无论省略、绝对或相对路径，均使用同一凭证策略。
        # 真正的外部/自定义配置仍保持隔离，不自动加载项目 .env。
        explicit_config = config_path is not None
        project_config = project_config_path()
        config_path = Path(config_path) if config_path is not None else project_config
        if config_path.resolve() == project_config.resolve():
            _ensure_dotenv()

        # 加载 YAML 配置
        raw_config: Dict[str, Any] = {}
        if config_path.exists():
            with open(config_path, "r", encoding="utf-8") as f:
                raw_config = yaml.safe_load(f) or {}
        elif not explicit_config:
            # An installed package carries no deployment configuration; name
            # the published environment variable rather than a bare path.
            raise ValueError(
                "project configuration is missing: "
                f"{project_config}. The installed package does not carry "
                "deployment configuration: set WIKI_ROOT to the project root "
                "that holds config.yaml and config/models.yaml, or select the "
                "configuration file explicitly."
            )
        else:
            logger.warning(f"配置文件不存在: {config_path}，使用默认值")

        # 应用环境变量覆盖
        raw_config = cls._apply_env_overrides(raw_config, llm_only=llm_only)

        # 构建配置对象
        config = cls._build_config(raw_config, config_path.parent, llm_only=llm_only,
                                   llm_provider=llm_provider if llm_only else None)
        config.llm = config.llm_for_provider(llm_provider)

        # 验证配置（测试模式下使用宽松验证）
        is_test = os.getenv("PYTEST_CURRENT_TEST") is not None
        config.validate(strict=llm_only or not is_test, llm_only=llm_only)

        config._raw = raw_config
        return config

    @classmethod
    def load_llm_chain(
        cls,
        config_path: Optional[Path] = None,
        *,
        llm_provider: Optional[str] = None,
    ) -> List[LLMConfig]:
        """Load ordered LLM provider configs without validating search/paths/wiki_root."""
        if llm_provider is not None:
            return [
                cls.load(
                    config_path,
                    llm_provider=llm_provider,
                    validation_scope="llm",
                ).llm
            ]

        explicit_config = config_path is not None
        project_config = project_config_path()
        resolved_path = Path(config_path) if config_path is not None else project_config
        if resolved_path.resolve() == project_config.resolve():
            _ensure_dotenv()

        raw_config: Dict[str, Any] = {}
        if resolved_path.exists():
            with open(resolved_path, "r", encoding="utf-8") as f:
                raw_config = yaml.safe_load(f) or {}
        elif not explicit_config:
            raise ValueError(
                "project configuration is missing: "
                f"{project_config}. The installed package does not carry "
                "deployment configuration: set WIKI_ROOT to the project root "
                "that holds config.yaml and config/models.yaml, or select the "
                "configuration file explicitly."
            )
        else:
            logger.warning(f"配置文件不存在: {resolved_path}，使用默认值")

        raw_config = cls._apply_env_overrides(raw_config, llm_only=True)
        llm_raw = raw_config.get("llm")
        if llm_raw is None:
            llm_raw = {}
        if not isinstance(llm_raw, dict):
            raise ValueError("llm configuration must be a mapping")
        model_profiles = _load_model_profiles(resolved_path.parent)
        provider = llm_raw.get("provider", "minimax")
        selected_profile = model_profiles.get(provider) or model_profiles.get("minimax")
        if selected_profile is None:
            raise ValueError(
                "config/models.yaml defines neither the selected provider nor minimax"
            )
        api_key_env = selected_profile["api_key_env"]
        fallback, fallbacks = cls._build_llm_fallbacks(llm_raw, model_profiles)
        primary = LLMConfig(
            provider=provider,
            api_key=os.getenv(api_key_env, ""),
            api_key_env=api_key_env,
            model=llm_raw.get("model", selected_profile["model"]),
            base_url=llm_raw.get("base_url", selected_profile["base_url"]),
            max_tokens=llm_raw.get("max_tokens", 8192),
            max_document_chars=llm_raw.get("max_document_chars", 800000),
            temperature=llm_raw.get("temperature", 1.0),
            reasoning_split=llm_raw.get("reasoning_split", True),
            fallback=fallback,
            fallbacks=fallbacks,
            generation_policy=copy.deepcopy(llm_raw.get("generation_policy", {})),
        )
        config = Config(
            llm=primary,
            paths=PathsConfig(
                wiki_root=resolved_path.parent,
                downloader_dir=None,
                windows_downloads=None,
            ),
            _raw=raw_config,
        )
        config.validate(strict=False, llm_only=True, validate_fallbacks=True)

        chain: List[LLMConfig] = [primary]
        seen: set[str] = {primary.provider}
        fallback_entries: List[LLMFallbackConfig] = (
            list(primary.fallbacks) if primary.fallbacks is not None else [primary.fallback]
        )
        if (
            primary.fallback.enabled
            and all(entry.provider != primary.fallback.provider for entry in fallback_entries)
        ):
            fallback_entries.insert(0, primary.fallback)
        for entry in fallback_entries:
            if not entry.enabled or entry.provider in seen:
                continue
            seen.add(entry.provider)
            chain.append(
                replace(
                    primary,
                    provider=entry.provider,
                    api_key=entry.api_key,
                    api_key_env=entry.api_key_env,
                    model=entry.model,
                    base_url=entry.base_url,
                    generation_policy=copy.deepcopy(primary.generation_policy),
                )
            )
        return chain

    def llm_for_provider(self, provider: Optional[str] = None) -> LLMConfig:
        """Select an existing provider profile without changing persisted config.

        Primary and configured fallbacks retain their exact model/endpoint. Other
        providers use this loader's defaults with the shared generation settings.
        Credentials stay runtime-only. Selection is explicit; this does not retry.
        """
        if provider is None or provider == self.llm.provider:
            return self.llm
        fallback = self.llm.fallback
        fallbacks = list(self.llm.fallbacks or [fallback])
        configured_entries = list(fallbacks)
        if all(entry.provider != fallback.provider for entry in configured_entries):
            configured_entries.insert(0, fallback)
        for entry in configured_entries:
            if provider == entry.provider:
                if not entry.enabled:
                    raise ValueError("configured fallback is disabled")
                return replace(
                    self.llm,
                    provider=entry.provider,
                    api_key=entry.api_key,
                    api_key_env=entry.api_key_env,
                    model=entry.model,
                    base_url=entry.base_url,
                )
        generation = {name: getattr(self.llm, name) for name in (
            "max_tokens", "max_document_chars", "temperature", "reasoning_split", "generation_policy")}
        selected = self._build_config({"llm": {"provider": provider, **generation}},
                                      self.paths.wiki_root)
        selected.validate(strict=False)
        return replace(selected.llm, fallback=fallback, fallbacks=fallbacks)

    @staticmethod
    def _apply_env_overrides(raw: Dict[str, Any], *, llm_only: bool = False) -> Dict[str, Any]:
        """Apply non-secret overrides and remove repository-stored LLM keys."""
        raw = copy.deepcopy(raw)
        llm_raw = raw.get("llm")
        if isinstance(llm_raw, dict):
            # LLM secrets are runtime-only. Do not retain YAML values in _raw,
            # and never copy environment secrets into the serializable mapping.
            llm_raw.pop("api_key", None)
            fallback_raw = llm_raw.get("fallback")
            if isinstance(fallback_raw, dict):
                fallback_raw.pop("api_key", None)
            fallbacks_raw = llm_raw.get("fallbacks")
            if isinstance(fallbacks_raw, list):
                for entry in fallbacks_raw:
                    if isinstance(entry, dict):
                        entry.pop("api_key", None)

        # Search API Key
        if not llm_only and os.getenv("TAVILY_API_KEY"):
            raw.setdefault("search", {})["tavily_api_key"] = os.getenv("TAVILY_API_KEY")

        # Wiki Root
        if not llm_only and os.getenv("WIKI_ROOT"):
            raw.setdefault("paths", {})["wiki_root"] = os.getenv("WIKI_ROOT")

        return raw

    @staticmethod
    def _build_fallback_entry(
        entry_raw: Dict[str, Any],
        model_profiles: Dict[str, Dict[str, str]],
        *,
        default_provider: str,
        explicit: bool,
    ) -> LLMFallbackConfig:
        if not isinstance(entry_raw, dict):
            raise ValueError("llm fallback entry must be a mapping")
        fallback_provider = entry_raw.get("provider", default_provider)
        fallback_profile = model_profiles.get(fallback_provider)
        if fallback_profile is None and not explicit:
            fallback_profile = model_profiles.get("glm") or model_profiles.get("mimo")
            if fallback_profile is not None:
                fallback_provider = "glm" if "glm" in model_profiles else "mimo"
        if fallback_profile is None:
            raise ValueError(
                f"fallback provider {fallback_provider!r} is not defined in config/models.yaml"
            )
        fallback_env = fallback_profile["api_key_env"]
        return LLMFallbackConfig(
            provider=fallback_provider,
            api_key=os.getenv(fallback_env, ""),
            api_key_env=fallback_env,
            model=entry_raw.get("model", fallback_profile["model"]),
            base_url=entry_raw.get("base_url", fallback_profile["base_url"]),
            enabled=bool(entry_raw.get("enabled", True)),
            usage_scope=entry_raw.get("usage_scope", "general"),
        )

    @staticmethod
    def _build_llm_fallbacks(
        llm_raw: Dict[str, Any],
        model_profiles: Dict[str, Dict[str, str]],
    ) -> tuple[LLMFallbackConfig, List[LLMFallbackConfig]]:
        has_fallbacks = "fallbacks" in llm_raw and llm_raw["fallbacks"] is not None
        has_fallback = "fallback" in llm_raw and llm_raw["fallback"] is not None
        if has_fallbacks:
            fallbacks_raw = llm_raw["fallbacks"]
            if not isinstance(fallbacks_raw, list):
                raise ValueError("llm.fallbacks must be a list")
            fallbacks = [
                Config._build_fallback_entry(
                    item, model_profiles, default_provider="glm", explicit=True,
                )
                for item in fallbacks_raw
            ]
            if has_fallback:
                fallback = Config._build_fallback_entry(
                    llm_raw["fallback"], model_profiles, default_provider="glm", explicit=True,
                )
                if fallbacks and fallbacks[0].provider != fallback.provider:
                    raise ValueError(
                        "llm.fallback.provider must match llm.fallbacks[0].provider"
                    )
            elif fallbacks:
                fallback = fallbacks[0]
            else:
                fallback = Config._build_fallback_entry(
                    {"enabled": False}, model_profiles, default_provider="glm", explicit=False,
                )
        elif has_fallback:
            fallback = Config._build_fallback_entry(
                llm_raw["fallback"], model_profiles, default_provider="glm", explicit=True,
            )
            fallbacks = [fallback]
        else:
            fallback = Config._build_fallback_entry(
                {}, model_profiles, default_provider="glm", explicit=False,
            )
            fallbacks = [fallback]
            if fallback.provider == "glm" and "mimo" in model_profiles:
                fallbacks.append(
                    Config._build_fallback_entry(
                        {"provider": "mimo"}, model_profiles, default_provider="mimo", explicit=False,
                    )
                )
        return fallback, fallbacks

    @staticmethod
    def _build_config(raw: Dict[str, Any], base_dir: Path, *, llm_only: bool = False,
                      llm_provider: Optional[str] = None) -> 'Config':
        """构建配置对象"""
        # LLM 配置（provider 选择 + config/models.yaml 单一模型源）
        llm_raw = raw.get("llm", {})
        model_profiles = _load_model_profiles(base_dir)
        provider = llm_raw.get("provider", "minimax")
        if llm_only:
            # Select the actual profile before constructing its credentials or
            # unrelated components. Defaults remain in this one provider table.
            selected_provider = llm_provider or provider
            if selected_provider != provider:
                selected = {
                    name: llm_raw[name] for name in (
                        "max_tokens", "max_document_chars", "temperature",
                        "reasoning_split", "generation_policy",
                    ) if name in llm_raw
                }
                fallback_candidates: List[Dict[str, Any]] = []
                if isinstance(llm_raw.get("fallbacks"), list):
                    fallback_candidates.extend(
                        item for item in llm_raw["fallbacks"] if isinstance(item, dict)
                    )
                if isinstance(llm_raw.get("fallback"), dict):
                    fallback_candidates.append(llm_raw["fallback"])
                for configured_fallback in fallback_candidates:
                    if configured_fallback.get("provider", "glm") == selected_provider:
                        if not configured_fallback.get("enabled", True):
                            raise ValueError("configured fallback is disabled")
                        for name in ("model", "base_url"):
                            if name in configured_fallback:
                                selected[name] = configured_fallback[name]
                        break
                llm_raw = {**selected, "provider": selected_provider}
                provider = selected_provider
        selected_profile = model_profiles.get(provider) or model_profiles.get("minimax")
        if selected_profile is None:
            raise ValueError("config/models.yaml defines neither the selected provider nor minimax")
        api_key_env = selected_profile["api_key_env"]
        default_model = selected_profile["model"]
        default_base_url = selected_profile["base_url"]
        if llm_only:
            fb_provider = (
                "glm" if "glm" in model_profiles
                else ("mimo" if "mimo" in model_profiles else provider)
            )
            fb_profile = model_profiles[fb_provider]
            fallback = LLMFallbackConfig(
                provider=fb_provider,
                api_key="",
                api_key_env=fb_profile["api_key_env"],
                model=fb_profile["model"],
                base_url=fb_profile["base_url"],
                enabled=True,
                usage_scope="general",
            )
            fallbacks: Optional[List[LLMFallbackConfig]] = [fallback]
        else:
            fallback, fallbacks = Config._build_llm_fallbacks(llm_raw, model_profiles)
        llm = LLMConfig(
            provider=provider,
            api_key=os.getenv(api_key_env, ""),
            api_key_env=api_key_env,
            model=llm_raw.get("model", default_model),
            base_url=llm_raw.get("base_url", default_base_url),
            max_tokens=llm_raw.get("max_tokens", 8192),
            max_document_chars=llm_raw.get("max_document_chars", 800000),
            temperature=llm_raw.get("temperature", 1.0),
            # Kept raw so validate() can refuse a string by name instead of
            # letting ``bool("false") is True`` coerce a misconfiguration.
            reasoning_split=llm_raw.get("reasoning_split", True),
            fallback=fallback,
            fallbacks=fallbacks,
            generation_policy=copy.deepcopy(llm_raw.get("generation_policy", {})),
        )

        if llm_only:
            return Config(llm=llm, paths=PathsConfig(
                wiki_root=base_dir, downloader_dir=None, windows_downloads=None,
            ))

        # 搜索配置
        search_raw = raw.get("search", {})
        search = SearchConfig(
            engine=search_raw.get("engine", "tavily"),
            api_key=search_raw.get("tavily_api_key", search_raw.get("api_key", "")),
            results_per_query=search_raw.get("results_per_query", 8),
            language=search_raw.get("language", "zh"),
            max_age_days=search_raw.get("max_age_days", 7),
        )

        # 调度配置
        schedule_raw = raw.get("schedule", {})
        schedule = ScheduleConfig(
            news_collection=schedule_raw.get("news_collection", "daily"),
            report_check=schedule_raw.get("report_check", "weekly"),
            lint=schedule_raw.get("lint", "weekly"),
        )

        # 下载器配置
        downloader_raw = raw.get("report_downloader", {})
        downloader = DownloaderConfig(
            tool_path=downloader_raw.get("tool_path", ""),
            save_dir=downloader_raw.get("save_dir", ""),
            browser_strategy=downloader_raw.get("browser_strategy", "playwright"),
            pages=downloader_raw.get("pages", []),
        )

        # 路径配置
        paths_raw = raw.get("paths", {})
        explicit_root = paths_raw.get("wiki_root")
        wiki_root = base_dir.resolve() if explicit_root is None else _expand_user_path(explicit_root)
        explicit_downloader = paths_raw.get("downloader_dir")
        downloader_dir = (
            _expand_user_path(explicit_downloader)
            if isinstance(explicit_downloader, str) and explicit_downloader.strip()
            else _configured_downloader_directory()
        )
        explicit_downloads = paths_raw.get("windows_downloads")
        windows_downloads = (
            _expand_user_path(explicit_downloads)
            if isinstance(explicit_downloads, str) and explicit_downloads.strip()
            else (downloader_dir / "downloads" if downloader_dir is not None else None)
        )

        paths = PathsConfig(
            wiki_root=wiki_root,
            downloader_dir=downloader_dir,
            windows_downloads=windows_downloads,
        )

        return Config(
            llm=llm,
            search=search,
            schedule=schedule,
            downloader=downloader,
            paths=paths,
        )

    def validate(
        self,
        strict: bool = True,
        *,
        llm_only: bool = False,
        validate_fallbacks: Optional[bool] = None,
    ) -> None:
        """
        验证配置

        Args:
            strict: 是否严格验证（检查路径是否存在）

        Raises:
            ValueError: 配置验证失败
        """
        errors = []
        check_fallbacks = (not llm_only) if validate_fallbacks is None else validate_fallbacks

        # 验证 LLM 配置
        if strict and not self.llm.api_key:
            errors.append(f"缺少 LLM API Key (设置 {self.llm.api_key_env} 环境变量)")

        # LLM provider 白名单
        valid_providers = {"minimax", "glm", "mimo", "deepseek", "openai", "claude"}
        if self.llm.provider and self.llm.provider not in valid_providers:
            errors.append(f"不支持的 LLM provider: {self.llm.provider} (支持: {valid_providers})")
        if check_fallbacks:
            fallback_entries = [self.llm.fallback, *(self.llm.fallbacks or ())]
            seen_entries: set[int] = set()
            for entry in fallback_entries:
                if id(entry) in seen_entries:
                    continue
                seen_entries.add(id(entry))
                if entry.provider not in valid_providers:
                    errors.append(f"不支持的备用 LLM provider: {entry.provider}")
                if entry.usage_scope != "general":
                    errors.append(
                        f"不支持的备用 LLM usage_scope: {entry.usage_scope}"
                    )

        try:
            self.llm.generation_options()
        except ValueError as exc:
            errors.append(str(exc))

        # 类型即合同：布尔/字符串冒充数值是误配置，必须具名拒绝，不能静默
        # 强转（bool("false") is True）。类型检查独立于 strict（凭据/路径）。
        if isinstance(self.llm.temperature, bool) or not isinstance(
            self.llm.temperature, (int, float)
        ) or (isinstance(self.llm.temperature, float) and not math.isfinite(self.llm.temperature)):
            errors.append(f"temperature 必须是有限数值: {self.llm.temperature!r}")
        if isinstance(self.llm.max_tokens, bool) or not isinstance(self.llm.max_tokens, int):
            errors.append(f"max_tokens 必须是整数: {self.llm.max_tokens!r}")
        if isinstance(self.llm.max_document_chars, bool) or not isinstance(
            self.llm.max_document_chars, int
        ) or self.llm.max_document_chars < 1:
            errors.append(f"max_document_chars 必须是正整数: {self.llm.max_document_chars!r}")
        if type(self.llm.reasoning_split) is not bool:
            errors.append(f"reasoning_split 必须是布尔值: {self.llm.reasoning_split!r}")

        # 数值范围验证
        if self.llm.temperature is not None and not isinstance(self.llm.temperature, bool) \
                and isinstance(self.llm.temperature, (int, float)) \
                and math.isfinite(self.llm.temperature) \
                and not (0 <= self.llm.temperature <= 2):
            errors.append(f"temperature 超出范围 [0, 2]: {self.llm.temperature}")
        if not isinstance(self.llm.max_tokens, bool) and isinstance(self.llm.max_tokens, int) \
                and self.llm.max_tokens < 1:
            errors.append(f"max_tokens 必须为正数: {self.llm.max_tokens}")

        if not llm_only:
            # 验证搜索配置
            if strict and not self.search.api_key:
                errors.append("缺少搜索 API Key (设置 TAVILY_API_KEY 环境变量)")

            # 验证调度配置白名单
            valid_intervals = {"hourly", "daily", "weekly", "monthly"}
            if hasattr(self, '_raw'):
                schedule = self._raw.get("schedule", {})
                for task, interval in schedule.items():
                    if isinstance(interval, str) and interval not in valid_intervals:
                        errors.append(f"不支持的调度间隔: {task}={interval} (支持: {valid_intervals})")

            # 验证路径（仅在严格模式下检查）
            if strict and not self.paths.wiki_root.exists():
                errors.append(f"Wiki 根目录不存在: {self.paths.wiki_root}")

        if errors:
            error_msg = "配置验证失败:\n" + "\n".join(f"  - {e}" for e in errors)
            error_msg += "\n\n请检查 config.yaml 或设置环境变量"
            raise ValueError(error_msg)

    def get_llm_api_key(self) -> str:
        """获取 LLM API Key"""
        return self.llm.api_key

    def get_search_api_key(self) -> str:
        """获取搜索 API Key"""
        return self.search.api_key

    def get_wiki_root(self) -> Path:
        """获取 Wiki 根目录"""
        return self.paths.wiki_root

    def to_dict(self) -> Dict[str, Any]:
        """转换为字典"""
        return self._raw.copy()


# 便捷函数
def load_config(config_path: Optional[Path] = None) -> Config:
    """加载配置的便捷函数"""
    return Config.load(config_path)


# 向后兼容
def get_config() -> Config:
    """获取默认配置"""
    return load_config()


def main() -> int:
    """Report runtime configuration status without printing credentials."""
    import sys

    try:
        config = load_config()
        print("✅ 配置加载成功")
        print(f"  Wiki 根目录: {config.paths.wiki_root}")
        print(f"  LLM 提供商: {config.llm.provider}")
        print(f"  LLM 模型: {config.llm.model}")
        print(f"  搜索引擎: {config.search.engine}")

        # 验证 API Key
        if config.llm.api_key:
            print("  LLM API Key: 已配置")
        else:
            print("  ⚠️ LLM API Key 为空")

        if config.search.api_key:
            print("  搜索 API Key: 已配置")
        else:
            print("  ⚠️ 搜索 API Key 为空")

        return 0
    except Exception as e:
        print(f"❌ 配置加载失败: {e}", file=sys.stderr)
        return 1
