# P3-02B 移交项：不属于本卡的故障与未证明项

> 本卡只拥有打包元数据、验收测试与本目录的证据。以下每一项都在洁净安装里被**实测**到，
> 但根因在业务源码或运行配置侧，因此按卡要求交回总控/源码 owner。
> 每项给出原入口、原命令、最小输入、退出码与可核验留痕。

## OI-1（P1）安装后的 wheel 没有 `config/`，预算上限在 import 期不可解析

- **原入口**：`company-wiki-narrative-batch`（任何走 `document_work_budget_factory()` 的命令同因）
- **原命令**：`company-wiki-narrative-batch --project-root <root> --catalog-config <root>/config/catalog.json --automation-db <root>/automation.db --work-dir <root>/run-work --request <root>/request.json`
- **最小输入**：一条 `narrative-batch-request/1`，含一个本地合成 transcript 与回环模型端点
- **退出码**：`1`
- **stdout**：`{"budget":{...},"documents":[{"artifact_ref":null,...,"status":"failed"}],"error":"NARRATIVE_BATCH_FileNotFoundError","run_id":"...","schema_version":"narrative-batch-result/1","status":"failed"}`
- **留痕**：运行观察文件记录了完整异常位置链
  `narrative_batch_command.py:execute → narrative_batch.py:run_batch → narrative_batch.py:_run_owned → resource_budget.py:document_work_budget_factory → resource_budget.py:load_budget_policy → read_text`
- **根因**：`src/company_wiki/resource_budget.py:55` 的 `budget_policy_path()` 回落到
  `Path(__file__).resolve().parents[2] / "config" / "resource_budget.yaml"`。安装后
  `__file__` 位于 `<venv>/Lib/site-packages/company_wiki/`，`parents[2]` 是 `<venv>/Lib`，
  该目录不存在。`src/company_wiki/model_config.py:34` 的 `repository_models_path()` 同形。
- **为什么不是本卡的打包缺陷**：仓库自己已定调「预算上限是部署配置，不是包数据」
  （`tests/contract/test_module_owner_isolation.py::test_budget_policy_file_is_not_inside_the_installed_package`），
  因此它不应被塞进 wheel；缺的是**安装后的可用默认/清晰报错**。
- **建议**（属源码 owner）：`budget_policy_path()` 在安装布局下找不到仓库副本时，
  抛出带可操作说明的错误（点名 `COMPANY_WIKI_BUDGET_CONFIG`），而不是 `FileNotFoundError`；
  `models_path_for()` 的 `<config dir>/config/models.yaml` 形态也需要写进文档，
  否则 `<root>/config/source_catalog.yaml` 会去找 `<root>/config/config/models.yaml`。
- **本卡的处置**：验收测试按仓库既有部署面，用预算合同夹具（`unit.test_resource_budget_policy.write_policy`）
  **合成**同值策略文件并经 `COMPANY_WIKI_BUDGET_CONFIG` 指给它，
  测试注释写明「上限是部署配置，不是包数据」；不读生产文件。
- **独立审查的补充实测**（`independent-review.md` §G）：同一安装、不带该环境变量时
  `FileNotFoundError: ...\<venv>\Lib\config\resource_budget.yaml`；
  `models.yaml` 同缺（`ValueError: config/models.yaml not found; model configuration is required`）；
  `runtime_config` 的 `WIKI_ROOT` 在安装后解析为 `<venv>/Lib`。

## OI-2（P2）`document_normalization` 在 import 期急切加载可选重型 SDK

- **原入口**：`company-wiki-narrative-read`、`company-wiki-narrative-batch`
- **原命令**：`company-wiki-narrative-read --help`
- **最小输入**：无参数（`--help` 即可复现，与任何资料无关）
- **退出码**：`1`（洁净 base 安装、无 `catalog` extra 时）
- **留痕**：`ModuleNotFoundError: No module named 'lxml'`，位置
  `automation/narrative_batch.py:26 → source_catalog/narrative_normalization.py:15 → document_normalization/__init__.py:28 → document_normalization/docx_parser.py:15`
- **独立审查的补充实测**（`independent-review.md` §G/F）：`lxml` 缺失时
  `company-wiki-narrative-read` 退出 1，与本条一致。
- **根因**：`src/company_wiki/document_understanding` 同层按蓝图应只允许 `parser_adapters`
  懒加载可选重型 SDK；当前 `document_normalization/__init__.py` 直接 import `docx_parser`。
- **为什么不是本卡的打包缺陷**：`lxml` 已在 `catalog`/`all` extra 中声明，
  仓库自有的「normalization 保持为 extra 能力」合同也禁止把它放进 base；
  改这里是业务源码（主线正在接线 narrative batch）。
- **建议**：由源码 owner 把 eager import 收回 `parser_adapters`，使 narrative 入口在
  只装 base 的环境也能启动。

## OI-3（P2）部署安装形态只写在 `requirements.txt`，不在包元数据里

- **原入口**：`company-wiki-identify`、`company-wiki-narrative-read`、
  `company-wiki-narrative-batch`、`company-wiki-source-catalog`（base-only 安装下不能启动的 4 个非 base 命令）
- **原命令**：`pip install company-wiki`（不带 extra）之后 `<command> --help`
- **最小输入**：无参数（`--help` 即可复现）
- **退出码**：`1`
- **留痕**：独立审查实测（`independent-review.md` §F/G）：base-only 环境下这 4 个命令退出 1，
  拒绝原因指向 `catalog` extra 已声明的发行版；本卡的 base-only 验收测试
  （`test_base_console_commands_start_without_the_optional_sdks`）把这一事实固化为可执行断言。
- **事实**：`pip install company-wiki` 只装 base 依赖，此时上述 4 个命令仍需 `catalog` extra。
  仓库的部署集合由 `requirements.txt` 记录，其注释已写明「CI installs from requirements.txt without extras」。
- **建议**：在 README 或发布说明里写明部署安装形态为 `company-wiki[catalog]`，
  让「装 wheel」与「装部署环境」不再需要靠读 `requirements.txt` 推断。

## OI-4（P3，可选）wheel 没有 `py.typed`

- **事实**：`src/company_wiki` 全量带类型标注且 CI 跑 `mypy src`，但 wheel 不含 `py.typed`，
  下游（StockWiki / RF / Dashboard）无法消费内联类型。
- **为什么本卡不动**：补 `py.typed` 是对外类型面的承诺，而仓库 mypy 仍是
  `follow_imports = "skip"` 的分层检查；应由 owner 决定后再补。

## OI-5（记录，不是缺陷）刻意不随 wheel 发布的两个包内文件

- `document_understanding/profiles/reading_defaults.json`：阅读目录编译器的**编译期输入**，
  运行期产物是随 wheel 发布的 `reading_catalog.json`。
- `document_understanding/layout_hints/README.md`：包内说明文档，运行期不读取。
- 两者由 `tests/contract/test_installed_package_acceptance.py::test_wheel_carries_every_runtime_resource_of_the_published_package`
  以显式白名单断言，避免以后被误当成漏包。
