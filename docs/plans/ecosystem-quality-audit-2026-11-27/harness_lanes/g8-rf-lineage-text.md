# RF-G04 · 完整读回预测计算所引用的长证据

## 工作目录与第一步

在 `C:/Temp/s6a/rf-r04` 工作，分支 `codex/s6-p3-r04-rf-remediation`，冻结起点 revenue-forecast origin/main `f7bf8b62cfbbfbbcbec0e3615ecef02289ec2aff`。先核对本工区 HEAD 和未提交路径，读[原仓整卡](p3-r04-rf-remediation.md)及[运行时台账](../p3-runtime-gate-relaxation.md)中 RF-G04。此卡可以在已冻结的输入输出上先开工，总控使用[调度表](../priority-and-dispatch-20261202.md)汇总最终整卡证据。

## 实施与验收

工作只涉及 `scripts/rf_forecast/catalog/report_catalog_lineage.py` 的 ID、原生定位符、摘录三类字段，以及新文件 `tests/b35_lineage/test_open_evidence_text.py`。原有 fixture 和公开目录命令可直接使用。预测模型、收费采集、来源归档容量、Dashboard 传输层和其他门禁仍由原 owner 负责。工区与主仓共享 Git 对象，历史 `.planning` 不参与本卡测试。

1. 总控在此版本已实测，短定位成功，513 字符的 ID、5,000 字符的定位符和 20,000 字符摘录分别在索引或定位阶段得到 `lineage_evidence_mismatch`，只走最终纯投影仍得到 `lineage_limit_exceeded`。冻结实际旧输出，再动源码。
2. 让三个字段沿所有现有读取路径传输原值。检查索引、locator 组装、最终 `public_pathless` 的第二次限制以及 `value` 在 locator 结构中的映射。按字段含义区分可公开的摘录与真实本机路径。保留重复 ID、空标识、明显的文件路径、错误的报告/快照绑定和摘要不匹配的原有语义。没有依据时不得把文字里的普通数字推断成可跳转的物理页。
3. 使用 `tests/b35_lineage/fixtures.py` 的合成材料测试长标识与关联关系，使用首尾不同的哨兵检查完整的 20,000 字符及顺序。由公开 ReportCatalog 读取 trace；另用临时报告根按本仓 CLI 既有 fixture 调用 `get-calculation-trace --report-id ... --node-id ...`。单元替身绕过的报告校验须由 CLI 回归覆盖。长样本控制在当前整包传输预算内，避免把其他卡的上限混入。运行 `python -B -m pytest -q tests/b35_lineage` 以及本卡的 CLI 用例。
4. 本仓旧分支包含历史投影测试。新用例使用本卡独占文件，既有目录/报告样本只读。验证后恢复临时报告目录，记录实际回读长度、内容或其 SHA、命令和退出码。

## 独立审查与交接

在隔离测试根验证，不触发实际下载、转录或付费。Windows 命令沿用总控无窗入口 `C:/Temp/s6a/p3-win-private-tree-v2.ps1`。先提交业务改动冻结源码，再请与作者不同的 agent 核对本卡所有功能、边界和遗漏，独立复跑旧版反例、新版公开入口、有效对照与清理。修完发现后用最终源码重新审查受影响的部分。

本仓 `docs/plans/s6-p3-04-rf/review/p3-r04/rf-g04/handoff.md` 及同目录 JSON 收据写明门禁编号、基线与最终源码 SHA、旧/新观察、公开接口与命令、退出码、独审版本与意见、临时根恢复和候选分支。写入本仓 PWF 子项。提交并推送本仓候选分支。交 ROOT 复核和并线。新标准整仓验收时直接引用这些测试与收据。
