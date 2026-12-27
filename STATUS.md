# company-wiki 当前状态（PWF）

> 最后更新：2026-12-27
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

## 4. 待在原主力机同步处理的本地仓库（`StockWiki` & `revenue-forecast-audit`）

> 2026-12-22 核查确认：`StockWiki` 与 `revenue-forecast-audit`（`rfa`）在 GitHub 远端（`zhengcb81`）均无仓库，且未检出到当前机器，属于仅存在于原主力机的本地仓库。本次重构严格保留它们依赖的所有 CWP Wire 契约与入口，不破坏兼容性；待回到原主力机后按以下清单核查与收尾：

1. **`StockWiki` 核查与跨仓联调（✅ 已于 2026-12-27 检出本地 `C:\Projects\StockWiki` 后核验完成）**：
   - 已运行 CWP 契约套件（`test_source_export_v2_cli` 8/8、`test_company_source_index_cli` 23/23、`test_source_export_v2` 33/33、`test_public_legacy_source_link` 18/18 非 `pymupdf`）并同步清理 `tests/contract/test_source_export_v2_cli.py` 残留的 Wave 5A 删除模块导入（`runtime_policy` / `policy`）。
   - 已在 `StockWiki` 侧核查并实跑 CWP/IQS/Assessment/Onboarding 核心套件（318/318 非 `docx` PASS + `test_data_contract.py` PASS），确认 `StockWiki` 零残留引用已退役的 `anti_trick_gate_spec`、`extraction_quality`、`t3_workspace`、`collect-announcement` 等历史路径/门禁，`config/source_catalog.yaml` 保持零改动且 `config_doctor --structure-only` 绿灯。
2. **`revenue-forecast-audit`（`rfa`）核查与可选清理**：
   - 核查 `rfa` 对 `narrative-bundle/2.x` 与 `narrative-ref/3` 的消费代码，确认 `source_read_policy_sha256` 等旧门禁字段改为可选（如 `rfa` 有硬断言，则同步放宽为“存在时校验格式”）。
   - 验证在简化后的 `narrative/` 与 2 表 `automation/` 输出下，`rfa` 的审计回放与引用核验全部通过。
3. **原主力机定时任务核对**：
   - 核对 Windows 计划任务（`config/background_summary.json`、`tools/dayu_sdk_bridge.py`、`tools/public_catalog.py`、`config/source_catalog.yaml`、`config/source_acquisition.yaml`）在 Wave 3A/4 完成后仍能正常执行且未触碰生产配置。
