# Branch D Progress Log

## 2026-12-12 — Stage D0 启动
- 完成 12 仓只读门禁全检并获用户批准（方案 1：Wave D1 → Wave D2 → Wave D3）。
- 建立 Branch D 独立 PWF 计划包（`task_plan.md`、`findings.md`、`progress.md`）。
- 清理完毕旧 Branch C1 worktree `C:\Temp\s6a\branch-c1-gates`。
- 立即进入 **Wave D1（7 仓拆除 `anti_trick_gate_spec --no-slack` 与重型 CI 仪式）**。

## 2026-12-12 — Wave D1 完成并暂停检查点（7/7 仓独审 `ACCEPTED` 并合入）
全部 7 仓拆除 `anti_trick_gate_spec --no-slack` / `ratchet_baseline.json` / `ci_contract.json` 跨仓 SHA 锁死 / 复杂度棘轮 / 14 天 CHANGELOG 报错 / 过重分片与重复静态检查，统一收敛为 `ruff + mypy + pytest + secret/redaction 扫描`（4 条安全底线 100% 保留）。独立对抗审计累计拦截并修复 9 个真实 P0/P1（含 Python 3.13 缺 `setuptools>=77`、缺 `coverage==7.12.0`、`8766` 端口并发冲突、`dist` 复用、`master` 触发分支、`detect-secrets==1.5.0` 扫描范围、`.mypy_cache/` 污染与 Windows 长路径 `owned_scratch` 清理），7 仓全部 0 P0 / 0 P1 达标。

| 仓库 | 分支 | 合入 SHA | 净改动（行） | 远端推送 | 独审结论 |
|---|---|---|---|---|---|
| `company-wiki` | `master` | `9a9963afd` | +307 / -3,139 | 已推 `origin/master` | R1 `ACCEPTED` |
| `revenue-forecast` | `main` | `3910ce8a` | +160 / -2,625 | 已推 `origin/main` | R2 `ACCEPTED` |
| `invest-quick-scan` | `master` | `3e0afd9` | +222 / -2,031 | 已推 `origin/master` | R2 `ACCEPTED` |
| `revenue-forecast-audit` | `main` | `218fb83e` | +364 / -1,916 | local-only | R3 `ACCEPTED` |
| `StockWiki` | `master` | `1d0a3fc` | +283 / -1,637 | local-only | R2 `ACCEPTED` |
| `StockQAbyLLM` | `master` | `da22344` | +154 / -1,042 | 已推 `origin/master` | R2 `ACCEPTED` |
| `investment-dashboard` | `main` | `60d64e9` | +83 / -706 | 已推 `origin/main` | R2 `ACCEPTED` |

- **合计清理**：**约 13,096 行**冗余棘轮/仪式代码（净减 **11,523 行**）。
- **清理完毕**：全部 7 个临时 worktree（`C:\Temp\d1\*`）与临时分支已移除。
- **下一步（恢复后立即执行）**：**Wave D2**（4 仓下载与后台采集 5–10× 提速：`StockInfoDLSimple` + `dayu-agent` + `filing-fetch` + `company-wiki` 残余下载卡点）。

## 2026-12-13 — Wave D2 完成（4/4 仓独审 `ACCEPTED` 并合入生效 + 实盘提速验证）
全部 4 仓均通过独立只读对抗审计（R2 全量 0 P0 / 0 P1），4 条安全底线 100% 保留，临时 worktree `C:\Temp\d2\*` 已彻底清理：

| 仓库 | 分支 | 合入 SHA | 改动行数 | 同步状态 | 独审 | 核心收益 |
|---|---|---|---|---|---|---|
| `dayu-agent` | `main` | `8304db2` | +563 / -56 | 本地仓 | R2 `ACCEPTED` | SEC 429/503 冷却 600s→≤30s 有界退避（保并发间隔）；CN/HK 发现默认 0 `HEAD` |
| `filing-fetch` | `main` | `15aad44` | +849 / -196 | 已推 `origin/main` | R2 `ACCEPTED` | Windows 子进程直启提速 2.34×（零弹窗/零泄漏）、看门狗 600s→≥1800s、去导入全仓哈希、超窗跳过不毒 watermark、免费本地批量阅读 |
| `company-wiki` | `master` | `3710b2c7d` | +1,822 / -167 | 已推 `origin/master` | R2 `ACCEPTED` | 未 pin `exact`/`latest_as_of` 不受无关旧文件噪声阻断、默认下载上限 16→100 MiB、历史恢复 16→100 MB、补齐实时读 `publication_date_unknown`（修复未断言 sidecar `metadata_json` P0） |
| `StockInfoDLSimple` | `v2-clean-rewrite` | `2dc55a4` | +1,660 / -401 | 已推 `origin/v2-clean-rewrite` | R2 `ACCEPTED` | 静态版本号、健康 CLI 零热路径 `fsync`/收件箱、O(1) 日志轮转、尊重 `discovery_since_date`、隔离作用域 `orgId` 缓存、去多余空窗 POST、HTTP 瞬断短重试 |

- **实盘提速实测（`CN 000002`，3 报表品类完整增量发现）**：
  - Wave D2 前：`11.3s` 墙钟（adapter `8.63s`），**`79,809` 字节**；
  - Wave D2 后（缓存命中）：**`5.8s`** 墙钟（adapter **`3.75s`，提速 2.3×**），仅 **`495` 字节（流量减少 161×）**；叠加 `filing-fetch` Windows 子进程 2.34× 提速，后台 214 家补抓整体大幅提速。
- **后台 400 天全池补抓实时进度**：Windows 计划任务 `\FilingFetch-ScheduledRefresh-Pilot` 持续静默后台运行中，已扫至 **115/214 家**、发现 **451 份**历史财报候选（`$0.00`）。
- **立即进入 Wave D3**：9 仓（8 核心研究/看板/阅读仓 + `earnings-transcripts`）拆仪式、解版本锁、去微上限。
