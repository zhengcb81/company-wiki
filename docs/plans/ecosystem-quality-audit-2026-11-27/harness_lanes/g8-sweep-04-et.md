# 整仓清零施工卡 · earnings-transcripts（ET 剩余 3 条门禁一次性清零 → 6/6）

> 全局执行、分级审查与回执复用统一遵循 [S6 总控规则（SSOT）](../priority-and-dispatch-20261202.md#模块提交与批次发布)，本卡不重复粘贴总规。

## 派工（1 仓 = 1 卡 = 1 PR）

- **模块与正式分支 / 基线**：`earnings-transcripts` / `main` / `0a2debc32`（`ET-G01, G02, G05` 已并线，本卡清完即达 **6/6 G8 整仓清零**）
- **独立工区与分支**：`C:/Temp/s6a/sweep-et`（分支 `codex/g8-sweep-et`）
- **本卡清零 Gate ID 清单（全部 3 条为单仓 `RELAX`，零跨仓写依赖）**：
  1. **`ET-G03`（RELAX · 宽容请求校验与开放全球 FMP）** — `contracts/transcript_preflight.py`、`transcript_provider_settings.py`、`providers/transcript_fool.py`：
     - 现行问题：闭集合拒扩展键、`request_id > 128` 拒、费用正则限 2 位小数、`as_of_date` 拒紧凑/带时间日期、exchange 白名单 `{auto,nasdaq,nyse}` 连根本不用 exchange 的 FMP 全球股票（HK/LSE/TSX/OTC）也拦截。
     - 治本改造：改必需子集校验；取消 128 字符限；费用改 `Decimal` 解析；日期支持 ISO 前缀归一化；exchange 仅作 `motley_fool` URL 提示，永不阻断 `fmp`。
     - 回归：FMP 请求 `0700.HK`/`hkex`/`0.005`/200 字符 `request_id`/扩展键全部预检通过。
  2. **`ET-G04`（RELAX · FMP 带时间日期 / 同域重定向 / 多版本择优）** — `providers/transcript_fmp.py`、`providers/transcript_api.py`：
     - 现行问题：FMP 返回 `"2025-05-01 17:00:00"` 触发 `_ProvenanceRejected`；同域 301/参数重排被拒；同季含初版+更正版 2 份即抛 `ambiguous`（注意与已发布的 `fmp_record_selection` 显式选定保持兼容）。
     - 治本改造：解析 `raw_date[:10]` 并保留原串；重定向仅校验 SSRF 域名白名单（保 `ET-G07`）；未显式指定 record key 且为同主体同季的等价/修订多版本时确定性择最新/最完整并在诊断附备选清单（真不同证券/真歧义仍如实报告）。
     - 回归：模拟 FMP 带时间日期 `"2025-05-01 17:00:00"` + 同域 301 + 同主体修订 2 版本成功返回最新稿。
  3. **`ET-G06`（RELAX · 细粒度锁取代全局单锁 `.instance.lock`）** — `storage/lock.py`、`runtime/transcript_batch_execution.py`、`cli/translate_cli.py`：
     - 现行问题：根目录单一非阻塞 `.instance.lock`（0 等待），抓 AAPL 时同时抓 NVDA 直接退出码 2。
     - 治本改造：锁粒度细化到 `(provider, ticker, period)`（或具体目标文件）并支持短退避等待与 OS 内核锁/死 PID 清理。
     - 回归：持 `AAPL` 锁期间并发抓取 `NVDA` 立即成功（同键并发仍受保护）。
- **保留防线（`KEEP`，不可破坏）**：`ET-G07..G11`（HTTPS 主机白名单防 SSRF、已配置费用/请求/字节/超时预算、FMP 密钥泄露扫描、不可变原件防覆盖与身份冲突、显式 `as_of_date` 截止）。
- **范围防火墙**：只改上述 3 条门禁与对应测试；严禁顺手夹带 `P3-R08` 静态扫描/日志重构。

## 实施与验证

1. 同一分支连续改完 3 条，**免切旧版录 RED**，直接写新版正向与 `KEEP` 反例回归（离线零外网、零付费、统一 UTF-8）。
2. 开发快检：`python .github/scripts/ci_scope.py test --base main` + `ruff check` + 本卡修改测试文件。
3. 分级审查：3 条均为单仓 `RELAX`，完成改写后做 **最多 1 轮 P0/P1 独审**（P2/P3 不打回）。
4. 合并前双平台全量（1 次）：在最终冻结分支跑 1 次 [`ci.yml`](https://github.com/zhengcb81/earnings-transcripts/blob/main/.github/workflows/ci.yml) `workflow_dispatch`（Python 3.12 Windows + Ubuntu 全绿），PR 正文贴 Gate 表即合入，**合完不另开文档 PR**。

## PR 即回执

| Gate ID | 裁决 | 改造要点与反例 | 回归测试节点 |
|---|---|---|---|
| `ET-G03` | `RELAX` | 宽容校验/Decimal/ISO日期/exchange 不阻 FMP | `<pytest 节点>` |
| `ET-G04` | `RELAX` | FMP 带时间日期/同域 301/同主体修订择优 | `<pytest 节点>` |
| `ET-G06` | `RELAX` | 细粒度 `(provider,ticker,period)` 锁+退避 | `<pytest 节点>` |
