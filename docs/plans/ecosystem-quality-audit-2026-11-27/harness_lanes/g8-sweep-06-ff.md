# 整仓清零施工卡 · filing-fetch（FF 剩余 7 条门禁一次性清零 → 8/8）

> 全局执行、分级审查与回执复用统一遵循 [S6 总控规则（SSOT）](../priority-and-dispatch-20261202.md#模块提交与批次发布)，本卡不重复粘贴总规。上游 `ET-G01/G02`（`main@138c394d`）与 `CWP` 多记录已全部并线，本卡无阻塞依赖。

## 派工（1 仓 = 1 卡 = 1 PR）

- **模块与正式分支 / 基线**：`filing-fetch` / `main` / `a365385b8`（`FF-G02` 已并线，`ff_et_process.py:191` 已透传 `provider`；本卡清完即达 **8/8 G8 整仓清零**）
- **独立工区与分支**：`C:/Temp/s6a/sweep-ff`（分支 `codex/g8-sweep-ff`）
- **本卡清零 Gate ID 清单（2 `REMOVE` + 5 `RELAX`）**：
  - **`REMOVE`（免独立审查 Agent）**：
    1. **`FF-G01`** — `scripts/et_v2_contract.py`、`scripts/transcript_tool_transport.py:180-228` (`_verified_open`)：彻底删除 `_verified_open` 额外 `company-wiki open` 子进程与第 2/3 次重算 SHA，直接信任 CWP 已验 `SourceRef`；`et_v2_contract` 去闭集合与 `"fmp"` 硬编码。**回归**：返回 `motley_fool` + 扩展键且调用 CWP `open` 子进程数 `== 0` 即成功。
    2. **`FF-G03`（残余收口）** — `scripts/filing_fetch/domain/filing_request.py`、`scripts/ff_et_process.py:192-194`：按 2026-12-05 一刀切规则删除旧 `authorization` 强校验与 `ff_et_process.py:194` 废弃 `"download_authorized": True` 注入（ET `main@138c394d` 已原生不再要求该字段）。**回归**：无 `authorization` 请求 `motley_fool` 时，发往 ET 的载荷不含 `download_authorized` 且准确透传 `"provider": "motley_fool"`。
  - **`RELAX`（最多 1 轮 P0/P1 独审）**：
    3. **`FF-G04`** — `scripts/filing_fetch/domain/filing_request.py`、`scripts/ff_job_contracts.py`：允许扩展键；开放 ISO 市场码（如 `"JP"`，真需下载但无适配器时才报缺适配器）；`reuse_only` 允许携带 `acquisition_limits`（本地复用不使用即可）；`max_cost_usd` 改 `Decimal` 解析（支持 `"0.005"`）。**回归**：`market="JP"`、`reuse_only`+limits、`"0.005"`、扩展键全通过。
    4. **`FF-G05`** — `scripts/ff_local_source_prepare.py:66`、`scripts/transcript_reuse_selection.py`、`scripts/ff_job_contracts.py`：本地准备 64 候选/128 MiB 上限改为可配置放大；`ff-job get` 历史作业 `source_ref`/`error`/`cost` 从精确键等值改必需子集校验保留扩展键。**回归**：历史作业含扩展 `source_ref`/`cost` 键调用 `ff-job get` 成功。
    5. **`FF-G06`** — `scripts/ff_process_transport.py`、`scripts/ff_et_process.py`：修正超时/启动失败被错归为不可重试 `provider_result_oversized` 的问题（超时归为 `provider_timeout`, `retryable=True`）；大载荷支持可配置上限或文件输出指针。**回归**：模拟 ET 子进程超时返回 `provider_timeout` (`retryable=True`)。
    6. **`FF-G07`** — `scripts/ff_job_store.py:180` (`find_submission`)、`usecases/job_actions.py`、`ff_job_contracts.py`：单份损坏旧 `ffjob-*.json` 隔离跳过告警不瘫痪新作业提交；只读 `find_submission` 改无锁读（依赖原子替换）；免费源（`max_cost_usd==0`）失败后允许直接 `retry`，仅付费源（`>0`）保留未知费用防重派（保 `FF-G09`）。**回归**：含 1 坏旧作业时新提交成功；`$0` 作业失败后 `retry` 成功。
    7. **`FF-G08`** — `scripts/filing_fetch/usecases/resolve.py`、`scripts/ff_refresh_deployment.py:54`：本地多匹配候选返回 `status="ambiguous"` + 候选清单（不报 `upstream_error`）；`universe_origin` 允许配置 `https://` 与受信任内网白名单 origin。**回归**：2 个本地候选映射为 `ambiguous`；受信任 `https://` origin 通过。
- **保留防线（`KEEP`，不可破坏）**：`FF-G09..G11`（付费源 `>0` 未知费用防重派与同幂等键异载荷冲突、凭据泄露扫描与剥除 `FMP_API_KEY` 不传给 CWP、共享截止回收进程树/跨发行人冲突/必填目标参数）。
- **范围防火墙**：只改上述 7 条门禁与对应测试；严禁顺手改动 `P3-07`/`P3-R07` 架构边界或日志框架。

## 实施与验证

1. 同一分支连续改完 7 条，**免切旧版录 RED**，直接写新版正向与 `KEEP` 反例回归（离线零外网、零付费、统一 UTF-8；固定 CWP/ET 检出跑对应公开契约测试）。
2. 开发快检：`python .github/scripts/ci_scope.py test --base main` + `ruff check` + 本卡修改测试文件。
3. 分级审查：`FF-G01/G03` 免独审；对 `FF-G04..G08` 做 **最多 1 轮 P0/P1 独审**（P2/P3 不打回）。
4. 合并前双平台全量（1 次）：在最终冻结分支手动触发 1 次 [`quality.yml`](https://github.com/zhengcb81/filing-fetch/blob/main/.github/workflows/quality.yml) `workflow_dispatch`（Python 3.12 Windows + Ubuntu 全绿），PR 正文贴 Gate 表即合入，**合完不另开文档 PR**。

## PR 即回执

| Gate ID | 裁决 | 改造要点与反例 | 回归测试节点 |
|---|---|---|---|
| `FF-G01, G03` | `REMOVE` | 删 `_verified_open`、重哈希、旧 auth 与 `download_authorized` 注入 | `<pytest 节点>` |
| `FF-G04..G08` | `RELAX` | 逐条填改造要点与反例 | `<pytest 节点>` |
