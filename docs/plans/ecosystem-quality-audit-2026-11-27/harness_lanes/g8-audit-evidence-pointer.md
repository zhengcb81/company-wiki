# RFA-G05 · 恢复长和深的审计证据定位

## 工作目录与第一步

在 `C:/Temp/s6a/rfa-r10` 工作，分支 `codex/s6-p3-r10-audit-remediation`，冻结起点 revenue-forecast-audit 本地 main `7c37e5f0f8ac71996f5ace0b136d7be683349082`。先核对本工区 HEAD 和未提交路径，读[原仓整卡](p3-r10-audit-remediation.md)及[运行时台账](../p3-runtime-gate-relaxation.md)中 RFA-G05。此卡可以在已冻结的输入输出上先开工，总控使用[调度表](../priority-and-dispatch-20261202.md)汇总最终整卡证据。

## 实施与验收

工作只涉及 `skills/revenue-forecast-audit/scripts/rf_audit/review/audit_contracts.py` 的 JSON 指针及新测试 `tests/test_s6_evidence_pointer.py`。已有证据读取器、状态汇合模块和 CLI 是验收入口。文件预算、文件权限或根目录、来源身份、RF 项目及全局技能副本不在本卡。

1. 使用 `tests/test_w04_status_provenance.py` 中的原结构，令末端值为同一 `document_id/source_id`。总控已通过公开 `document_status_join.join_status_index` 验证，短路径返回 `verified`，指向同一数据的一段 6,000 字符键、150 层短键各返回 `invalid`。保存旧三例的实际结果。
2. 从迭代式 RFC 6901 解析中移除固定长度和深度拒绝。继续区分无效语法与成员缺失，支持空根、~0/~1 转义、数组索引和数字形对象键。很大的合法十进制数组索引在越界时仍返回稳定的 missing，无需把巨串强转成 Python 整数。无匹配来源仍保留来源不一致诊断。
3. 按原公开汇合方式读取长、深、转义和普通坐标，逐项断言实读同一原值，并固定坏转义、数组越界、前导零、错误 source_id 的反例。从临时工作目录再用 `skills/revenue-forecast-audit/scripts/document_status_join.py join --input ... --out-root ... --execution-root ...` 读取真实的本地 fixture 文件，核对输出中的 verified 与原坐标。运行 `python -B -m pytest -q tests/test_s6_evidence_pointer.py tests/test_w04_status_provenance.py`。使用合成数据，恢复测试根。
4. 此仓未配置远端。冻结本地候选和独审收据交总控在本地 main 接收，按本仓可用平台报告实测情况。

## 独立审查与交接

在隔离测试根验证，不触发实际下载、转录或付费。Windows 命令沿用总控无窗入口 `C:/Temp/s6a/p3-win-private-tree-v2.ps1`。先提交业务改动冻结源码，再请与作者不同的 agent 核对本卡所有功能、边界和遗漏，独立复跑旧版反例、新版公开入口、有效对照与清理。修完发现后用最终源码重新审查受影响的部分。

本仓 `docs/plans/s6-p3-10-audit/review/p3-r10/rfa-g05/handoff.md` 及同目录 JSON 收据写明门禁编号、基线与最终源码 SHA、旧/新观察、公开接口与命令、退出码、独审版本与意见、临时根恢复和候选分支。写入本仓 PWF 子项。提交可复验的本地分支和准确 SHA。交 ROOT 复核和并线。新标准整仓验收时直接引用这些测试与收据。
