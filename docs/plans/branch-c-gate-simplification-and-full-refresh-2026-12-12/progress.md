# Branch C Progress Log

## 2026-12-12 — Stage C0 启动
- 建立 Branch C 独立 PWF 计划包（`task_plan.md`、`findings.md`、`progress.md`）并登记至 Master PWF。
- 完成 38 项 `blocked` 门禁盘点及 214 池 + `StockWiki` 公司宇宙核对。
- 下一步：进入 **Stage C1**（隔离 worktree 实施 #1/#2/#3/#5/#6/#7 + 预算逻辑简化 → 独审 + CI 绿证 → 合并 `company-wiki@master`）。

## 2026-12-12 — C1 合并 / C2 / C3 启动
- **C1（PR #70，`68bae3155`）已合并**：精确下载不再被本地扫描超时/无关旧文件元数据噪声否决（目标期次冲突仍阻断）；本地准备超时 30s→120s（字节上限保持 256 MiB，预算 e2e 合同依赖）；US `semi_annual_report` 发现返回 `[]`；`metadata_retirement` 改为精确原因集合（fail-closed）；`qualify_source` 对 `as_of>=今天` 的未知发布日放行；`tools/ci_batch.py` 在 ≥4 个目标时启用 xdist；新增 `tools/public_catalog.py` 实时启动器。独立审计 R1 REJECTED（1 P1：关键词式 metadata_retirement fail-open）→修复→R2 ACCEPTED。CI 三套全绿（含修复 AT-11 宽泛 except、回退 512MiB 字节上限默认值两次回归）。
- **C2**：`filing-fetch/.ff_jobs/scheduled/deployment/{company_wiki.json, source_acquisition.yaml, pilot-release.json}` 直指主仓 `tools/`（不再用 `.runtime/sr-cwp-*` 快照）；`tick_seconds` 设为 540（Windows 包装器默认 600s 会杀 tick 并返回 124）。
- **C3**：`rosters.json` 新增 `all-tracked-companies`（214 家：CN 203 / HK 3 / US 8，Alphabet 仅 GOOG；StockWiki 另有 4 家不在池内，未加入）；`configure` revision 8：daily 07:30 Europe/London、`backlog_enabled`、`reading_level=local`、`transcripts_enabled=false`（FMP 免费 key 无电话会议权限）、`max_cost_usd=0`。
- 首轮全池 tick 实测：A 股逐家发现约 11s/家，30 天窗口内 0 新文件；后台任务每 30 分钟接力。
- 待办：首轮跑完后放宽 `lookback_days` 至 400 并重置 watermark 做一年历史补抓（用户 2026-12-12 已同意）；验证 HK/US 下载与 0 `unsupported_sec_form`。
