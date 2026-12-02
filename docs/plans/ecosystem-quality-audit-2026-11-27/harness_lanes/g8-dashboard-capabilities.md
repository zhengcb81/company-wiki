# DASH-G04 · Dashboard 正确展示上游已具备的能力

## 工作目录与第一步

在 `C:/Temp/s6a/dash-r05` 工作，分支 `codex/s6-p3-r05-dashboard-remediation`，冻结起点 investment-dashboard origin/main `c7a4fafe52ae533780294618c37d5622c471699b`。先核对本工区 HEAD 和未提交路径，读[原仓整卡](p3-r05-dashboard-remediation.md)及[运行时台账](../p3-runtime-gate-relaxation.md)中 DASH-G04。此卡可以在已冻结的输入输出上先开工，总控使用[调度表](../priority-and-dispatch-20261202.md)汇总最终整卡证据。

## 实施与验收

只改 Dashboard 的 `backend/dashboard/application/use_cases/capabilities.py` 中 **Snapshot 能力元数据**的读取和投影，新增 `tests/integration/test_capability_metadata_extent.py`。现有 `tests/integration/test_owner_capabilities.py` 的合成 owner 和公开服务可复用。此卡使用应用内 TestClient，既有服务和正式端口继续由原 owner 管理。

1. 对同一来源 owner，用 `create_service` 和实际 `listDocuments` 完成一次成功探测，再读 capabilities。总控已复现，2 项能力返回 available/2，40 项合法能力或一个 1,000 字符原因均错误返回 incompatible/0。原有 Snapshot wire schema 对后两项均通过，可用作定位对照。
2. 完整保留已发布 Snapshot 的能力和原因元数据，使内容长度和数组条数不再把健康 owner 判错。仍需识别真正无效的字段类型、错误 owner、还未探测或确实不可用状态。索引只保留原有公开元数据，避免把原文、owner 私有载荷或凭据纳入快照。保持深拷贝隔离和 `last_company_probe_only` 语义。
3. 经 TestClient 的 `GET /api/v1/capabilities` 验证，需先经已有公开读取操作触发合成 owner，而非直接填内部状态。断言第 40 项、原因尾部、能力可用、禁止公开的哨兵不出现。保留类型错误和错 owner 的反例、探测失败与尚未探测的区别。重复读取不得启动新的 owner 作业。运行 `python -B -m pytest -q tests/integration/test_capability_metadata_extent.py tests/integration/test_owner_capabilities.py tests/integration/test_http_operation_capabilities.py`，临时目录须复原。
4. HTTP 参数契约、IQS 链接版本、状态页前端、收费作业、其他模块均不在此卡。优先交 Dashboard 现有 harness，文件范围与根目录主工区隔离。

## 独立审查与交接

在隔离测试根验证，不触发实际下载、转录或付费。Windows 命令沿用总控无窗入口 `C:/Temp/s6a/p3-win-private-tree-v2.ps1`。先提交业务改动冻结源码，再请与作者不同的 agent 核对本卡所有功能、边界和遗漏，独立复跑旧版反例、新版公开入口、有效对照与清理。修完发现后用最终源码重新审查受影响的部分。

本仓 `docs/plans/s6-p3-05-dashboard/review/p3-r05/dash-g04/handoff.md` 及同目录 JSON 收据写明门禁编号、基线与最终源码 SHA、旧/新观察、公开接口与命令、退出码、独审版本与意见、临时根恢复和候选分支。写入本仓 PWF 子项。提交并推送本仓候选分支。交 ROOT 复核和并线。新标准整仓验收时直接引用这些测试与收据。
