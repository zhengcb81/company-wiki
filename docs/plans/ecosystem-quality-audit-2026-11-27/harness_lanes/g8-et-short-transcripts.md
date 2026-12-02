# ET-G05 · 短电话会与归档期次

## 交给一个 harness 的范围

所属模块 earnings-transcripts。在 `C:/Temp/s6a/et-r08` 使用 `codex/s6-p3-r08-et-remediation`。已按发布分支 `main` 的 `f4edcb854e8fddba15ece1eeb6cf050a1a0d7dd7` 建好工作树。第一步在这个目录读本卡、[门禁台账](../p3-runtime-gate-relaxation.md) 的 `ET-G05` 和[所属整卡](p3-r08-et-remediation.md)，核对当前提交和未提交路径。这个 harness 独占这一项，整卡其余工作由总控排队。

`src/earnings_transcripts/providers/transcript_extraction.py` 和 `storage/transcript_artifact.py` 的正文与归档期次，及对应测试。沿用当前公开提取结果、原语言 TXT 和来源绑定。 其他 owner 负责FF/CWP、ET 的授权与 provider 选择、网络传输、付费控制和翻译。

## 从旧版到公开入口

1. 复用本仓 DU7 离线端到端夹具，通过下载工具的公开入口送入带标题和 `<article>` 的 150 字原文，期次为 `1999Q4`。分别冻结旧版缺 main、短正文或期次不识别的结果，不能只把三个问题串成一个失败。
2. 在 `tests/test_s6_short_archival_transcripts.py` 固定旧版的可复现差异，再改本仓实际入口与实现。优先 main，其次 article，再用可读正文区。短而非空的原文带诊断返回。导航、登录页、损坏 HTML 和无可靠正文不能变成电话会。保留日期/期次冲突的原始证据，复用旧正常文本并检查字节；重复运行不再采集。对比旧版投影时如实标出改变。
3. 在各自临时根执行 `python -B -m pytest -q tests/test_s6_short_archival_transcripts.py tests/test_du7_extraction_e2e.py`。再从源码目录以外运行安装包的公开入口一次。旧回归若断言了本卡的误拒，改为断言新的正确行为，交接时指出对应测试。
4. 验收观察量为：从公开入口读回公司、1999Q4、完整原语言正文和短文诊断，反例以及既有免费/付费恢复接口仍按原作业处理。 复验处理完自己的临时根。Windows 本机复用 `C:/Temp/s6a/p3-win-private-tree-v2.ps1` 运行 Git、Python 与测试子进程。公开入口的本地替身不访问外部网络。

## 独审与交接

功能候选可独立完成。由另一位 agent 从冻结的源码提交自己复跑关键正反例和公开入口，审查所有变更、范围和漏测事项。修复其发现、重验后再交接。将结果放入本仓 `docs/plans/s6-p3-08-et/review/p3-r08/et-g05/handoff.md`，随附或链接原始 RED/GREEN 记录和独审回执。写明门禁 ID、旧版 SHA、源码 SHA、证据提交、命令与退出码、预期与实际、独审是否通过、分支及 PR、是否已入主线。在本仓 PWF 回填相同链接。

由本仓 harness 提交并推候选，ROOT 签收并协调合并。P3-R08 的全仓计数与统一工具验收由整卡 owner 汇总，引用此份证据。若新发布线已经修好同一问题，用旧版本复现与主线同用例、源码和审查证据交付，避免复制实现。
