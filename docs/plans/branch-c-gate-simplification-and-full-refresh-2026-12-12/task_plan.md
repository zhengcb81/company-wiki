# Branch C — 冗余门禁清理、预算逻辑简化与全公司后台文档采集上线

> 创建日期：2026-12-12  
> 授权依据：用户明确决策（2026-12-12）——同意删除/简化 7 项高摩擦低收益门禁、放宽并简化预算微门禁、完成后将定时后台文档下载从 3 公司试点扩展至全池公司并正式开启。  
> 保留底线（不可删除）：(1) 顶层付费/LLM 成本护栏（免费采集锁 `max_cost_usd="0"`、不误烧钱）；(2) 原件不可变 + SHA-256 去重；(3) 凭据防泄露（`FMP_API_KEY.txt` 等不进 git/日志/提示词）；(4) 发行人身份硬对齐（不张冠李戴）。

## 目标与分期

### C1 — `company-wiki` 运行时门禁、预算与 CI 简化（PR #70）
- **C1-1（删 #1 + #2）**：解除下载热路径的“无关旧文件一票否决（`blocks_download`）”与“全目录暴力解析历史 HTML/PDF”。
  - `acquisition.py::select_for_ensure`：`exact` 精确请求先走 `catalog.sqlite3` 索引复用；未命中且 `allow_download=True` 时，不再被目录中无关旧文件的未识别状态或全盘扫盘超时阻断，直接进入 provider 发现与下载（落盘仍由 `CanonicalSourceWriter` 做不可变 SHA-256 去重与发行人校验）。
  - `local_reconcile.py`：显式本地准备中，无关旧文件无法证明范围时仅记录诊断，不再一票否决整个请求（仅当已匹配目标自身存在字节损坏或发行人冲突时阻断）。
- **C1-2（删 #3）**：`dayu_sdk_bridge.py::discover_sec()` 遇到美股 `semi_annual_report` 直接返回空列表 `[]`（SEC 无半年报），不再抛 `unsupported_sec_form` 导致定时刷新永远标 `partial`。
- **C1-3（简 #5 + #6 + 预算逻辑）**：
  - `local_inventory.py::metadata_retirement`：取消硬编码历史批次白名单（`phase-15.6-governance` 等），只要已退休文档的本地原件字节有效且通过事实验证即可恢复。
  - `assertion_service.py` / `source_reader.py` / `qualification.py`：日常实时读（`as_of_date >= today_utc`）放开 `publication_date_unknown` 强卡，不再强求 `verified_open_observation` / `availability_capture` 验签；历史回测（`as_of_date < today_utc`）保留 Point-in-Time 发布日校验。
  - `local_prepare_limits.py` & `acquisition.py`：放宽并简化本地准备默认超时与字节上限（取消 `min(30.0, ...)` 硬切，避免大目录误撞微门禁）。
- **C1-4（简 #7）**：`.github/workflows/ci.yml` 中 `pull_request` 的 `module-tests` 启用并发执行（`pytest -n auto`），将 Windows 单线程 86 分钟长跑压至 ~15 分钟内。
- **验收标准**：定向测试 + 独立只读对抗审计 `ACCEPTED` + 双平台 CI 与 `source-system.yml` 全绿 + 合入 `company-wiki@master` + `scripts/config_doctor.py` OK。

### C2 — 去除冻结快照（删 #4）与定时刷新配置简化
- `filing-fetch/.ff_jobs/scheduled/deployment/{company_wiki.json, source_acquisition.yaml}` 取消 `.runtime/sr-cwp-<sha>` 静态代码副本，直接指向 `company-wiki` 主仓代码入口（合入即生效，零快照漂移）。
- 简化 `scheduled_refresh.json` 吞吐与预算配置：保留 `max_cost_usd: "0"`（纯脚本免费采集，零 LLM 费用），适当提升单 tick 批处理容量（`tick_seconds`, `metadata_pages`, `acquisitions`, `reading_documents`）以便后台任务平滑推进 200+ 公司全池。

### C3 — 扩展至全部公司并开启后台文档下载
- 从权威数据源汇总全池上市公司名单：
  - 主池：`UNI_IQS_APPROVED_214_20261025`（214 家活跃公司：203 CN / 3 HK / 8 US），并核对补充 `StockWiki/config/companies.yaml`（15 家）及 `company-wiki/companies/` 中有效三市场标的，按 `(entity_id, market)` 去重取主上市代码（避免如 `GOOG`/`GOOGL`/`GOOGM`/`GOOGN` 重复抓同一 SEC CIK）。
- 写入 `filing-fetch/.ff_jobs/scheduled/deployment/rosters.json`（新增全池 roster 如 `all-tracked-companies`），通过 `ff_scheduled_refresh.py configure` 正式切换为全池、`daily` 后台增量刷新、`backlog_enabled: true`、`reading_level: "local"`、`max_cost_usd: "0"`。
- 实盘跑通全池首轮 tick，确认：
  - `0` 次 `unsupported_sec_form`、`0` 次 `local_metadata_incomplete`、`0` 次 `local_prepare_deadline`；
  - 跨市场多公司真实发现/下载/本地阅读正常且 `$0.00`；
  - Windows 计划任务 `\FilingFetch-ScheduledRefresh-Pilot` 状态 `Ready`、`LastTaskResult: 0`、开机与每 30 分钟后台自动触发正常。
- 归档完整实测回执至本包 `progress.md` 及 Master PWF（`CURRENT_STATUS.md` / `CURRENT_STATUS.json` / `ecosystem-quality-audit-2026-11-27/progress.md`）。
