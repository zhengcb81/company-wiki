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
