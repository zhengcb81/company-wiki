# FF-G02 · 保留完整的候选文档诊断

当公司资料存在多份或按期次找不到时，filing-fetch 应把来源系统给出的业务状态和可公开候选交还调用方。当前第五条之后的候选、一个新排除原因，甚至一条坏记录，都可能让调用方失去整份清单。本卡只负责 FF 对这份可选诊断的读取和公开展示。

## 工作目录与第一步

| 项目 | 约定 |
|---|---|
| Git 主仓 | `C:/Users/郑曾波/Projects/filing-fetch` |
| ROOT 准备的独立工区 | `C:/Temp/s6a/ff-r07` |
| 分支与已发布基线 | `codex/s6-p3-r07-ff-remediation`，`origin/main` 于派发时为 `2a536b13040622f25849148cdef84e042cb545b5` |
| 交接位置 | FF 工区中的 `docs/plans/s6-p3-07-filing-usecase/review/p3-r07/ff-g02/handoff.md` |

进入指定工区，核对分支、HEAD 和未提交路径。阅读[门禁台账的 FF-G02](../p3-runtime-gate-relaxation.md)及[所属 P3-R07 整卡](p3-r07-ff-remediation.md)。先读 `tests/test_ff1_envelope_candidates.py` 里的 `_candidate`、`_operation_with_candidates` 和旧版拒绝断言，从下面的可复现差异写测试。这项读取侧工作可立即开工，独立于 CWP 的 `ensure` 参数默认值和 ET 的 provider 切换。

本卡拥有 `scripts/filing_fetch/domain/operations.py` 中的可选候选读取、`scripts/ff_source_candidate.py` 中的候选投影、对应测试与本卡交接目录。相同的投影供 v2 短请求和历史作业读取使用，先沿现有调用链修复。全局校验、采集协议、定时任务、作业幂等、已并线的 #23 反馈实现及另一条线的三表工作继续由各自负责人处理。Windows 上用 `C:/Temp/s6a/p3-win-private-tree-v2.ps1` 启动 Git 和 Python，保持后台无窗。

## 基线现场与接口结果

总控在上述基线调用实际 `interpret_pathless_operation(..., operation="ensure")`，然后走 `ff_v2_envelope.error_envelope`。输入来自本仓既有离线样例，下面是观测值。

| 同一个 `ambiguous` 上游响应 | 旧版公开结果 | 修复后的期望 |
|---|---|---|
| 5 条正常记录 | `ambiguous`，5 条 | 保持 5 条、原顺序及原字段 |
| 12 条正常记录 | `upstream_error / invalid_producer_schema`，0 条 | `ambiguous`，12 条，逐条对应来源 |
| 2 条，最后一条增加 `future_public_hint`，排除原因为 `new_publication_cycle` | 同一错误，0 条 | `ambiguous`，2 条；新原因可读，无关扩展不改变业务状态 |
| 12 条，最后一条也带上述扩展 | 同一错误，0 条。期望 `ambiguous/12` 的断言退出 1 | `ambiguous`，12 条；后部证据仍可访问 |

来源层的 `operation`、`status`、`request_id`、原有已验来源身份及真实费用由现有协议负责。FF 在候选读取处按所使用字段解释结果，保持公开文档 ID、实际原因和所有合法候选；公开输出按既有无物理路径的 DTO 投影，兼容上游新增信息。单条格式损坏时隔离到该条，留下可由既有诊断读回的序号及类别。诊断不包含原始私值。坏记录、未识别的扩展字段以及新原因各有独立样例，不混成同一种结果。

## 实施与验收

1. 在基线锁定表中四组输入的真实结果。再加一条混合清单，12 条中一条结构损坏，验证其余 11 条可见。保留原 `ambiguous` 或 `not_found`，其中 `ambiguous` 的选择提示仍由既有 envelope 生成。另验无候选、全部损坏、合法旧候选、真正损坏的顶层 operation，以及一条携带路径或合成凭据标记时不会泄露或清空无关项。用不同候选数证明行为不依赖新的固定上限。
2. 从读取到输出只使用一处候选解释规则。核对 `operations.py` 的长度、精确键集与原因枚举，及 `ff_source_candidate.py:projected_error_candidates` 当前遇一坏项即丢整表的行为。保留下游公开投影，复用现有日志/诊断接口。把旧测试中“超过五条拒绝”“未知枚举或增字段拒绝”“一坏全丢”的断言分别替换成新的正反例，并在交接列出映射。实际顶层协议错误、跨身份问题和敏感数据保护仍有负例覆盖。
3. 运行 `python -B -m pytest -q tests/test_ff1_envelope_candidates.py`，覆盖普通 v2 响应及 `ff-job` 既有错误视图。再从隔离目录运行正式命令 `filing-fetch --request-file <request.json> --config <company_wiki.json>`，文件入口为 `python scripts/fetch_filing.py`。把已有 FF 离线测试的 CWP 命令替身配置在临时根，只替代 CWP 子进程，实走 FF 的请求分流、`ensure` 回应解释、异常和 stdout JSON。可用 v2 `reuse_only` 加 `mode=latest_as_of`，省略 `fiscal_year`，按基线提供 `max_bytes`、`timeout_seconds` 和 `max_cost_usd="0"` 三项 `acquisition_limits`。记录确实命中 `ensure`、stdout 中实际业务状态和候选 ID/顺序、退出码、零下载和零费用。正常的歧义结果本来就可以退出 2，应断言业务内容。试验用文件、日志、工区配置和缓存均在独立临时根，试毕恢复现场。
4. 提交实现后，请另一位独立 agent 在冻结源码上自行执行有判别力的正反例及公开入口，审查全部改动、旧测试映射、两种输出、隐私投影和临时目录恢复情况。修完所有发现，复验受影响的场景后再推送本卡候选。ROOT 统一接收及安排并线。

`handoff.md` 和同目录 `handoff.json` 写明 `FF-G02`、基线、源码提交、证据提交、工作树/分支、命令与退出码、预期/实测、独审所验 SHA 和结论、PR 和并线状态。附或相对链接冻结的红例、同输入绿例、独审回执及旧测试映射，供 P3-R07 计入 `runtime_gate_evidence.json`。本卡只签收 FF-G02。全仓脱敏/轮转、其他门禁以及 Windows/Ubuntu 的整卡验收继续按 P3-R07 汇总，已经过独审的相同证据可直接引用。
