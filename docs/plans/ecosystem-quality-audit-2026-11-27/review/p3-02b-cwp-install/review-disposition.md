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
