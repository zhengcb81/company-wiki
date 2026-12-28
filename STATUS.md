# company-wiki 当前状态（PWF）

> 最后更新：2026-12-28
> 归档基线 Tag：`archive/pre-simplification-2026-12-22`（commit `cc59ab0d`）
> 本文件与 `AGENTS.md`、`docs/ACTIVE_PLAN.md` 共同构成最小三文件 PWF；不再维护 `docs/plans/` 或 `.planning/` 历史堆叠目录。

## 1. 当前主线：架构瘦身与去过度门禁

- **审查基线（`cc59ab0d`）**：全仓 `15,827` 文件 / `254.09 MB`；生产代码 `178,960` LOC（`src/company_wiki/` `173,455` + `scripts/` `5,505`）。
- **收官结果（2026-12-22，含 Wave 5A+5B 二次审计瘦身）**：全仓追踪 `1,264` 文件（`-92.0%`）/ `16.14 MB`（`-93.6%`）；生产代码 **`79,524` LOC**（`src/company_wiki/` `303` 文件 `78,715` LOC + `scripts/` `5` 文件 `809` LOC，较基线净减 **`-99,436` LOC / `-55.6%`**，较 Wave 4 再净减 **`-15,960` LOC**）；Tarjan 运行时/静态环依赖 **`0`**；10/10 现役 console 入口与跨仓 Wire 契约 **100% 兼容**（已按用户决策退役 `extraction_quality`、`collect-announcement`、`t3_workspace`）。剩余代码均为服务 RF / FF / Dashboard / StockWiki / rfa 的有效领域代码。

| Wave | 内容 | Commit | 状态 |
|---|---|---|---|
| Wave 0 | 归档 Tag + 清理历史 docs/tools/artifacts/脏根目录 + 移除 `anti_trick_gate_spec` + 建立三文件 PWF | `631f2798` | 已完成 |
| Wave 1 | 删除零调用死代码（-15,209 LOC，65 生产文件）+ 打破全部运行时与静态环依赖 | `b8791f10` | 已完成 |
| Wave 2A | 跨仓解除镜像门禁：`revenue-forecast`（`b6ec0387`）、`investment-dashboard`（`0f36e06`） | 跨仓独立提交 | 已完成 |
| Wave 2B | 清理 CWP 内部过度门禁与 R7 违规门（删 10.78MB 权重、`decision_dependencies`、`acquisition` 411L 反门禁、`py3langid` 误杀、单遍 SHA、入库期 CN USCC） | `ddbe991f` | 已完成 |
| Wave 3A | AUTO 引擎从 13 表 24.8K 简化为 2 表（`summary_ledger` + `llm_usage_log`）+ 1 锁 + 3 档直退（降至 142K LOC） | `f93a5fbc` | 已完成 |
| Wave 3B | 保留 PyMuPDF 字号/bbox，以 ~1.9K `narrative/` 取代 56K DU+regex 链（保留 RF `citation_views`；降至 97.5K LOC） | `3355deae` | 已完成 |
| Wave 4 | SQLite DDL 统一归口 `catalog_storage/schema_ddl.py`、`normalizer` 复用 `process_tree.WindowsJob`、清理 16 个后 DU 孤儿模块（降至 95.5K LOC） | `5f9cad5f` / `5402b99e` | 已完成 |
| Wave 5A-1 | 跨仓二次联动：`investment-dashboard`（`78d260c`）放宽 `source_read_policy_sha256` 为可选；`filing-fetch`（`86f25e4`）双仓退役 `t3_workspace` & `ff-t3-receipt`（-1,248 LOC） | 跨仓独立提交 | 已完成 |
| Wave 5A-2 | 删除 52 个死生产模块 + `config/resource_budget.yaml` + 32 个过时测试（含 `extraction_quality`、`collect-announcement`、`t3_workspace`、`narrative_batch_engine` 旧状态机等；`-26,033` 行） | `0b26f52c` | 已完成 |
| Wave 5A-3 | 移除残余 R7 过度门禁（OCR 二次字表加载、过紧字节/字符截断门、重复校验 I/O），修复 6 个阻塞 Bug（CN USCC 查持久化 security master、acquisition journal 幂等键等） | `be29b9c8` | 已完成 |
| Wave 5B | 活跃核心去重与精简（24 文件净减 557 LOC）：删死模块 `catalog_quality_reads`；消除 `normalizer` 二次全盘校验与 SEC/HK/Sina 财报二次 JSON 解析；统一 `wire_json`、浏览器 token/filter 投影、`catalog_status_counts`/`summarize_scan_runs`、`security_identity` 缓存查链、`scanner` 合并与 `runtime_config`/`narrative_contracts`/`app.cli` | `a2d538cf` | 已完成 |

### 跨仓验收快照（2026-12-22，离线 Hermetic，Wave 5B 后）
- **`company-wiki`**（`master` @ `a2d538cf`）：`compileall` PASS；`config_doctor --structure-only` OK（`config/source_catalog.yaml` 零改动）；`secret_audit scan-staged` 0 findings；Tarjan 运行时/静态环 `0`；10/10 console scripts `--help` PASS；核心套件全绿（`test_wave5_gate_fixes` 8/8、`test_narrative_engine_v2` 4/4、`test_summary_pipeline_v2` 7/7、财报套件 94/94、`test_narrative_artifact_store` 27/27、`test_narrative_http_model` 61/61、`test_source_operation_v2` 23/23、`test_public_document_browser` 30/30、`test_public_canonical_browser` 16/16、`test_public_read_facade` 10/10、`test_source_catalog_module_contracts` 6/6、`test_layer_public_boundaries` 102/102、`test_narrative_transport_cli` 14 passed / 2 skipped、`test_module_owner_isolation` 12/12、`test_source_catalog_operation_lock` 10/10、`test_transcript_fmp_admission` 30/30、`test_catalog_reader*` 25/25、`test_redaction_compliance` + `test_p5_d5_diagnostics_redaction` 6/6、`test_config_doctor` 14/14）。
- **`revenue-forecast`**（`main` @ `b6ec0387`）：`tests/test_company_wiki_*.py` + `tests/test_d4_narrative_consumption_port.py` **148 passed, 1 skipped, 0 failed**。
- **`filing-fetch`**（`main` @ `86f25e4`）：`test_anti_trick_gates.py` + `test_decoupled_connection.py` + `test_feedback_ordinary_failures.py` + `test_scheduled_read_owner_pinning.py` **45 passed, 0 failed**。
- **`investment-dashboard`**（`main` @ `78d260c`）：`test_narrative_read.py` + `test_cwp_stream_units.py` + `test_independent_narrative.py` **62/62 passed, 0 real failures**（`test_independent_cwp.py` 14 项仅因本机未装可选 `pymupdf`）。

## 2. 不可妥协的四条底线

1. **成本硬顶**：LLM 日限 `$2.00/day`，数据采集 `$0` 免费源锁定。
2. **原件不可变与去重**：Immutable raw + SHA-256 去重与字节级验真。
3. **零凭据泄漏**：`diagnostic_redaction.py` 与 `secret_audit.py` 保持生效，32 向量脱敏契约保留。
4. **发行人身份硬对齐**：入库时校验发行人身份，杜绝 A/H/美股跨公司张冠李戴。

## 3. 保留的跨仓 Wire 契约

- **revenue-forecast (RF)**：`narrative_transport_cli`（`narrative-bundle/2.x..3.x`、`narrative-ref/1,3`、`citation_views` 的 `support`/`context` 分区、`as_of_date` PIT）、`source_reader_cli`、`source_export_v2_cli`、`financial_statements.cli`（I06）、PPTX 图片 OCR。
- **filing-fetch (FF)**：`public_read.CatalogReadClient.query_statements`、`tools/public_catalog.py`、`source_catalog.cli` / `source_query_cli` / `local_prepare_cli` / `source_reader_cli` / `transcript_import_cli` / `financial_statements.cli`。
- **investment-dashboard**：统一收敛至 `public_read.CatalogReadClient`。
- **StockWiki（本地独占，本次不动）**：`company_source_index_cli`（D4-01）、`processed_document_cli` + `projection/`（D5）、`SourceExport v2`、`public_legacy_source_link*`、`public_legacy_source_recovery*`、`public_source_citation*`、`official_json_projection*`。
- **revenue-forecast-audit / rfa（本地独占，本次不动）**：`narrative-bundle/2.x`、`narrative-ref/3`（`NarrativeBundle.to_dict()` 保留 `prompt_review` 与 `expected_read_policy_sha256` wire 默认值兼容）。

## 4. 原主力机收尾与全链核验（✅ 2026-12-28 全部关闭）

> 2026-12-27 至 2026-12-28 在原主力机完成全部 3 项收尾核查、跨仓联调与生产缺陷根因修复：

1. **`StockWiki` 核查与跨仓联调（✅ 2026-12-27 核验 + 2026-12-28 瘦身同步）**：
   - 已运行 CWP 契约套件（`test_source_export_v2_cli` 8/8、`test_company_source_index_cli` 23/23、`test_source_export_v2` 33/33、`test_public_legacy_source_link` 18/18 非 `pymupdf`）并同步清理 `tests/contract/test_source_export_v2_cli.py` 残留的 Wave 5A 删除模块导入（`runtime_policy` / `policy`）。
   - 已在 `StockWiki` 侧完成架构瘦身（`StockWiki@5ba0365`，0 环依赖，Linux/Windows GitHub CI 全绿），零残留引用已退役的 `anti_trick_gate_spec`、`extraction_quality`、`t3_workspace`、`collect-announcement` 等历史路径/门禁，`config/source_catalog.yaml` 保持零改动且 `config_doctor` 绿灯。
2. **`revenue-forecast-audit`（`rfa`）核查与跨仓联调（✅ 2026-12-28 核验通过）**：
   - 核查 `revenue-forecast-audit@eb9739f` 生产代码：`skills/`、`tools/`、`scripts/` 对已退役的 `source_read_policy_sha256`、`expected_read_policy_sha256`、`extraction_quality`、`t3_workspace` 零代码引用，且 Wave D3 已放宽 `narrative-bundle/2.*` 与 `3.*` 兼容。
   - `rfa` 自身质量门全绿：`ruff check` PASS、`mypy --python-version 3.12`（185 源文件）PASS、全量离线 `pytest -m "not live"` **1,122 passed, 303 subtests passed, 0 failed, 0 skipped**。
   - 修复本仓 `integration/revenue_forecast_audit/test_current_public_bundle_import.py` 在 Wave 5A 后的陈旧导入（改用 `source_catalog.narrative_official_json` 与 `catalog.scan()`），实跑 `v2` 原文与 `v3` 投影跨仓集成测试 **2/2 PASS**；并实测将 Wave 5B 新生成的中文年报 PDF `narrative-bundle/2.0`（64 spans / 18 claims）经 `NarrativeTransportReader` 送入 `rfa` `summary_review_import.import_bundle()`，返回 `map_generated=True`、`diagnostics=[]`。
3. **原主力机定时任务核对与 PDF 解析编码根因修复（✅ 2026-12-28 修复并验证上线）**：
   - 核对全部 4 个计划任务（`CompanyWiki-BackgroundSummary-Worker`、`CompanyWiki-F4-Recover-*`、`FilingFetch-ScheduledRefresh-Pilot`、`InvestQuickScan-Background-Worker`）、`tools/public_catalog.py`（6/6 CLI 子模块 `--help` rc=0）、`tools/dayu_sdk_bridge.py`（rc=0）及 `config/source_catalog.yaml`（`config_doctor.py` exit 0，零改动）。
   - 现场捕获并从根因修复 `CompanyWiki-BackgroundSummary-Worker` 在 Windows 中文代码页（`cp936`）下的批量失败：`parse_worker.py` 子进程缺少 `-X utf8` / `PYTHONUTF8=1` 且使用文本模式 `sys.stdout.write(..., ensure_ascii=False)`，导致中文 PDF 子进程输出 GBK 字节被 `run_json_process` 严格 UTF-8 解码误报 `PDF_PARSE_CRASHED`，或触发 GBK `UnicodeEncodeError` 误报 `PARSER_INCOMPLETE`。
   - 已修复 `src/company_wiki/automation/parse_worker.py`（强制 `-X utf8` + `PYTHONUTF8=1` + `PYTHONIOENCODING=utf-8` + 二进制 UTF-8 `_write_json_stdout`）及 `src/company_wiki/_bounded_process.py`（诊断 `stderr` 采用 `errors="replace"`，协议 `stdout` 维持严格 UTF-8），补齐 3 项回归测试，并清理 `.source_catalog/automation.sqlite3` 中由该编码缺陷产生的 2,216 条误标失败记录。实测后台 worker 立即恢复连续无错汇总中文年报 PDF（`cooled_down_count=0`，`0` 失败，`$0.00` 套餐额度运行）。
