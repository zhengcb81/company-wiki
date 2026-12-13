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

## 2026-12-13 — Wave D3 完成（9/9 仓独审 `ACCEPTED` 并合入）+ Stage D4 全生态终验归档 ✅
全部 9 仓均通过独立只读对抗审查（0 P0 / 0 P1；审计实拦截并修复迭代 DFS、草稿防绕过、模块作用域 memo、规范 JSON 等值、`ComparisonScopeView` 路径防漏、IQS `preview.json` 自哈希/漂移 `scope`/`metric_contract`/迁移锚点防损坏、`StockWiki`/`StockQA` 实时权限与发布能力校验、`CWP` 递归禁路径与零 I/O 准入、`ET` 进程内预算与全部 5 类审计失败枚举等二十余项真实缺陷），4 条安全底线 100% 保留，临时 worktree `C:\Temp\d3\*` 已彻底清理：

| 仓库 | 分支 | 合入 SHA | 改动统计 | 同步状态 | 独审 | 核心减负交付 |
|---|---|---|---|---|---|---|
| `revenue-forecast-audit` | `main` | `eb9739f` | 9 文件 (+560/-40) | 本地仓 | R1 `ACCEPTED` | `SUPPORTED_BUNDLES` 支持 `2.*`/`3.*`；去 64KiB/128文件微上限；`run_status` 降级 advisory |
| `revenue-forecast` | `main` | `a6c41aa7` | 25 文件 (+906/-604) | 已推 `origin/main` | R2 `ACCEPTED` | 取消默认 Ed25519 子进程公证与 `workflow_receipt`（保留拒绝伪造 `host_signed`）；宽容必填子集；迭代栈 DFS 去谱系微上限；简化证据契约 |
| `invest-skills` | `main` | `ba41522` | 14 文件 (+1,237/-225) | 已推 `origin/main` | R2 `ACCEPTED` | 解除 `schema_version=="3.7"` 硬锁（支持 `3.7+`）；支持合法 `urn:company-wiki:`/`company-wiki://` 与 `null` URL；去 `verified_date<=as_of`（保 PIT）；单次验证会话/模块键控 memo 去重复校验与重哈希 |
| `StockWiki` | `master` | `9abe1a7` | 14 文件 (+882/-183) | 本地仓 | R2 `ACCEPTED` | 移除 15 分钟刷新审批过期与易失报价锁（保留实时权限+`policy_sha256`+`budget_available is True` 与发布能力校验）；解除闭集/文本微上限 |
| `StockQAbyLLM` | `master` | `784edbc` | 21 文件 (+903/-330) | 已推 `origin/master` | R2 `ACCEPTED` | 放宽非易失同意/续页协议仪式（保留 `request_sha256`/`policy_sha256`/委托/发布能力校验）；`v1.1`–`v1.3` 搜索策略不再要求预冻结 `execution_plan`（仍拒非可执行 v1.0）；放宽搜索查询与单条体积微上限 |
| `company-wiki` | `master` | `6888ef967` | 21 文件 (+801/-104) | 已推 `origin/master` | R2 `ACCEPTED` | `narrative-read` 默认 `verify_replay=False`（零磁盘 I/O DB/配置准入校验，免每次重开原件 PDF）；`SourceExportV2` 宽容增补字段+全树路径防漏；解除 `document_understanding` 单向收紧上限锁 |
| `earnings-transcripts` | `main` | `605f881` | 13 文件 (+1,483/-84) | 已推 `origin/main` | R3 `ACCEPTED` | 支持上游监管时进程内直跑（保留 `BatchBudget` 与 socket 超时截断）；健康运行零收件箱文件（仅失败/偏差/全部 5 类审计失败枚举发布） |
| `investment-dashboard` | `main` | `71a5021` | 16 文件 (+476/-128) | 已推 `origin/main` | R2 `ACCEPTED` | 运行时 OpenAPI 响应校验改为 opt-in（防上游增补字段误报 502，保留请求/Host/CSRF/路径防漏）；去读取重哈希、64KiB 与深度 32 上限；放宽超时（8s/15s/10s/2s → 30s/60s/30s/15s） |
| `invest-quick-scan` | `master` | `0d84532` | 23 文件 (+1,460/-170) | 已推 `origin/master` | R2 `ACCEPTED` | 冻结题库措辞/哈希变更降级为结构化告警（保留 `question_id`/`scope`/`metric_contract`/主体强约束）；去除 `dashboard_prepare` 字节级 CAS 409 仪式（保留 `preview.json` 自哈希与完整主体/锚点对齐）；取消 `512 KiB`/`1 MiB` 微上限并放宽锁与 HTTP 超时 |

### Stage D4 全生态终验结果（2026-12-13）
- **12 仓统一终态核验**：全部 12 仓均在官方主分支，本地无未提交改动（`revenue-forecast` 2 份历史运行台账与 `revenue-forecast-audit` 3 份历史 r4 计划文件保持原样），`C:\Temp\d1` / `C:\Temp\d2` / `C:\Temp\d3` 全部清空归零。
- **生产配置卫生**：`python scripts/config_doctor.py` 返回 `OK: config\source_catalog.yaml healthy`（exit 0，`config/source_catalog.yaml` 0 diff）。
- **214 家全池 400 天系统级后台补抓实盘终验**：
  - Windows 任务 `\FilingFetch-ScheduledRefresh-Pilot`：`State=Ready`、`LastRunTime=2026/12/13 11:44:55`、`LastTaskResult=0`、`NextRunTime=2026/12/13 12:14:54`、`Missed=0`。
  - 实时运行（`sr-20261212T073000Z-f13d66d4cc`）：**`211 / 214` 家**已完成发现，发现 **`829` 份历史财报候选**（`reused: 3`、`watermarks: 594`、`owner_cost_unknown: 0`、花费 `$0.00`），下一周期自动收尾最后 3 家并转入免费下载与本地阅读。
- **结论**：**Branch D（Wave D1 7/7 + Wave D2 4/4 + Wave D3 9/9 + Stage D4）100% 闭环结案**。
