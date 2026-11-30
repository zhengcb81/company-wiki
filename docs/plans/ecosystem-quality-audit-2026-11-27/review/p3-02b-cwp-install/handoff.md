# P3-02B company-wiki 洁净安装验收 — 交接

> 卡号 `P3-02B`（S6 Phase 3 · Wave 3A-2 `P3-02` 的 B-03：空目录 wheel 跑满 11 个 console scripts）
> 仓库 `company-wiki`　工区 `C:/Temp/s6a/cw-wl`　分支 `codex/s6-p3-cwp-install-verification`
> 基线 `0616e39a55eb954aa9a0ff7533154170e9e41564`　候选 `27abd5b5c`（打包修复 + 验收模块）　
> 收尾 `a7dacb3b2`（断言加严）、`90b7d0a8f`（资源整体校验）、`ac08b0035`（base 名单取自仓库自有清单）、
> `a1c9609f8`（独审 7 条发现收口）　交接文档为最后一次提交
> 平台 Windows 10.0.26300 x64（win32，Git Bash）；正式双平台矩阵由总控统一跑。

## 1. 结论

洁净安装验收 **通过**，并在本卡范围内修复了一个真实的打包缺陷。

- wheel 从**实际发布布局**（`pyproject.toml` + `README.md` + `src/`）离线构建，装进仓库之外的一次性虚拟环境，
  11 个公开 console script 全部在**空工作目录**里以退出码 0 打印用法；
- 验收过程中发现：**7 个 base 命令里有 4 个在 base-only 安装下根本起不来**
  （`beautifulsoup4` 只声明在 `catalog` extra 里，而身份/上市证据链在 import 期就要它）。
  以失败测试先行，把 `beautifulsoup4>=4.12.0` 补进 `[project].dependencies` 后修复；
- 三个真实行为用例通过**实际安装后的 console script** 跑通：本地来源读取成功、
  无效请求产生原公开结构化错误，摘要批处理离线可独立重放且不二次付费。独立进程的 F4 冷读另见 §4.1；
- 本卡**未**修但已实测定位的故障（安装后没有 `config/`、可选 SDK 在 import 期急切加载等）已按卡要求
  交回总控，见 [`open-items.md`](open-items.md)。

## 2. 首报与最终修复（分开记录）

| 阶段 | 证据 | 结论 |
|---|---|---|
| 首报 | [`acceptance/first-report-base-only-install.json`](acceptance/first-report-base-only-install.json) | base-only 安装：7 个 base 命令中 **3 个通过、4 个失败**（`source-read`、`source-query`、`company-sources`、`source-export-v2`），根因 `ModuleNotFoundError: No module named 'bs4'`；把 `beautifulsoup4` 手工装进同一环境后，7 个命令全部 rc=0 |
| 最终修复 | `pyproject.toml` `[project].dependencies` 增加 `beautifulsoup4>=4.12.0`（`catalog` extra 仍保留该声明，以满足仓库既有 `test_declared_extras_cover_the_optional_sdk_families`） | 候选 wheel 的 METADATA base 依赖含 `beautifulsoup4>=4.12.0`（[`acceptance/final-acceptance.json`](acceptance/final-acceptance.json) `F2`）；真实 base-only 安装（`pip install <wheel>`，依赖来自 PyPI，158s）后 7 个 base 命令全部 rc=0（`acceptance.json` `E3b`） |
| 最终验收 | [`acceptance/final-acceptance.json`](acceptance/final-acceptance.json) | 见下表；候选 wheel sha256 `4fb60eeec4c4dbbecea8c25f9193f0a0f014440ba21091b3ebc06219430d361b` |

## 3. 逐命令验收表（实际安装后的 console script）

安装形态：`pip install <wheel>[catalog]`（即仓库 `requirements.txt` 记录的部署集合），
工作目录为空（`cwd_entries: []`），环境无 `PYTHONPATH`（`pythonpath_present: false`），
解释器 `<clean-room>/venv/Scripts/python.exe`，依赖来源 `<clean-room>/venv/Lib/site-packages` + 宿主 site-packages。

| 命令 | 分发版本 | 退出码 | 验证内容 |
|---|---|---|---|
| `company-wiki-source-export --help` | company-wiki 0.1.0 | 0 | 用法 272B |
| `company-wiki-collect-announcement --help` | company-wiki 0.1.0 | 0 | 用法 537B |
| `company-wiki-source-catalog --help` | company-wiki 0.1.0 | 0 | 用法 4018B |
| `company-wiki-source-read --help` | company-wiki 0.1.0 | 0 | 用法 1659B |
| `company-wiki-source-query --help` | company-wiki 0.1.0 | 0 | 用法 208B |
| `company-wiki-company-sources --help` | company-wiki 0.1.0 | 0 | 用法 379B |
| `company-wiki-source-export-v2 --help` | company-wiki 0.1.0 | 0 | 用法 209B |
| `company-wiki-identify --help` | company-wiki 0.1.0 | 0 | 用法 714B |
| `company-wiki-transcript-import --help` | company-wiki 0.1.0 | 0 | 用法 1377B |
| `company-wiki-narrative-read --help` | company-wiki 0.1.0 | 0 | 用法 938B |
| `company-wiki-narrative-batch --help` | company-wiki 0.1.0 | 0 | 用法 537B |

原始记录：[`acceptance/final-acceptance.json`](acceptance/final-acceptance.json) 的 `F4`
（同表逐命令含耗时；首轮记录保留在 [`acceptance/first-report-console-help-all-eleven.json`](acceptance/first-report-console-help-all-eleven.json)）。

来源核验（`F5`）：`company_wiki.__file__` 落在
`<clean-room>/venv/Lib/site-packages/company_wiki/__init__.py`；
`sys.path` 不含仓库路径；进程 `cwd` 是仓库外的空目录；包内资源
`company_wiki.source_contract.schemas/evidence_span.v1.schema.json` 从安装位置读出。

## 4. 真实行为验证（全部经实际安装后的 console script）

| 用例 | 命令 | 退出码 | 结果 |
|---|---|---|---|
| 本地来源读取成功 | `company-wiki-source-read --config <root>/config/catalog.json --document-id <id> --source-id <id> --content-sha256 <sha>` | 0 | stdout 是原件字节（sha256 与原件一致），stderr 一条 `schema_version 2.1`、`status ok` 的读回执；原件字节未被改写 |
| 无效请求 → 原公开结构化错误 | 同上，但 `--content-sha256 000…0` | 2 | `{"reason":"expected_version_mismatch","schema_version":"2.1","status":"unavailable"}`，stdout 0 字节；本次调用的结构化 stderr 与仓库发布码一致 |
| 无效请求（语法） → 原公开结构化错误 | 同上，但 `--content-sha256 not-a-digest` | 2 | `{"reason":"invalid_request","schema_version":"2.1","status":"blocked"}` |
| 摘要批处理离线可重放 | `company-wiki-narrative-batch --project-root <root> --catalog-config <root>/config/catalog.json --automation-db <root>/automation.db --work-dir <root>/run-work --request <root>/request.json` | 0 / 0 | 首次 `status completed`、`artifact_ref` 非空、`budget {tokens 92, estimated_micro_usd 111}`；**第二次执行返回完全相同的 documents 与 budget，回环模型只被调用 1 次**（重放不再付费）。模型端点是 `127.0.0.1` 回环替身，无外部模型、无外部网络 |

原始记录：[`acceptance/final-acceptance.json`](acceptance/final-acceptance.json) 的 `F6`/`F7a`/`F7b`/`F8`
（`F6`：stdout 95B，`stdout_sha256 == original_sha256 == c75f6fa7…8322f8`；
`F8`：`budget {tokens 92, estimated_micro_usd 111}`，`documents_equal: true`、`budget_equal: true`、`provider_calls: 1`）。

## 4.1 正式安装的失败冷读

独立测试先通过空目录中的 `company-wiki-source-read` 打开不存在的合成配置。公开回执保留 `2.1`、`unavailable` 和 `reader_unavailable`，退出码为 2。随后另一个进程使用同一套已安装 wheel 执行 `python -I -m company_wiki.runtime_trace --run-id installed-source-read --attempt-id missing-catalog-config`。按原 run/attempt 恢复 `source-read` 和原生 `FileNotFoundError`，不同 attempt 返回 `not_found`。两个进程共用一次性诊断目录，冷读时不重跑来源操作。

该回归由总控在作者的交接提交 `2c0d5ad12cba6ae7d108001a17fb056fb970937f` 上定点补入。原 [11 个入口与业务回执](acceptance/final-acceptance.json) 和 [清理结论](acceptance/cleanup-receipt.json) 各有记录。本次两条实装回归与清理记录见 [安装冷读收据](acceptance/installed-cold-read.json)。最终组合验收仍用实际发布候选的 wheel 复跑。

## 5. 依赖来源与「负环境」

- 依赖来源：干净 venv 只装 wheel；第三方依赖由宿主解释器的 site-packages 经 `.pth` 借给 venv，
  借用的具体路径写进验收报告（`final-acceptance.json` 的 `F3`/测试输出），不隐藏。
- 「负环境」：验收模块从 **wheel 自己的 METADATA** 计算 base 依赖闭包
  （`Requires-Dist` 中带 extra 标记的一律不进 base 闭包），再把闭包之外的所有宿主发行版**拒绝**掉
  （venv 内 `.pth` 注入的 `meta_path` 拦截器）。因此：
  - `test_base_console_commands_start_without_the_optional_sdks` 证明 7 个 base 命令在「只有 base 依赖」的环境里能启动；
  - `test_no_public_command_imports_an_undeclared_dependency` 证明 11 个公开命令都不会去用**声明之外的**发行版
    （把 `beautifulsoup4` 从 base 移除后，这条测试会因 `bs4` 被拒绝而失败）。
- 两条测试都不依赖固定名单：拒绝集合由 wheel 元数据与宿主实际发行版现算。

## 6. 写入范围与清理

- 本卡写入仅 4 个路径：
  `pyproject.toml`（打包元数据）、
  `tests/contract/test_packaging_contract.py`（静态合同 +2）、
  `tests/contract/installed_package_acceptance_fixtures.py`（本卡专属夹具）、
  `tests/contract/test_installed_package_acceptance.py`（独立验收测试）。
  业务源码与 CI 配置**未**触碰。
- 一次性产物（wheel、venv、发布布局副本、合成目录、批处理工作目录）全部在仓库之外创建，测试结束即删除
  （最终运行的 scratch 根 `p302b-final-…` 已核实在证据落盘后删除，不存在残留）；
  pytest 的 basetemp 由仓库自带机制清理（`CW-BASETEMP-CLEANUP` 日志）。
- 命令运行时会在 `HOME` 下写诊断通道状态（`.local/state/company-wiki/...`）。验收把 `HOME`/`USERPROFILE`
  指向一次性空目录，因此这些写入不落仓库，并随目录一起删除。
- `git status --short` 在验收运行前后均为空（工作树只有本卡的改动，已提交为 `27abd5b5c`、`a7dacb3b2`、
  `90b7d0a8f`、`ac08b0035`、`a1c9609f8`）。早期执行快照 `F9_cleanup.removed_after` 为 `false`。结论以随后生成、并经接收方按原路径只读复核的清理回执为准。[`acceptance/cleanup-receipt.json`](acceptance/cleanup-receipt.json)。
- 下载如实记录：独立证据运行中的两次 `pip install`（`acceptance.json` 的 `E3a`/`E4a`，158s/320s）
  从 PyPI 安装了 wheel **自己已声明**的依赖集合（base / base+catalog）——这是卡要求的"依赖安装问题"核查，
  与仓库 CI 用 `requirements.txt` 安装的是同一集合；无公司资料下载。
- **提交的测试全程离线**（`pip wheel --no-index`、`pip install --no-index --no-deps`，`acceptance_dependencies.pth` 只借用宿主已装好的发行版）；
  无模型费用（`127.0.0.1` 回环替身）、无生产写入；采集只用临时合成资料。

## 7. 测试记录（真实命令与环境）

| 命令 | 环境 | 退出码 |
|---|---|---|
| `python -m pytest tests/contract/test_installed_package_acceptance.py tests/contract/test_packaging_contract.py tests/contract/test_installed_public_entrypoints.py tests/contract/test_module_owner_isolation.py -p no:cacheprovider --no-header -q` | Windows / CPython 3.13.9 / 仓库自带 basetemp | 0（**36 passed**，334s） |
| `python -m ruff check <CI lint scope>` | 同上 | 0 |
| `python tools/check_dependencies.py` | 同上 | 0（声明与 requirements.txt 一致） |

**Linux 复跑（卡要求"Linux 如有可用主机也跑同一套"）**：WSL Ubuntu（WSL2）+ uv 管理的
CPython 3.12.13，环境按仓库 CI 配方（`pip install -r requirements.txt -r requirements-test.txt -e .`，
`pip check` 与依赖声明检查均通过），同一工区同一套测试：

| 命令 | 退出码 |
|---|---|
| 验收模块 + 打包合同（14 项） | 0（**14 passed**，64.56s） |
| 仓库既有 installed-entrypoints + owner-isolation（22 项） | 0（**22 passed**，66.15s） |

原始记录：[`acceptance/linux-acceptance-run.log`](acceptance/linux-acceptance-run.log)。
Linux 主机说明：Ubuntu 的 python3.12 被发行版裁掉了 `ensurepip`，stdlib `python -m venv` 无法自举
（验收测试与仓库既有合同都用它建一次性 venv），故用 `uv python install 3.12` 提供完整 stdlib 的解释器；
链接工区的 `.git` 指针是 Windows 绝对路径，WSL 内 `git status` 无法解析，工区状态以 Windows 侧记录为准。

失败测试先行的顺序记录：先在未修的 `pyproject.toml` 上得到
`test_base_console_commands_start_without_the_optional_sdks` 与
`test_no_public_command_imports_an_undeclared_dependency` 两条**真实失败**（`bs4` 被拒 / `reader_unavailable`），
再补依赖，再全绿。

并发注意（实测）：同一工区里同时跑两个验收会话会互相干扰——本卡有一次在独审 agent 仍在跑测试时
复跑本模块，会话中途自己的 scratch 根被另一会话的清理动作删掉，得到
`FileNotFoundError: ...\wheels\company_wiki-0.1.0-py3-none-any.whl` 与若干退出码 1。
这是环境互删，不是产品回归（单独复跑即全绿）；总控重跑时请保证同一工区同一时刻只有一个验收会话。

## 8. 独立审查

**结论：Accept with open items**（11 条发现：7 条已在本卡修复、4 条已记录/交回 owner）。
报告全文与逐条处置见 [`independent-review.md`](independent-review.md) 和
[`review-disposition.md`](review-disposition.md)。

- 审查 agent 独立重跑两条合同测试（14 passed / 22 passed）与依赖声明检查，并**实测回退**：
  把 `beautifulsoup4` 移出 base 重新构建 wheel 后，`test_base_console_commands_start_without_the_optional_sdks`
  真实失败（4 个 base 命令退出 1），静态打包合同同样失败——确认打包修复不是被测试名字撑起来的；
- 审查同时实测了安装后 `config/` 缺失的影响（预算上限 FileNotFoundError、`models.yaml` 缺失），
  与本卡 [`open-items.md`](open-items.md) 的 OI-1 一致；
- 实施者按 7 条 P1/P2 发现再提交 `a1c9609f8`（marker 解析的依赖闭包、非空拒绝集、
  非 base 命令的拒绝必须指向已声明 extra、任意 checkout 泄漏检测、
  machine_stderr 命令的诊断通道读取、可上报的清理、`PYTHONHOME` 清除），其后验收模块 8 项全绿；
- 首次独审曾被平台以「Token Plan 用量上限 (2056)」终止（见该文件开头的历史记录），
  第二次发起后完成，未绕过任何平台限制。

## 9. 复现

```bash
cd C:/Temp/s6a/cw-wl
git checkout codex/s6-p3-cwp-install-verification
python -m pytest tests/contract/test_installed_package_acceptance.py tests/contract/test_packaging_contract.py -p no:cacheprovider --no-header -q
```

候选安装测试只验证本卡自己的版本；总控在实际整卡候选上重跑同一套测试即可。
