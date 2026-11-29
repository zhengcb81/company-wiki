# 当前交接

**总控恢复入口。** 先核对下列已发布版本和 [S6 最新进度](../ecosystem-quality-audit-2026-11-27/progress.md)。两张已派发卡保留独立写入范围。先查 StockQA 71706ed 的双平台 CI，接续 CWP 迁移与运行端口的同版测试、IQS 下一组候选与 StockQA 公开收据的跨仓接线、FF 本地 74f3aae 的安装复验。

S6 Phase 2 的 12 仓已并线并复查失败冷读。Phase 3 已验收七张整卡，Dashboard 已整卡并入远端 main c7a4faf。RF P3-04 已推远端 main，PWF 提交 f7bf8b62。ET、IR、MeetingConverter 已推各自远端主线，StockInfoDLSimple 已推实际发布线，Audit 已快进无远端的本地主线。CWP 防重复模型请求、RF 安装与作业、Dashboard 反馈账本、IQS 离线时间规则切片已按精确双平台通过的源码并线。StockWiki 的评估仓储、观察快照及故障冷读已独审并快进本地 master。最新公开评估只读提交为 5e56325，身份桥重叠的原稿与补丁均已可恢复，其他工作区状态保持。[身份历史交接](../ecosystem-quality-audit-2026-11-27/review/stockwiki-identity-history-handoff-20261129.md)。CWP 反馈账本和标准化回放的已验收合并版本为 d2cc61d4。剩余五张整卡按上述暂停点待续。FF 调度和电话会进程归属改造已通过同版七项 CI，远端 main 为 198dfa5。继续旧目录兼容入口和剩余打包分层。StockQA master 已推 881b466，旧账本读写按原付费回执在双平台和独立冷读中验真。研究与预算、原始账本独立复验 90 项通过。PR #13 修复移动 owner 后旧测试接线，精确候选 71706ed 定向 12 项过，正式双平台在跑。IQS 的原收据已在本仓公开端口做冷读复验。CWP 活目录读快照已过同版 27 项和跨仓组合，推送 master 5f6e88092。原库、原件和已提交 WAL 字节保持。迁移与批处理运行端口继续。StockWiki 的 C06、成员事务、发行人只读及身份收据已并线本地 master aa82b0f，生产零环，原有 9 处在途跟踪文件字节一致。IQS 查询、执行、实验已通过四组 Windows、整套 Ubuntu 和原覆盖聚合，推送 master 97b3e81。已解决 15 分钟超时以及测试过早释放原运行进程的问题，原测试范围保持。Phase 4、Phase 5 待办，W12 保持原作业。以[最新精确证据](../ecosystem-quality-audit-2026-11-27/progress.md#2026-11-29phase-3-逐仓收口)和[并行卡的接口与边界](../ecosystem-quality-audit-2026-11-27/task_plan.md#phase-3-可独立派发项)为执行入口。

**F4 已验收，S6 Phase 3 总控停在本轮并线后，W12 停在原检查点。** StockWiki 的 Phase 2 失败回放曾发布为 `615dcc5110a14d1fe1699e35ef8fa6769ecec651`。其他 S6 阶段按总计划执行。原入口、双平台、独审和无窗隔离证据见 S6 台账。正式 T3 绑定另行验收。原 W12 `/8` 作业身份和未知费用依原回执保留。 [F4 运行回执](../feedback-loop-2026-11-17/f4-closeout-20261126.md) · [W12 检查点](review/w12-wuxi-resume-20261120/README.md#w04-正式请求与原作业查证)。

2026-11-26 历史部署检查点。先读 [当前状态](CURRENT_STATUS.md) 和 [F4 正式部署](../feedback-loop-2026-11-17/deployment-acceptance-20261126.md)。共享恢复及本轮 33 份分诊回执已从原任务验证。当时剩两个私有 CI 和 RF 两个 SYSTEM 任务的证据，后续回执见本页顶部及 F4 收尾。业务目标仍停在 W12。 [F4 运行回执](../feedback-loop-2026-11-17/f4-closeout-20261126.md)

2026-11-20 历史检查点。W12 正式执行、四路独审和专家归因已封存。Audit W03 和 FF W06 已接收。RF W01、W02 源码 `cbb523a` 已独审推主线，后续 `7d682a6` 更新本仓计划。CWP `/8` 首个正式请求超时，原作业查证可读，费用保留未知且不重发。新版正式摘要、缓存和 RF 实际采用待复验。Akebia 合同原件和两份同行已走 RF 草案对照，按原截止日准备新尝试。 [W12 整改接收](review/w12-wuxi-resume-20261120/README.md#w12-整改接收) · [正式请求与反馈](review/w12-wuxi-resume-20261120/README.md#w04-正式请求与原作业查证)

2026-11-18。当前业务入口为 [业务主线](task_plan.md)。ET、SID、IR 已发布本仓实现并经 ROOT 组合签收。F4 的 CWP/FF 和 RF/Audit 真实宿主闭环与强杀恢复均已通过。其余 owner 按分工接续，下一家公司及 RF 采用仍走 W12。[CWP/FF 验收](../feedback-loop-2026-11-17/f4-acceptance.md) · [RF/Audit 验收](../feedback-loop-2026-11-17/f4-rf-audit-acceptance.md) · [F2 路线](../feedback-loop-2026-11-17/f2-roadmap.md) · [逐仓交接](../module-boundaries-2026-11-11/owner_plans.md)。

1. CWP 的浏览请求隔离、目录投影和 PDF 解析端口已在主线发布为 `12e65fe7d`。定向回归、独审和远端验收状态见 [浏览边界验收](../module-boundaries-2026-11-11/review/cwp-browse-owners-20261116.md)。上一节点的共享读取预算随父链进入该版本，原收据保留在 [CN 读取预算](../module-boundaries-2026-11-11/review/cwp-cn-issuer-read-budget-20261115.md)。
2. M3 的正式 T3、RF 历史周测和精确版本已验收并发布，按 [M3 收口](../module-boundaries-2026-11-11/review/m3-formal-t3-20261116.md) 查收。
3. F3a 与本轮 P1/P2 试点均已通过。总控重启取回原 Codex 与 FF 作业，半年报和投资者关系各正式生成一次并零新增请求恢复，RF 采用新版两条证据完成正式组合。 [宿主验收](../feedback-loop-2026-11-17/f3a-host-acceptance.md) · [业务验收](../feedback-loop-2026-11-17/f3b-live-acceptance.md)

R4 统一预扣已迁回执行阶段。已有覆盖缺口时，选材末尾复用已准备的观察并保留部分状态。从正式入口回放冻结半年报，12/12 和选材 SHA 一致，工作账户使用 10,753,620 / 16,000,000。见 [来源会话与覆盖回放](review/r4-source-session-20261114.md)。[T4 与 SEM 验收](review/t4-sem-20261114.md) 已独审通过。

历史 `/5` 来源卡和 RF 结果保留[原验收](review/phase-c-h1-formal-20261114.md)。F3c 修复已复验，`/7` 当前的 `1.4.0` 评估处理业务范围，自动精选独立处理背景占位。下一家公司沿 W12 和本计划执行，记录实际生成版本、缓存、RF 采用和检查点。不要以局部保存响应回放替代整家公司的正式流程证据。 [范围和精选验收](../feedback-loop-2026-11-17/f3c-saved-response-acceptance.md)

## 已发布的前一子节点（历史快照）

截至 2026-11-11 08:25 UTC，先读 `CURRENT_STATUS.md/json`，再按 `task_plan.md` 执行。当前子节点“SourceCatalog 流式读取 + parser owner 接线”已完成、独立审查通过、提交并推送：源码提交 `54f8b470c36a7dd932bfe4ac6ba52ba4edbf01ca`。其后有 PWF-only 收尾提交及状态更正提交，均未改生产代码。工作区跟踪文件干净；其他历史未跟踪产物未纳入本次提交，也未清理。

## 已完成节点

- pathless source-processing descriptor、公开流式读取端口、单一 caller-owned 读取预算、事务式 parser sink 与 parser-owner port 已接入 processed-document endpoint。
- endpoint 不访问 source catalog 私有状态、SQLite、`SourceManifest` 或物理原件路径。失败候选不提交；临时 staging cleanup 失败会保留主错误并留下诊断。
- 定向组合 205 passed/1 skipped；宿主 fast-gate 277/277（59.18 秒）；push hook 固定 smoke 18/18（3.78 秒）；Ruff、mypy 通过。独立审查最终 PASS。详见 `review/p3-public-stream-parser-20261111/README.md`。
- 本次 PWF 状态更正推送后核对 `master` 与 `origin/master` 一致。远端完整 CI 未核验，不应把本地 fast-gate 说成远端完整 CI。

## 前一节点的剩余责任（由新路线图归并）

P3与全局模块边界仍OPEN。旧stream/canonical候选如命中新矩阵的具体缺口，才由对应owner对当前main复现并纳入；其余保留为历史工区核销，不替代或扩展本次有限架构退出标准。R4工作量、T4/SEM、新版真实摘要、真实缓存恢复、RF实际采用与固定公司循环继续沿父计划。

## 交接约束

各 owner 只改自己的实现与状态；跨层只走公开接口。保留原始文件。测试记录中的旧“下一步/待提交”段落是当时的历史快照，当前状态只以本节及 `CURRENT_STATUS.md/json` 为准。

## 2026-11-10 发布历史（后续状态见上文）

源码28e18043ccad06495a0843760ea46c79e0d2222c已推master，CI42914407976于2026-11-10 22:31:23 UTC成功。首轮729a78764的2个身份用例失败和修复过程保留在当前replay报告。R4工作量分诊已经完成，下一步直接使用r4-work-profile.json核对统一预扣与下层计费重叠。

## 2026-11-11 SourceCatalog boundary pre-publication snapshot (historical)

At this checkpoint the SourceCatalog owner-port/static-boundary milestone was locally green but not yet published; it was later pushed at `e7fc2238c177b39dcc91d901a9ac3ac91263830a`. Its then-planned stream/parser node is now completed at the commit recorded at the top of this handoff. Whole-project decoupling remains OPEN.

## 2026-11-11 Commit-hook failure repaired by owner contract

- The first commit-hook run correctly stopped publication. Ruff and mypy found that the PDF version-identity refactor had removed two sibling module aliases while `_pdf_versions()` still read constants through those names; the existing PDF cache-identity regression reproduced the `NameError` (RED).
- Replaced those references with explicit public constants from the owning modules and exported `PDF_PROSE_LAYOUT_FEATURE_VERSION` from `narrative_evidence.__all__`. The same cache-identity regression plus the source_catalog boundary contract pass 7/7; assertion-owner port and cache-identity targeted checks pass 2/2; targeted Ruff passes.
- Ruff also found one unused local in the new assertion owner-port test; removed it. No hook was bypassed. The full commit hooks have not yet been rerun after these repairs.

## 2026-11-11 SourceCatalog boundary milestone local commit snapshot (historical)

SourceCatalog owner ports, package-wide static sibling-boundary contract, fast-CI registration, hook fixes, and corresponding tests were committed locally as `e5dd29b1f` before a later documentation/publication update moved the published mainline to `e7fc2238c177b39dcc91d901a9ac3ac91263830a`. Commit hooks passed Ruff, mypy runtime-source checks, and config doctor. This was the point-in-time status only; the stream/parser implementation is now published as recorded above.

## 2026-11-11 P3 published

The SourceCatalog owner-port and static module-boundary milestone was pushed to `origin/master` at `e7fc2238c177b39dcc91d901a9ac3ac91263830a`. The push fast gate passed its fixed 18-case smoke in 3.88 seconds. The local commit hooks passed Ruff, mypy runtime-source checks, and config doctor. Exact-head remote CI was not verified at that checkpoint. The planned stream/parser node was subsequently implemented and is recorded at the top of this handoff.
