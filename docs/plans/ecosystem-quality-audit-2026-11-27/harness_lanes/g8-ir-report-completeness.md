# IR-G02 · 行业报告完整展示已有证据

## 交给一个 harness 的范围

所属模块 industry-research。在 `C:/Temp/s6a/ir-r11` 使用 `codex/s6-p3-r11-ir-remediation`。已按发布分支 `main` 的 `8a4fa7955747a6e723d724f549cf17cbafb4787b` 建好工作树。第一步在这个目录读本卡、[门禁台账](../p3-runtime-gate-relaxation.md) 的 `IR-G02` 和[所属整卡](p3-r11-ir-remediation.md)，核对当前提交和未提交路径。这个 harness 独占这一项，整卡其余工作由总控排队。

`src/industry_research/reporting/content.py` 负责完整渲染。允许在本仓 `reporting/report_generator.py` 的现有公开 CLI 传入显式摘要数量，以及调整受影响的渲染测试。沿用既有报告结构和输入排序。 其他 owner 负责LLM 输入上下文、模型 token 预算、Quick Scan RPC、数据库和在线行业采集。

## 从旧版到公开入口

1. 通过 `ir-report` 的真实入口读取临时目录中的 25 家公司、12 个指标和 6 条来源，每条用可区分的标识。检查第 25 家公司的详细分析、第 12 个指标、第 6 条来源在所属章节可读。旧版可能正常退出却漏内容，此时 RED 是输出差异。
2. 在 `tests/test_s6_render_complete_report.py` 固定旧版的可复现差异，再改本仓实际入口与实现。默认完整渲染每一个原有栏目中的证据、政策、公司和来源。显式 `--top-companies N` 仅缩小用户指定的公司视图，标出实际展示数与总数，保留来源和指标。用少于 N、大于 N、空集合、重复名称但不同来源的样本固定边界。
3. 在各自临时根执行 `python -B -m pytest -q tests/test_s6_render_complete_report.py tests/test_report_generator.py`。再从源码目录以外运行安装包的公开入口一次。旧回归若断言了本卡的误拒，改为断言新的正确行为，交接时指出对应测试。
4. 验收观察量为：给出完整与摘要两次运行的章节计数及尾项标识，保留顺序，证明没有把内容移到一个用户访问不到的附件。 复验处理完自己的临时根。Windows 本机复用 `C:/Temp/s6a/p3-win-private-tree-v2.ps1` 运行 Git、Python 与测试子进程。公开入口的本地替身不访问外部网络。

## 独审与交接

功能候选可独立完成。由另一位 agent 从冻结的源码提交自己复跑关键正反例和公开入口，审查所有变更、范围和漏测事项。修复其发现、重验后再交接。将结果放入本仓 `docs/plans/s6-p3-11-ir/review/p3-r11/ir-g02/handoff.md`，随附或链接原始 RED/GREEN 记录和独审回执。写明门禁 ID、旧版 SHA、源码 SHA、证据提交、命令与退出码、预期与实际、独审是否通过、分支及 PR、是否已入主线。在本仓 PWF 回填相同链接。

由本仓 harness 提交并推候选，ROOT 签收并协调合并。P3-R11 的全仓计数与统一工具验收由整卡 owner 汇总，引用此份证据。若新发布线已经修好同一问题，用旧版本复现与主线同用例、源码和审查证据交付，避免复制实现。
