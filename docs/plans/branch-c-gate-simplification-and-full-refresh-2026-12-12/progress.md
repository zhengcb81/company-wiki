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

## 2026-12-13 — 后台下载 6 类实盘故障三仓根修 & 招股说明书（直调 StockInfoDLSimple）后台启用 ✅
- **6 类实盘下载失败根修（三仓均经独立对抗二轮审查 `ACCEPTED`，0 P0 / 0 P1）**：
  1. `company-wiki`（`master@f626b38bc`）：
     - PyMuPDF 静默诊断（`silence_pymupdf_diagnostics()`），消除真实 CNINFO PDF 向 stdout 输出 `MuPDF error:` 导致 JSON 契约损坏（原 13 例 `JSONDecodeError`）；
     - `CompanyRawAdapter` 过滤 Windows 非法路径字符（`*ST天宜`/`*ST东珠` `WinError 123`，原 3 例）并探测 `_safe_component` 清洗目录；
     - `CanonicalSourceWriter` / `assertion_writes` / `canonical_scope` 支持去重历史原件的空 provenance 字段回填，同时以追加式 `canonical_commit_history` + 全量 SHA-256 绑定校验保持篡改 fail-closed（解决 `688012` `not_found`，原 2 例）；
     - 精确下载按 `provider_document_id` 先行收敛候选，消除同报告期修正版兄弟公告误报 accession mismatch（原 18 例）；
     - 精确下载在严格核验非同 accession / 非同报告期 / 非争议元数据前提下，不再被跨午夜旧本地文件 `publication_date_unknown`、`registered_identity_incomplete`、北交所旧代码 `primary_issuer_conflict`（`872808→920808`）或非目标历史招股书噪音误拦（原 72 例）；
     - `gap_plan.py` 保留 `fiscal_year=None` 候选，完整支持 `prospectus`；US/HK `dayu_sdk_bridge` 对 `prospectus` 诚实返回空 `[]`（不引入任何外部工具）。
  2. `StockInfoDLSimple`（`v2-clean-rewrite@0734346`）：
     - 发现层支持按 `provider_document_id` 精确过滤；
     - 原生新增 A 股 `prospectus`（CNINFO `category_sf_szsh` + `searchkey="招股说明书"` + `isHLtitle="false"` + HTML `<em>` 防御清洗 + 附属公告过滤 + 1990-01-01 默认回看并严守 `as_of_date` PIT 截止），`fiscal_year=None` / `fiscal_period=None`。
  3. `filing-fetch`（`main@450a68b`）：
     - `_acquire()` 增设 tick 尾部剩余时间保护 `_min_acquire_seconds()`，剩余不足安全窗口时干净让出而不永久落盘 `acquire_run`（原 18 例 `producer_deadline_exceeded`）；
     - 新增按品类回看窗口 `lookback_days_by_kind`（上限 `36500` 天）与按 `since_date` 分组发现（含 `OwnerUnavailable` 分组隔离、mid-cursor 兼容及 `prospectus` `latest_as_of` 模式）。
- **跨仓只读实机终验（零批量下载）**：
  - CN `688012`（中微公司）`discover-incremental` (`prospectus`, `since_date=1990-01-01`)：`coverage=complete`，通过 `StockInfoDLSimple` 返回 `cninfo 1206447929` `首次公开发行股票并在科创板上市招股说明书`（零 `<em>` / `MuPDF` 污染）；
  - US `NVDA` / HK `00700` `prospectus` 发现均诚实返回空 `[]`；
  - CN `601137`（博威合金，原 PyMuPDF 污染样例）只读 `ensure` 返回洁净 JSON（`status=reused`）。
- **OS 后台计划任务生效（不立即同步跑批）**：
  - `scheduled_refresh.json` 新增 `"lookback_days_by_kind": {"prospectus": 13500}`（保持定期财报 `lookback_days=400`、`max_cost_usd="0"`）；
  - `ff_scheduled_refresh.py configure` 升级至 **`revision: 10`**，`document_kinds` 扩展为 `["annual_report", "semi_annual_report", "quarterly_report", "prospectus"]`，`reason_codes: []`；
  - Windows 计划任务 `\FilingFetch-ScheduledRefresh-Pilot`（`State=Ready`，`pythonw.exe` 每 30 分钟后台静默运行）将在下一周期自动接替旧 run、保留并重试此前 `723` 项待完成/可重试定期财报（含 121 项失败重试 + 28 项核对），并按 13,500 天窗口后台补抓全部 203 家 A 股招股说明书；`scripts/config_doctor.py` 返回 `OK`，`C:\Temp\bg-fix` 已清空。

## 2026-12-15 — 统一三商顺位（minimax → glm-5.3-flash → mimo）& 后台 LLM 文档预处理升级上线 ✅
- **统一 LLM 调用顺位生效（`company-wiki@master@c8047c083`，独立审查 `ACCEPTED`）**：
  - `config/models.yaml` 与 `config.yaml` 确立 **`1. minimax (MiniMax-M3.1-Flash) → 2. glm (glm-5.3-flash, https://api.z.ai/api/paas/v4, ZAI_API_KEY) → 3. mimo (mimo-v2.6-flash)`**，`runtime_config.py` / `config.py` / `llm_client.py` 升级为有序多级 `fallbacks` 链，并打通 `--llm-provider glm` 与 `NarrativeHTTPModel`。
- **后台 LLM 预处理 6 项升级（两仓均经独立对抗审查 `ACCEPTED`，0 P0 / 0 P1）**：
  - `company-wiki@master@a2df63fa9`：新增 `P2M2`（2 compute + 2 model 并发）profile；中文输入 token 保守预占界收紧 `2×+`（纯 ASCII 保持完全不变）；新增基于 `automation.sqlite3` 的每日 UTC 硬预算上限（`$2.00/天`，超限返回 `STATE_DEFERRED` 且修复次日 `resume_existing` 恢复链路，防死锁）；`scheduled_summary.py` 透传 `0.9.0` + `reading-model-input/7` 与字节上限、按 `run_id` 隔离 `work_dir`（根除多批 `BATCH_WORK_DIRECTORY_CONFLICT`）、接入 `minimax → glm → mimo` 批次级受控切商（含异常保护、剩余 `max_tokens` 递减与子批用量聚合）。
  - `filing-fetch@main@81ac4ba` & `d9aa99d`：先后为 `_discover()`（`<45s` 让出）与 `ScheduledReading.run_stage()`（`summary <180s`、`local <30s` 让出，且绝不阻断 `paid_recovery`/`status_only` 恢复）补齐 tick 尾部安全让出保护。
- **实机 1 文档受控冒烟验证（`600519` 贵州茅台 FY2026 Q3 PDF，193 KB）**：
  - 直跑生产 `company_wiki.json` 声明的 `incremental_read` 命令：`rc=0`、耗时 `31.2s`、`state="summarized"`，产出 verified `narrative_bundle`（`narrative-e130f6d5396b4ecdaf7c2367319a3ddf`，106 KB），`5,138 tokens`、花费 **`$0.002129`**、`cost_state="settled"`、`unknown_reservations=0`；`read-incremental-status` 回读一致；日账本记录 `$0.002129 / $2.00`。
- **OS 后台正式启用**：
  - `filing-fetch/.ff_jobs/scheduled/deployment/` 已落盘 `summary_batch_config.json`（`P2M2`、`0.9.0`、`reading-model-input/7`、单批上限 `$0.50`、日硬上限 `$2.00`、三商定价、HTTP 超时 `180s`），`company_wiki.json` 接入 `incremental_read`/`status`/`resume`，`scheduled_refresh.json` 配置 `reading: {timeout_seconds: 420, max_sources: 2}`、`reading_documents: 10`；
  - `ff_scheduled_refresh.py configure` 升至 **`revision: 11`**（`reading_level: "summary"`、`backlog_enabled: false`、`reason_codes: []`），Windows 计划任务 `\FilingFetch-ScheduledRefresh-Pilot` 状态 `Ready`，`scripts/config_doctor.py` 返回 `OK`，`C:\Temp\llm-bg` 已清空。

## 2026-12-16 — 下载与后台 LLM 摘要双任务彻底解耦（`P4M4` 独立单-tick 执行器上线）✅
- **动机与目标**：此前下载与摘要串行共用 `\FilingFetch-ScheduledRefresh-Pilot`，全池 214 家发现/下载期间连续数日无法触达摘要阶段，导致存量 3,569 份活跃核心 PDF/HTML 财报闲置且每日 `$2.00` LLM 额度几乎未用。按用户决策（Option A）彻底解耦为两项独立 OS 后台任务，严格遵守 `AGENTS.md`（有限单-tick、无常驻守护进程、零第二任务库）。
- **主线实现与两轮独立对抗审查（`company-wiki@master@c5819f0e8`，含 `9046b61e7` + `26c738ae4` + `c5819f0e8`，Round 2 `VERDICT: ACCEPTED`，0 P0 / 0 P1 / 0 P2）**：
  - `9046b61e7`：实盘验真并将 `#2 glm-5.3-flash` 切换至 Z.AI Coding Plan（`https://api.z.ai/api/coding/paas/v4` + `reasoning_effort: "low"`）；7 组受控 `reasoning_effort` 压测证实 `low / 8k` 为最优档位。
  - `26c738ae4` + `c5819f0e8`：新增 `P4M4`（`4 compute + 4 model`）并发档位；在存储层新增 `CatalogCandidateReads.unsummarized_core_filings`（含 `+l.location_status = 'active'` 索引规避与品类优先排序，实测现网 730MB `catalog.sqlite3` 3,569 份扫描耗时 **0.221s**）及 `NarrativeRunStore.read_failed_narrative_jobs`；新增有限单-tick 后台摘要执行器 `background_summary.py`、`config/background_summary.json`（`P4M4`、`0.9.0` + `reading-model-input/7`、单批 `$0.80` / `1,500,000 tokens`、每日硬顶 `$2.00`、`batch_size=4`、`max_batches_per_tick=4`、`tick_seconds=600`、尾部 `<180s` 让出、7 天硬错冷却 / 6 小时瞬态冷却含 `MODEL_BUDGET_DENIED`/`LEASE_LOST`、与 `automation.sqlite3.batch-owner.lock` 并发礼让）及 `scripts/background_summary_worker.py`（`tick`/`status`/`install-windows-task`/`uninstall-windows-task`）；25 项新增单测 + 108 项回归与架构测试 / `ruff` / `mypy` / `secret_audit` 全绿。
- **实盘 4 文档 `P4M4` 并发冒烟验证（`bg-tick-20261216T190811Z-d69ba2b6`，与 `\FilingFetch-ScheduledRefresh-Pilot` 并行零冲突）**：
  - 耗时 `2m38s`，`rc=0`，同时并发处理 4 份最新年度报告（`2026財務年度報告` 4.17MB PDF、`20-F` 11.75MB HTML、`北方华创：2025年年度报告` 1.86MB PDF、`2025年年度报告` 1.72MB PDF）：
    - 成功摘要 **3 份完整年报**（2 份由 `#1 minimax` 在 `21–27s` 并发完成，1 份因 `#1 minimax` 8192 输出截断自动无缝回退至 `#2 glm-5.3-flash` 在 `33s` 完成落库）；
    - `1` 份 11.75MB HTML 20-F 解析不完整（`PARSER_INCOMPLETE`）干净隔离，不阻塞同批兄弟文档且不触发无效 LLM 回退；
    - 总计 `87,082 tokens`、花费 **`$0.042878 / $2.00`**、`unknown_reservations=0`、`unsummarized_remaining: 3,569 → 3,566`。
- **双 OS 计划任务解耦上线验收**：
  - 任务 1 `\FilingFetch-ScheduledRefresh-Pilot`：`ff_scheduled_refresh.py configure` 升至 **`revision: 12`**（`reading_level: "local"`、`$0.00` 免费专注全速发现/下载/本地阅读、`reason_codes: []`，`State=Ready`、`LastTaskResult=0`，每 30 分钟）；
  - 任务 2 `\CompanyWiki-BackgroundSummary-Worker`：通过 `scripts/background_summary_worker.py install-windows-task --interval-minutes 15` 注册成功（`pythonw.exe -B -X utf8`、开机延迟 2m + 每 15 分钟静默运行、`ExecutionTimeLimit=PT20M`、`IgnoreNew`），并已于 `2026-12-16 19:12:18` 完成首次 OS 计划任务自动触发运行（`State=Running` → 下次 `19:27:18`）；`scripts/config_doctor.py` 返回 `OK`，`config/source_catalog.yaml` 0 diff，`C:\Temp\bg-summary` 已清空。
- **同日两类实盘根因彻底修复 + Option 1 提速上线（`company-wiki@master@30bb9c9de`，含 `631fe46d3` + `4e2cc8a15` + `30bb9c9de`，Round 2 `VERDICT: ACCEPTED`）**：
  - 根修 `P4M4` 并发下 44 writes/sec SQLite WAL 锁风暴（`StoreBusyError`：读优先 WAL 快路径、跳过重复 `PRAGMA journal_mode = WAL`、30s timeout、`3s/30s/0.15s` 轮询节拍）与 `BatchResumeError` 死锁（自动 `resume_existing` 恢复中断的 `bg-sum-*` 批次）；
  - 上线 Option 1 提速配置（`batch_size=12`、`max_batches_per_tick=6`、`tick_seconds=900`、`min_batch_remaining_seconds=240`、`max_seconds=540`、`max_tokens=3,000,000`、`ExecutionTimeLimit=PT30M`、每 10 分钟触发，严守每日 `$2.00` 硬顶）；2026-12-16 单日实盘消化 **191 份完整财报**（`3,569 → 3,378`，单 tick 12 分钟吞吐 46 份，`$1.280850 / $2.00`，`unfinished_run_ids: []`）。

## 2026-12-17 — `StockQuickScan`（`invest-quick-scan` + `StockQAbyLLM`）深度清门禁、统一 3-Tier Flash + DeepSeek Search 升级与 OS 后台自动扫描上线 ✅
- **动机与前置验真**：对 `invest-quick-scan` 214 家股票池（此前仅 4 完成 / 3 未完 / 207 未扫）开展可控 1 公司 1 题 `thin_scan.py` 冒烟（`宁德时代` `IQS_01`：<8s、`$0.0007`、`score=7.0`、`problems=[]`），并法医回放 `runs/u25-live/work.sqlite` 全部 13 例 `received_without_answer:invalid_question` 失败——证实 **85%（11/13）为 `validate_standard_answer` 中的 3 类纯过门禁误杀**。
- **双仓主线代码升级与全轮独立对抗审查（均 `VERDICT: ACCEPTED`，0 P0 / 0 P1 / 0 P2）**：
  - `StockQAbyLLM@master@3bf8574`（含 `5889da8` + `7196d14` + `a9a1cc5` + `28e1f85` + `4c39ce3` + `4334d65` + `c9e5041` + `3bf8574`）：
    - 彻底拆除 3 类过门禁（`successful answer needs evidence`、过严 `evidence URL/date` 绑定、`repeated metric requires explicit period_end`）及遗留阻塞门禁（`approved_refresh_original_proof_unavailable`、`resume_original_context_requires_native_c06` 外部检索跨轮续跑阻断、非原生搜索端点入单校验遗漏 `external_context_only=True`）；保留全部 4 条核心安全护栏（顶层 USD 费用上限、原件与回执不可变、零凭据/路径泄露、发行人身份与严格历史 PiT）；
    - 升级至统一 3 级 Flash 路由（`1. minimax/MiniMax-M3.1-Flash [reasoning_effort: low] → 2. glm/glm-5.3-flash @ api.z.ai/api/coding/paas/v4 [ZAI_API_KEY, low] → 3. mimo/mimo-v2.6-flash [thinking: false]`）+ `deepseek_search` 动态外部检索（`$0.0007/call`、自动剥离 DeepSeek URL `#1` 引用锚点、从 IQS `对象与口径={...}` 冻结提示词精确提取公司名/代码/实质题干）+ `budget_journal.py` Schema v31 持久化每日 UTC USD 硬顶（只读兼容 v30）+ 持久 HTTP 402 三级故障切换 + 扁平/对象型标准答案解析与清晰提示词占位符；历史 10/10 阿里误杀答卷只读回放 100% 通过双仓锁步校验。
  - `invest-quick-scan@master@351887c`（含 `adfb574` + `47ac5b6` + `3ddbe3d` + `4a49f8c` + `351887c`）：
    - 与 `StockQAbyLLM` 100% 锁步放宽 `standard_answers.py` 校验（含 `watch_triggers`/`missing_fields` 长度与数组 `maxItems`）；补齐 `module-refresh.schema.json` 对 `cache_clock: "successful_scan"` 的 5 个可选字段；
    - 新增有限单-tick 后台执行器 `scripts/iqs_background_worker.py`（`iqs_scan/workbench/background_worker.py`，复用既有 `work.sqlite` 与 `dashboard.local.json`，零第二任务库；O(1) SQLite 预过滤 `12.3ms`；支持交互看板礼让、单实例文件锁、优雅 pause+drain、部分完成即自动交付 ACK 并续跑独立证券作用域、每日 UTC 硬顶 fail-closed、`iqs-background-status.json` / `iqs-background-runs.jsonl` 零路径/零密钥泄露）。
- **无损切流配置 `runs/u25-flash-v1/` 与两家公司正式端到端实测验真**：
  - 新建独立策略目录 `invest-quick-scan/runs/u25-flash-v1/`（全新 v31 `work.sqlite`、`deployment.json`、`budget-policy.json`、`search-policy.json` [`default_top_k=8`]、`spend-authorization.json`、`runtime/{llm_apis.json,quick_scan_rate_cards.json}`），历史 `runs/u25-live/` 零改动；Owner 策略备份至 `u25-live/owner-policy-history/` 并升至 `stockwiki.refresh_owner_policy/1.6.0`（`policy_version: 12`），`PrepareGateway.status()` 返回 `available=true`、`gaps=[]`；
  - 实测 1（**万华化学 `600309`**）：`deepseek_search` **33/33 (100%)** 命中、`MiniMax-M3.1-Flash` **33/33 (100%)** 一次返回买方级结构化分析，**31/33** 自动封包交付 StockWiki 并 ACK，实结费用 **`$0.2032`**；
  - 实测 2（**浙江五芳斋 `603237`**，冷启动双作用域全跑）：单轮跑完 33 实体题 + 3 证券题，**32/36（29 实体 + 3/3 证券）** 自动交付入库 StockWiki，总实结费用 **`$0.238`**（单家均价 **`~$0.22`**，较旧版 `mimo-v2.6-pro` `$0.50–$0.85` 降本 3× 且 `$2.00/天` 可稳定扫 ~8–9 家完整公司）；两轮实盘合计交付 **63 题**，暴露的 5 类跨仓实盘接缝与提示词占位符冲突均已全部根修并推上官方主线；`iqs-background-status.json` 与 `iqs-background-runs.jsonl` 验真 `has_path=False, has_secret=False`。
- **三项 OS 级后台计划任务全面上线验收（全部 `pythonw.exe` 静默后台运行、`State=Ready`、`config_doctor.py` 返回 `OK`）**：
  - 任务 1 `\FilingFetch-ScheduledRefresh-Pilot`：每 30 分钟免费下载与本地阅读（`reading_level: "local"`、`$0.00`、`revision: 12`、`LastTaskResult=0`）；
  - 任务 2 `\CompanyWiki-BackgroundSummary-Worker`：每 10 分钟 `P4M4` 并发摘要核心财报/招股书（`batch_size=12`、`ExecutionTimeLimit=PT30M`、每日硬顶 `$2.00`）；
  - 任务 3 `\InvestQuickScan-Background-Worker`：通过 `iqs_background_worker.py install-windows-task --interval-minutes 30 --daily-usd-cap 2.00 --max-companies 1 --tick-seconds 1500` 注册成功（`pythonw.exe -B -X utf8`、开机延迟 5m + 每 30 分钟、`ExecutionTimeLimit=PT50M`、每日硬顶 `$2.00`）。

### 2026-12-17（晚间追加）IQS 90 天保鲜期 + 题库升级自动重跑 + 三阶段全题库自动接力 ✅

按用户明确规则（1. 扫一次管 90 天，题库升级即自动重跑；2. 先扫基本题型，基本题型跑完后自动继续跑专项题库与事实库），完成跨配置与执行器升级、全量测试与 214 家公司路由配置落地：

- **Owner 策略 90 天 TTL 切流**：`invest-quick-scan/runs/r25-live/owner-workspace/config/quick_scan_refresh.json` 升级至 `policy_version: 13`、`ttl_hours: 2160`（90 天），经 `iqs_scan.query.refresh_contract.validate_policy` 校验通过。
- **执行器三阶段自动接力与题库升级检测（`invest-quick-scan@master@a8bd9da`，已推送）**：
  - `scripts/iqs_scan/workbench/background_worker.py` 新增只读 `scan_observations.sqlite` 观测读取与活动题库哈希预计算（与 `question_sets.py` `definition_sha256` / `semantic_sha256` 32/32 位级一致）：单题满足“90 天内且定义/语义哈希一致”才算有效；满 90 天过期或任意题库升级即自动按精准子集 `question_ids` 重跑，未变更题零重跑。
  - 默认 `--stage auto` 实现 **Stage 1 `basic`（36 题：`common` 24 + `dupont` 7 + `porter` 5）→ Stage 2 `specialized`（`mode="full"`，按公司路由专项模块 10–20 题，绝不重跑基础题）→ Stage 3 `facts`（结构化 `FACT_*` 事实库 26–29 题，按归档顺序分批）** 自动无缝接力，冷却与缓存跳过均按阶段与 `module_release_id` 隔离。
  - `pytest tests/test_iqs_background_worker.py tests/test_routing.py tests/test_standard_answers.py -m "not owner_assets"` **141 passed / 48 subtests passed**，`ruff` 0 告警。
- **214 家公司全池专项路由与事实库包切换（`runs/u25-flash-v1/build_routing_profiles.py`）**：
  - 全池 214/214 家通过 `routing.resolve_route_decision` v2.5.0 严格校验（`resolved_count=214`，与 worker 100% 一致：6 类公司类型、19 个行业、5 个生命周期阶段及 `cyclical`/`recovery`；专项 10–20 题均值 13.7 题，事实库 26–29 题）。
  - 通过 `DashboardConfigurationFile.commit`（CAS 原子写 + 备份）向 `config/dashboard.local.json` 写入 `prepare.module_package_id = pkg_275761474d11d99f115bec6824ad722452f564b20cc88e2761532097dad03129`（含全部 48 评分模块 + 61 事实题）与全部 214 份 `prepare.routing_profiles`；`PrepareGateway.status()` 返回 `available=true, gaps=[], profiles_count=214`。
- **只读终验与 OS 后台实盘观测**：
  - `iqs_background_worker.py status` 与 `--dry-run`（`auto` / `specialized` / `facts`）全部 0 路径/0 密钥泄露：`ttl_hours=2160`、`basic=214`（当前活动阶段：4 已完成、6 未全、204 未扫）、`specialized=214`、`facts=214`；
  - `\InvestQuickScan-Background-Worker` 实盘已自动交付上海爱婴室 `603214` 29 题并继续推进下一家（上海凯赛生物 `688065`）；三项 OS 计划任务全部在线，`scripts/config_doctor.py` 返回 `OK`。
