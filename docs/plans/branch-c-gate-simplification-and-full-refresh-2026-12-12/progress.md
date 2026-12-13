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

## 2026-12-13 — 400 天历史补抓上线 & OS 级后台运行闭环 ✅
- **400 天历史回补启用**：按用户授权将 `scheduled_refresh.json` `lookback_days` 由 `30` 放宽至 `400`、`backlog_enabled=false`、`transcripts_enabled=false`、`max_cost_usd="0"`（revision 9），重置 watermark 触发 214 家全池近一年年报/半年报/季报免费历史补抓。
- **OS 级静默后台确认**：Windows 计划任务 `\FilingFetch-ScheduledRefresh-Pilot`（`C:\Miniconda\pythonw.exe -B scripts/ff_scheduled_windows.py run ...`，开机登录 + 每 30 分钟触发、允许电池运行、零弹窗、不依赖任何 agent/harness 会话）直指最新主仓代码，Wave D2/D3 合并后自动生效。
- **实盘回执（2026-12-13 11:56 UTC / 本机 11:44:55 最近一次运行）**：
  - 任务状态：`State=Ready`，`LastTaskResult=0`，`NumberOfMissedRuns=0`，下次运行 `12:14:54`。
  - 发现进度（`sr-20261212T073000Z-f13d66d4cc`）：已完成 **`211 / 214` 家**增量发现，发现 **`829` 份历史财报候选**（`reused: 3`、`watermarks: 594`、`owner_cost_unknown: 0`、花费 `$0.00`、零 `unsupported_sec_form`），下一周期（12:14）将扫完最后 3 家并自动进入 829 份免费下载与本地阅读阶段。
- **配置与卫生**：`scripts/config_doctor.py` 返回 `OK`（`config/source_catalog.yaml` 0 diff）；Branch C **100% 结案**。
