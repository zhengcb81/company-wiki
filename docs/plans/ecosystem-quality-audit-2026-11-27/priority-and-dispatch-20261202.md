# S6 总控执行顺序与分工 · 2026-12-02

入口为 [task_plan.md](task_plan.md)。本页将 12 月 2 日的用户排序应用到 [Phase 1/2 复审](p3-remediation-spec.md) 和 [187 项运行时门禁台账](p3-runtime-gate-relaxation.md)。按门禁 ID 和冻结源码记账。最新并线结果集中在 [progress.md](progress.md)。

| 顺序 | 责任及结果 | 确认完成的依据 |
| --- | --- | --- |
| 1  清理运行时业务门禁 | 每个 owner 处理本仓 71 项删除、70 项放宽、46 项保留中的所属项。总控负责共用的 G8 证据检查、预算及原作业语义、两条跨仓调用顺序和组合验收。 | 原公开入口在旧版确实误拒或静默漏结果，新版同输入返回正确结果与诊断。保留项有真正危险输入反例。成功、部分返回和确实无法完成在输出中可区分。 |
| 2  修正 Phase 1、2 的八类根因 | 共享工具、全仓测试资产盘点、缺失错误链、脱敏与轮转先由总控及 Codex 内 agent 按 owner 实施。G1–G7 的完整机检由各仓使用同一冻结版本执行。 | 能从入口复原实际错误，Windows 和 Linux 的真实进程、日志与测试执行可核对。已有同版证据直接引用。 |
| 3  合拢原 Phase 3 | 旧口径仍开 StockQA、CWP、StockWiki、IQS、FF 五张架构整卡。业务拒绝行为变更稳定后，各仓补原有拆环、存储职责、安装和 B-01/02/03，ROOT 组合。 | 过去的 7/12 是旧口径。新出口要求十二仓逐项 G1–G8 和原有验收均有实际证据。W12 继续保留原作业与费用坐标。 |

### 现在的位置

```mermaid
flowchart TD
    A["已完成 · 十二仓业务门禁审计（187 条）"]
    A --> B["? 现在 · 第一批业务门禁改造"]
    B --> C["已分发四卡 · SID、IR、MC、ET<br/>第二批六卡可发，IQS 一卡可选"]
    B --> D["总控 · CWP 采集参数误拒<br/>共用证据工具与旧卡接收"]
    C --> E["逐仓接收，再覆盖其余 71 项删除、70 项放宽、46 项保留中的所属项"]
    D --> E
    E --> F["修 Phase 1/2 八类根因<br/>发布共用工具，十二仓复验"]
    F --> G["原 Phase 3 收尾<br/>StockQA、CWP、StockWiki、IQS、FF"]
    G --> H["十二仓新标准通过，跨仓公开入口联调通过"]
```

原 Phase 3 在 12 月 1 日按原标准已通过 7/12 仓。新标准下，整仓完成数从独审及发布凭证另计。外包按单项或有名子项交付，整仓按最终同版证据计数。业务台账之外的工程校验问题归其工具 owner。

### 哪些可以并行

- 已交付工程包即时接收。owner 先核对是否已在主线，缺陷由接收方在独立工区修复。精确版本已绿、已独审的改动及时并线。按实际发布进度登记，单项提交不给整张整改卡计作完成。
- 公共工具 P3-00 及跨仓切换由总控持有。资格链先由 StockQA、StockWiki 容纳既有调用，IQS 再停止生成委托，Dashboard 随后切换。采集链先由 ET 和 CWP 接受新旧调用，再由 FF 透传 provider 并移除重复处理，SID 只通过自身公开端口提供发现结果。每一次切换保留公开协议、已付作业、原文及必要预算。
- **四个可独立实施的门禁切片**只消费已经冻结的业务输入输出示例，旧版 RED、改造、公开入口 GREEN 和独审可在本仓完成并交 ROOT。P3-00 v2 的冻结是各仓整卡采纳公共开发工具和最终 G1–G8 机检的前置。首批四个外派包已于 12 月 2 日由用户分发。第二批六张可立即发，一张可进 IQS 现有 harness 队尾。总控同时持有 CWP-G13 的采集请求兼容修复；这项改动只在 CWP 内实施，FF 的消费者切换仍按上行依赖顺序。在公共工具冻结后进行整卡工具迁移和统一验收。slice 的测试与交接在本卡内只做一次，整卡通过链接复用；总控或另一个 harness 不再在相同目录实施同一门禁。
- 导致多仓连续误拒的预算预留、未知费用恢复、作业、身份及来源协议、脱敏轮转及 Windows 原生进程夹具，均留在 Codex 内。总控负责先后及独立审查，每仓只改本仓。

### 原 Phase 3 的五张未结整卡

| 仓 | 已有实物 | 原整卡还要验证什么 |
| --- | --- | --- |
| StockQA | 原作业三阶段数据已并入本仓账本；安装包及失败回执经独立复验 | 剩余外部作业的读写职责、存储边界、上层隔离与安装复验 |
| company-wiki | 目录身份索引与真实公开读取已并线 | 合成本仓读取结果账本，清理延迟依赖，在最终安装版本跑公开读取与恢复 |
| StockWiki | Wiki 重生成已合入本地 master，安装后从空目录实际调用成功 | 通用保存函数仍可能在协议验证前写入。修正责任归属后复验错误输入、原作业恢复及存储隔离 |
| invest-quick-scan | 命令账本已合入 master | 收拢请求入口，验证事务结束后无法继续写入，安装后复验同一任务的恢复 |
| filing-fetch | 已收结果的原作业恢复和外部回馈发布已合入 main | 对剩余入口和根包做边界扫描，从最终安装包复验发现、取得、入库及原作业恢复 |

十二仓补验以公开版本和逐项证据计数。四张外包卡完成后先合入各自仓库，再看有哪些已有反例与本次基线可以复用。下一次估算以实际签收门禁数、完成整仓数和剩余跨仓依赖为依据。

### 已分发的施工卡（12 月 2 日）

| 模块和门禁 | 工作目录 | 独立交付 |
| --- | --- | --- |
| [SID-G07 · 公告标题与财报期次](harness_lanes/g8-sid-report-period.md) | `C:/Temp/s6a/sid-r09` | P3-R09 下的单项源码、公开入口正反例、独审和本仓交接 |
| [IR-G02 · 行业报告完整展示已有证据](harness_lanes/g8-ir-report-completeness.md) | `C:/Temp/s6a/ir-r11` | P3-R11 下的单项源码、公开入口正反例、独审和本仓交接 |
| [MC-G01 · 转录模型与计算类型透传](harness_lanes/g8-mc-engine-options.md) | `C:/Temp/s6a/mc-r12` | P3-R12 下的单项源码、公开入口正反例、独审和本仓交接 |
| [ET-G05 · 短电话会与归档期次](harness_lanes/g8-et-short-transcripts.md) | `C:/Temp/s6a/et-r08` | P3-R08 下的单项源码、公开入口正反例、独审和本仓交接 |

上述四个短路径工作树已从各自实际发布引用创建。MeetingConverter 的发布线为 `master`，StockInfoDLSimple 为 `v2-clean-rewrite`。施工中不写同伴仓、总控文档或生产数据。合成人使用源 SHA 和发布 SHA 分别记账，必要时补测受合并影响的边界。

### 第二批可分发的门禁卡

已核对各仓正式源码、当前误拒和这批计划写入的文件。每个工区只交给一个 harness。StockWiki、Audit 使用本地发布分支，其余使用各自真实远端分支。第二批的“可发”代表可开工，作者交付和发布状态分别登记。第一批仍由原四个 harness 持有。

| 单项 | 卡片 | 独立工区 | 调度 |
| --- | --- | --- | --- |
| RF-G04 | [RF 计算溯源原文](harness_lanes/g8-rf-lineage-text.md) | `C:/Temp/s6a/rf-r04` | 可发 |
| RFA-G05 | [Audit 长、深证据定位](harness_lanes/g8-audit-evidence-pointer.md) | `C:/Temp/s6a/rfa-r10` | 可发 |
| DASH-G04 | [Dashboard 能力误报](harness_lanes/g8-dashboard-capabilities.md) | `C:/Temp/s6a/dash-r05` | 可发 |
| FF-G02 | [FF 候选文档不再整批丢失](harness_lanes/g8-ff-candidate-diagnostics.md) | `C:/Temp/s6a/ff-r07` | 可发 |
| SW-G12（品质标记子项） | [StockWiki 兼容新来源标记](harness_lanes/g8-stockwiki-quality-flags.md) | `C:/Temp/s6a/sw-r03` | 可发 |
| SQA-G13（语言子项） | [StockQA 检索语言](harness_lanes/g8-stockqa-search-locale.md) | `C:/Temp/s6a/qa-r01` | 可发 |
| IQS-G05（已注册透镜子项） | [IQS 自定义题库透镜](harness_lanes/g8-iqs-lens-routing.md) | `C:/Temp/s6a/iq-r06` | 可选，原 IQS harness 有空时 |

StockWiki 与 StockQA 的卡分别只覆盖新来源品质标记与检索语言。IQS 卡只覆盖已注册投资透镜的选择，默认 48 个模块没有此类透镜，优先留给原 IQS harness 的空档。FF 的候选诊断独立于 ET provider 迁移及 CWP 缺省预算；FF 稀疏预算透传要等 CWP 正式 release，电话会 provider 切换要等 ET 公共协议。
