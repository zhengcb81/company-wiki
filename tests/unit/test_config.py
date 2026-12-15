"""
核心功能测试
测试配置加载、基本功能
"""

import pytest
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "scripts"))

from config import Config, load_config


@pytest.fixture
def test_config_file(tmp_path):
    """创建测试配置文件"""
    config_content = """
schedule:
  news_collection: "daily"
  report_check: "weekly"

llm:
  provider: "deepseek"
  model: "deepseek-v4-flash"
  base_url: "https://api.deepseek.com"

search:
  engine: "tavily"
  tavily_api_key: "tvly-test-key-456"
  results_per_query: 8
  language: "zh"

paths:
  wiki_root: "~/test-wiki"
"""
    config_file = tmp_path / "config.yaml"
    config_file.write_text(config_content)
    return config_file


@pytest.fixture
def env_vars(monkeypatch):
    """设置环境变量"""
    monkeypatch.setenv("DEEPSEEK_API_KEY", "env-deepseek-key")
    monkeypatch.setenv("TAVILY_API_KEY", "env-tavily-key")


class TestConfig:
    """测试配置管理"""

    def test_load_from_file(self, test_config_file, monkeypatch):
        """测试从文件加载配置（隔离环境变量）"""
        monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
        monkeypatch.delenv("TAVILY_API_KEY", raising=False)
        config = load_config(test_config_file)

        assert config.llm.provider == "deepseek"
        assert config.llm.api_key == ""
        assert config.search.api_key == "tvly-test-key-456"

    def test_env_override(self, test_config_file, env_vars):
        """测试环境变量覆盖"""
        config = load_config(test_config_file)

        # 环境变量应该覆盖文件配置
        assert config.llm.api_key == "env-deepseek-key"
        assert config.search.api_key == "env-tavily-key"

    def test_validation(self, tmp_path, monkeypatch):
        """测试配置验证"""
        # 创建缺少 API Key 的配置
        config_content = """
llm:
  provider: "deepseek"
  api_key: ""
search:
  engine: "tavily"
  tavily_api_key: ""
"""
        config_file = tmp_path / "config.yaml"
        config_file.write_text(config_content)

        # 移除测试环境变量和环境变量中的 API Key，启用严格验证
        monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
        monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
        monkeypatch.delenv("TAVILY_API_KEY", raising=False)

        # 应该抛出 ValueError
        with pytest.raises(ValueError) as exc_info:
            load_config(config_file)

        assert "配置验证失败" in str(exc_info.value)

    def test_missing_file(self, tmp_path):
        """测试配置文件不存在"""
        config_file = tmp_path / "nonexistent.yaml"

        # 应该使用默认值
        config = load_config(config_file)

        assert config.llm.provider == "minimax"
        assert config.search.engine == "tavily"

    def test_get_methods(self, test_config_file):
        """测试获取方法"""
        config = load_config(test_config_file)

        assert config.get_llm_api_key() == config.llm.api_key
        assert config.get_search_api_key() == config.search.api_key
        assert isinstance(config.get_wiki_root(), Path)

    def test_to_dict(self, test_config_file):
        """测试转换为字典"""
        config = load_config(test_config_file)

        data = config.to_dict()
        assert isinstance(data, dict)
        assert "llm" in data


def test_model_only_configuration_does_not_require_a_user_profile(tmp_path):
    import os
    import subprocess

    configuration = tmp_path / "model.yaml"
    configuration.write_text("llm: {provider: deepseek, model: offline-model}\n", encoding="utf-8")
    code = """
import pathlib, sys

def unexpected_profile(cls):
    raise AssertionError("model-only settings must not resolve a user profile")

pathlib.Path.home = classmethod(unexpected_profile)
from company_wiki.runtime_config import Config
configuration = Config.load(pathlib.Path(sys.argv[1]), validation_scope="llm")
assert configuration.llm.model == "offline-model"
assert configuration.paths.wiki_root == pathlib.Path(sys.argv[1]).parent
assert configuration.paths.downloader_dir is None
"""
    allowed = {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR"}
    environment = {key: value for key, value in os.environ.items() if key.upper() in allowed}
    environment.update(DEEPSEEK_API_KEY="test-offline-config-fixture", PYTHONUTF8="1",
                       PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"))
    result = subprocess.run(
        [sys.executable, "-B", "-c", code, str(configuration)],
        cwd=tmp_path, env=environment, stdin=subprocess.DEVNULL, capture_output=True,
        timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert result.returncode == 0, result.stderr.decode("utf-8")


class TestConfigDefaults:
    """测试配置默认值"""

    def test_implicit_wiki_root_follows_its_configuration_owner(self, tmp_path, monkeypatch):
        from company_wiki.model_config import repository_models_path
        from company_wiki.runtime_config import PathsConfig

        monkeypatch.delenv("WIKI_ROOT", raising=False)
        actual_config = tmp_path / "config.yaml"
        actual_config.write_text("{}\n", encoding="utf-8")
        assert load_config(actual_config).paths.wiki_root == tmp_path
        assert PathsConfig().wiki_root == repository_models_path().parents[1]

    def test_downloader_paths_use_explicit_config_or_env_without_sibling_guess(
        self, tmp_path, monkeypatch
    ):
        """下载器路径仅来自显式配置或 CWP_SID_ROOT，未配置时为 None。"""
        from config import PathsConfig

        monkeypatch.delenv("CWP_SID_ROOT", raising=False)
        assert PathsConfig().downloader_dir is None
        assert PathsConfig().windows_downloads is None

        loaded_default = Config._build_config({}, tmp_path)
        assert loaded_default.paths.downloader_dir is None
        assert loaded_default.paths.windows_downloads is None

        env_root = tmp_path / "sid-env"
        monkeypatch.setenv("CWP_SID_ROOT", str(env_root))
        assert PathsConfig().downloader_dir == env_root
        assert PathsConfig().windows_downloads == env_root / "downloads"

        loaded_env = Config._build_config({}, tmp_path)
        assert loaded_env.paths.downloader_dir == env_root
        assert loaded_env.paths.windows_downloads == env_root / "downloads"

        explicit_root = tmp_path / "sid-yaml"
        loaded_explicit = Config._build_config(
            {"paths": {"downloader_dir": str(explicit_root)}}, tmp_path
        )
        assert loaded_explicit.paths.downloader_dir == explicit_root
        assert loaded_explicit.paths.windows_downloads == explicit_root / "downloads"

    def test_default_values(self):
        """测试默认值"""
        from config import LLMConfig, SearchConfig

        llm = LLMConfig()
        assert llm.provider == "minimax"
        assert llm.model == "MiniMax-M3.1-Flash"
        assert llm.fallback.provider == "glm"
        assert llm.fallback.model == "glm-5.3-flash"
        assert llm.max_tokens == 8192
        assert llm.temperature == 1.0

        search = SearchConfig()
        assert search.engine == "tavily"
        assert search.results_per_query == 8
        assert search.language == "zh"


@pytest.mark.unit
def test_config_module_import():
    """测试配置模块导入"""
    from config import load_config, get_config

    assert Config is not None
    assert load_config is not None
    assert get_config is not None

    print("✅ 配置模块导入成功")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
