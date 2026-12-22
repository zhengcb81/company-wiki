# company-wiki 当前状态（PWF）

> 最后更新：2026-12-22
> 归档基线 Tag：`archive/pre-simplification-2026-12-22`（commit `cc59ab0d`）
> 本文件与 `AGENTS.md`、`docs/ACTIVE_PLAN.md` 共同构成最小三文件 PWF；不再维护 `docs/plans/` 或 `.planning/` 历史堆叠目录。

## 1. 当前主线：架构瘦身与去过度门禁

- **审查基线（`cc59ab0d`）**：全仓 `15,827` 文件 / `254.09 MB`；生产代码 `178,960` LOC（`src/company_wiki/` `173,455` + `scripts/` `5,505`）。
- **收官结果（2026-12-22）**：全仓 `1,435` 文件（`-90.9%`）/ `20.89 MB`（`-91.8%`）；生产代码 **`95,484` LOC**（`src/company_wiki/` `94,675` + `scripts/` `809`，净减 **`-83,476` LOC / `-46.6%`**）；Tarjan 运行时/静态环依赖 **`0`**；11/11 console 入口与跨仓 Wire 契约 **100% 兼容**。剩余代码均为服务 RF / FF / Dashboard / StockWiki / rfa 的有效领域代码（采集、安全身份、财报、目录检索、只读 Facade 与原件校验），未做破坏兼容性的人为裁切。

| Wave | 内容 | Commit | 状态 |
|---|---|---|---|
| Wave 0 | 归档 Tag + 清理历史 docs/tools/artifacts/脏根目录 + 移除 `anti_trick_gate_spec` + 建立三文件 PWF | `631f2798` | 已完成 |
| Wave 1 | 删除零调用死代码（-15,209 LOC，65 生产文件）+ 打破全部运行时与静态环依赖 | `b8791f10` | 已完成 |
| Wave 2A | 跨仓解除镜像门禁：`revenue-forecast`（`b6ec0387`）、`investment-dashboard`（`0f36e06`） | 跨仓独立提交 | 已完成 |
| Wave 2B | 清理 CWP 内部过度门禁与 R7 违规门（删 10.78MB 权重、`decision_dependencies`、`acquisition` 411L 反门禁、`py3langid` 误杀、单遍 SHA、入库期 CN USCC） | `ddbe991f` | 已完成 |
| Wave 3A | AUTO 引擎从 13 表 24.8K 简化为 2 表（`summary_ledger` + `llm_usage_log`）+ 1 锁 + 3 档直退（降至 142K LOC） | `f93a5fbc` | 已完成 |
| Wave 3B | 保留 PyMuPDF 字号/bbox，以 ~1.9K `narrative/` 取代 56K DU+regex 链（保留 RF `citation_views`；降至 97.5K LOC） | `3355deae` | 已完成 |
| Wave 4 | SQLite DDL 统一归口 `catalog_storage/schema_ddl.py`、`normalizer` 复用 `process_tree.WindowsJob`、清理 16 个后 DU 孤儿模块（降至 95.5K LOC） | `5f9cad5f` | 已完成 |

### 跨仓验收快照（2026-12-22，离线 Hermetic）
- **`company-wiki`**：`compileall` PASS；`config_doctor --structure-only` OK（`config/source_catalog.yaml` 零改动）；`secret_audit scan-staged` 0 findings；Tarjan 运行时环 `()`；`test_layer_public_boundaries.py`、`test_source_catalog_module_contracts.py`、`test_module_owner_isolation.py`、`test_source_catalog_independent.py`、`test_narrative_engine_v2.py`（含直连 RF 真实 wire validator）、`test_summary_pipeline_v2.py`、`test_narrative_transport_cli.py`（含 `current-v3` golden）、`test_public_read_facade.py`、32 向量脱敏契约 (`test_redaction_compliance.py` + `test_p5_d5_diagnostics_redaction.py`) 全部通过（仅本机缺失可选包 `pymupdf`/`python-pptx` 的用例 skip/排除）。
- **`revenue-forecast`** (`main` @ `b6ec0387`)：`tests/test_company_wiki_*.py` + `tests/test_d4_narrative_consumption_port.py` **148 passed, 1 skipped, 0 failed**。
- **`filing-fetch`** (`main`)：`tests/test_decoupled_connection.py` + `tests/test_ff_t3_receipt.py` + `tests/test_scheduled_read_owner_pinning.py` **28 passed, 0 failed**。
- **`investment-dashboard`** (`main` @ `0f36e06`)：`CatalogReadClient` 优先路径 + 日志桥接/滚动持久化与全部非 `uvicorn`/`pymupdf` 契约测试 **通过，0 真实失败**。

## 2. 不可妥协的四条底线

1. **成本硬顶**：LLM 日限 `$2.00/day`，数据采集 `$0` 免费源锁定。
2. **原件不可变与去重**：Immutable raw + SHA-256 去重与字节级验真。
3. **零凭据泄漏**：`diagnostic_redaction.py` 与 `secret_audit.py` 保持生效，32 向量脱敏契约保留。
4. **发行人身份硬对齐**：入库时校验发行人身份，杜绝 A/H/美股跨公司张冠李戴。

## 3. 保留的跨仓 Wire 契约

- **revenue-forecast (RF)**：`narrative_transport_cli`（`narrative-bundle/2.x..3.x`、`narrative-ref/1,3`、`citation_views` 的 `support`/`context` 分区、`as_of_date` PIT）、`source_reader_cli`、`source_export_v2_cli`、`financial_statements.cli`（I06）、PPTX 图片 OCR。
- **filing-fetch (FF)**：`public_read.CatalogReadClient.query_statements`、`tools/public_catalog.py`、`source_catalog.cli` / `source_query_cli` / `local_prepare_cli` / `source_reader_cli` / `transcript_import_cli` / `financial_statements.cli`。
- **investment-dashboard**：统一收敛至 `public_read.CatalogReadClient`。
- **StockWiki（本地独占，本次不动）**：`company_source_index_cli`（D4-01）、`processed_document_cli` + `projection/`（D5）、`SourceExport v2`。
- **revenue-forecast-audit / rfa（本地独占，本次不动）**：`narrative-bundle/2.x`、`narrative-ref/3`。

## 4. 待在原主力机同步处理的本地仓库（`StockWiki` & `revenue-forecast-audit`）

> 2026-12-22 核查确认：`StockWiki` 与 `revenue-forecast-audit`（`rfa`）在 GitHub 远端（`zhengcb81`）均无仓库，且未检出到当前机器，属于仅存在于原主力机的本地仓库。本次重构严格保留它们依赖的所有 CWP Wire 契约与入口，不破坏兼容性；待回到原主力机后按以下清单核查与收尾：

1. **`StockWiki` 核查与可选清理**：
   - 运行既有 CWP 联调测试，验证 `company_source_index_cli`、`processed_document_cli`（`projection/`）与 `SourceExport v2` 行为与 schema 完全兼容。
   - 检查 StockWiki 中是否存在依赖已删除历史路径/门禁（如 `policy_sha256`、`proof_cli` 双向互锁、`anti_trick_gate_spec`、`docs/plans/` 路径或 `.py` 文件 SHA 探测）的适配代码；如有，按 Wave 2A 原则改为仅校验契约版本与业务字段。
   - 检查 `investment-dashboard` 移除对 StockWiki `proof_cli` 的重复调用后，StockWiki 侧是否还有无用兼容胶水可精简。
2. **`revenue-forecast-audit`（`rfa`）核查与可选清理**：
   - 核查 `rfa` 对 `narrative-bundle/2.x` 与 `narrative-ref/3` 的消费代码，确认 `source_read_policy_sha256` 等旧门禁字段改为可选（如 `rfa` 有硬断言，则同步放宽为“存在时校验格式”）。
   - 验证在简化后的 `narrative/` 与 2 表 `automation/` 输出下，`rfa` 的审计回放与引用核验全部通过。
3. **原主力机定时任务核对**：
   - 核对 Windows 计划任务（`config/background_summary.json`、`tools/dayu_sdk_bridge.py`、`tools/public_catalog.py`、`config/source_catalog.yaml`、`config/source_acquisition.yaml`）在 Wave 3A/4 完成后仍能正常执行且未触碰生产配置。
