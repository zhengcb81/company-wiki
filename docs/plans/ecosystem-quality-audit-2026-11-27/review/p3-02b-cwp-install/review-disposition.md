# P3-02B 独立审查处置（实施者，2026-11-30）

审查结论：**Accept with open items**（见 [`independent-review.md`](independent-review.md)）。
审查 agent 独立复核并实测了 11 个入口、发布布局外的 wheel 构建/安装/空目录启动、
依赖拒绝环境的"真负性"、复现回退实验（把 `beautifulsoup4` 移出 base 后两条测试是否真的失败）、
安装后 `config/` 缺失的实测影响，并确认仓库未被本次审查修改。

下面逐条给出实施者处置。处置提交：`a1c9609f8`（在该提交上 `tests/contract/test_installed_package_acceptance.py` 8 项全绿）。

| # | 审查发现 | 级别 | 处置 | 提交 |
|---|---|---|---|---|
| 1 | `test_no_public_command_imports_an_undeclared_dependency` 不守护打包修复（声明宇宙含 extras，回退后仍通过——审查实测 `DECLARED-UNIVERSE TEST WOULD FAIL: False`） | P1 | 已改：docstring 明确"声明宇宙 = base ∪ extras，本测试证明没有**未声明**依赖；base 面不含 extra 的保证由 base-only 测试承担"。base-only 测试新增显式断言（见 #2） | `a1c9609f8` |
| 2 | 洁净间是宿主完备的，"11 个命令都能跑"只对部署环境成立；docstring 未披露 | P1 | 已改：`test_every_declared_console_script_starts_in_the_clean_room` docstring 明确"依赖环境 = 部署集合"；base-only 测试现在把 OI-3 的事实变成可执行断言：非 base 命令在 base-only 环境下**要么启动，要么其拒绝必须指向项目在某个 extra 里声明过的发行版**（实测：`identify` 启动，`narrative-read`/`narrative-batch`/`source-catalog` 因 `lxml` 被拒） | `a1c9609f8` |
| 3 | base 闭包测试在极简宿主上可能空过（未断言拒绝集合非空） | P2 | 已修：补 `assert refused, "the host environment offers no distribution to compare"` | `a1c9609f8` |
| 4 | 闭包是宿主派生；extra 判定是子串而非 marker 解析 | P2 | 已修：改用 `packaging.requirements.Requirement` 解析 + `marker.evaluate()`（extra 条件与 `python_version` 等条件都按当前解释器求值）；宿主缺失的已声明发行版在 strict 闭包下抛 `MissingHostDistribution`（带名字），不再静默缩小闭包 | `a1c9609f8` |
| 5 | 一次性环境清理失败不可见（实测 85MB 残留 + `WinError 145`） | P2 | 已修：`remove_tree` 重试 4 次，幸存路径以 `RuntimeWarning` 上报（pytest 摘要可见），不再静默吞掉 | `a1c9609f8` |
| 6 | 批处理验收证明"配置好的部署"而非"裸安装"（`COMPANY_WIKI_BUDGET_CONFIG` 由测试提供） | P2 | 已披露：测试 docstring 明确预算上限是部署配置而非包数据（与仓库自有合同 `test_budget_policy_file_is_not_inside_the_installed_package` 一致）；`open-items.md` OI-1 记录根因与 owner；交接表已注明 | `a1c9609f8` |
| 7 | checkout 泄漏检查只看本工区（宿主的 editable 安装指向另一个 checkout） | P2 | 已修：改为检测任何能提供 `company_wiki/__init__.py` 的 `sys.path` 目录（排除本次安装自身与 pytest 自身的探针 cwd） | `a1c9609f8` |
| 8 | venv 内 `importlib.metadata` 歧义（宿主 dist-info 并存） | P3 | 记录：venv 自身 site-packages 先于借用路径，导入以 wheel 为准（测试断言 `__file__` 在 venv 内）；两个 dist-info 同为 0.1.0，不影响结论 | 不改（P3，影响面为零） |
| 9 | wheel 用宿主构建工具构建（`--no-build-isolation`） | P3 | 记录：离线可复现是本卡证据的要求；`[build-system] requires` 的钉版仅约束 `pip install` 构建隔离场景；验收读到的 METADATA 仍是真实 wheel 元数据 | 不改（P3，有意为之） |
| 10 | 未清 `PYTHONHOME`/`PYTHONSTARTUP` | P3 | 已修：`clean_environment` 一并清除 | `a1c9609f8` |
| 11 | 复审对象在复审期间移动（三个后续提交落在复审窗口内） | P3 | 已登记：`handoff.json` 列出全部 5 个提交，审查最终针对 `ac08b0035` 重跑通过；其后的 `a1c9609f8` 只改验收测试本身（8 项全绿） | 记录 |

审查交给其他 owner 的开放项与本卡 [`open-items.md`](open-items.md) 一致（预算上限默认值/可操作报错、
`config/models.yaml`、`document_normalization` 急切可选 SDK、部署安装形态文档、`py.typed`）。

**独审后的回归**（`a1c9609f8` 上）：
`tests/contract/test_installed_package_acceptance.py` 8 项全绿（215s，exit 0）。

## 独审复验（第二遍）与回归修复

复验报告：[`independent-review-followup.md`](independent-review-followup.md)（针对 `a1c9609f8` + 工作区，实测 14 passed）。
复验确认 5 条 P1/P2 已闭合（非空拒绝集、marker 语义与 strict/tolerant 摆位、清理重试上报、
任意 checkout 泄漏检测、`PYTHONHOME` 清除、诊断通道确能读到 machine_stderr 命令的拒绝、
合成预算策略与部署文件同值且不读生产文件）。

复验同时抓到实施者上一轮修复引入的**回归**（P1）：
base-only 测试把"启动或拒绝指向已声明 extra"的规则错误地应用到了**全部 11 个**命令，
`BASE_CONSOLE_SCRIPTS` 变成无人引用的死常量——回退实验显示 4 个 base 命令以 `bs4` 拒绝失败而测试仍通过。
处置（本轮提交）：

1. **恢复 base 面断言**：`BASE_CONSOLE_SCRIPTS` 的 7 个命令在 base-only 环境必须 rc=0 并打印用法
   （这正是守护打包修复的可执行断言）；"启动或拒绝指向已声明 extra"的规则只用于 base 面之外的命令。
2. 复验残留 #3：宇宙测试的拒绝判定收窄为本证明自己的拒绝消息（`_blocker_refusals`），
   命令自报的"已处理 import 错误"不再被当成拒绝；base-only 测试保留宽口径（未声明缺失正是它要抓的）。
3. 复验残留 #4：extras 判定从子串 `"extra =="` 改为 `packaging` 解析后的 marker 变量检查
   （夹具新增 `optional_requirements()`）。
4. 复验残留 #5：`BASE_CONSOLE_SCRIPTS` 重新被测试引用，死常量消失。

另据 Linux 复跑追因：宇宙测试在 Linux 上曾因 `tomli` 严格闭包报 `MissingHostDistribution`——
根因是 wheel 的 `test` extra 声明了 `tomli>=2; python_version < "3.11"`（Linux 宿主未装），
属宿主能力差异而非产品缺陷；宇宙闭包改为 tolerant 并在 docstring 说明其含义后，Linux 全绿。

**两平台最终回归**：Windows 14+22 passed（334s 合并 36 passed）；Linux（WSL Ubuntu / CPython 3.12.13）
14+22 passed。证据：[`acceptance/linux-acceptance-run.log`](acceptance/linux-acceptance-run.log)。

## 独审三验（第三遍）与 P3 残留收口

报告：[`independent-review-final.md`](independent-review-final.md)（针对 `f60633fd3`，结论 **Accept**）。
三验实测确认：base 面断言恢复后，**用提交中的测试函数本体**对回退 wheel 执行，
`test_base_console_commands_start_without_the_optional_sdks` 真实失败（`company-wiki-company-sources` rc 1）
——打包修复重新由洁净室模块以可执行方式守护；三个残留全部闭合；Linux 记录与日志逐项一致，
且日志中 `Ignoring tomli: markers … don't match your environment` 正是宽容宇宙闭包所针对的宿主缺口。

三验遗留 4 条 P3，本轮全部收口：

| # | 发现 | 处置 |
|---|---|---|
| 1 | extras 判定按 `\bextra\b` 文本搜索，marker **值**含 "extra"（如 `os_name == "extra"`）会误判 | 夹具新增 `marker_reads_extra()`：语义遍历已解析 marker 的变量节点，只有真正读取 `extra` 变量才算 extra 条件 |
| 2 | Linux 日志对失败的 `git status` 记了 `exit: 0`（脚本缺陷，证据行错误） | 运行脚本已改为"无法从 WSL 解析"分支；提交的日志是既有运行的原始证据不回写，缺陷与本条说明记入 `handoff.json` → `linux_run.host_notes` |
| 3 | Linux 交接未说明运行环境是 checkout 的 editable 安装 | `linux_run.environment` 补一句：editable 只装备测试运行器，验收模块自建 wheel/自建 venv，证明仍是洁净室 |
| 4 | `_serves_a_checkout` 的宿主限制未写进模块文档 | 验收模块 docstring 增补宿主要求说明 |

## 三验 P3 收口后的最终回归与提交

实施者修复 #1 时首次把 `marker_reads_extra` 写成了旧版 packaging 的节点形状，导致 extras 集合为空、
两条例子测试失败；已改为兼容两种 `_markers` 形状（新版变量对象 / 旧版 `('var', name)` 对），并用
`os_name == "extra"`（值含 extra，应为 False）、条件 extra（True）、无条件（False）逐一验证。
最终回归（全部 P3 修复后）：**Windows 14+6 passed（162.94s）；Linux（WSL Ubuntu / CPython 3.12.13）
14+22 passed**，其中 Linux 日志的 worktree 段已按 #2 修复记录
`worktree state: not resolvable from WSL`，不再出现错误的 exit 码。
