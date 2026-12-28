# company-wiki 架构瘦身与重构计划

> 归档基线：`archive/pre-simplification-2026-12-22`（`cc59ab0d`）
> 设计锚点：`设计思想.md`、`llm-wiki.md`、`AGENTS.md`（2026-07-16 上游来源系统职责边界 + R7 原则）
> 详细状态见根目录 `STATUS.md`。

## 目标与原则

1. **内外分离**：对外 Wire 契约（RF / FF / Dashboard / StockWiki / AUDIT）保持兼容，内部实现大瘦身（`178,960` → `~50,000–65,000` LOC）。
2. **去过度门禁，守四条底线**：成本硬顶（`$2/day` + `$0` 免费采集）、原件不可变 + SHA-256、零凭据泄漏、发行人身份硬对齐；其余违背 R7 的自研治理门禁、跨文件 `.py` 字节锁、硬编码词典与截断门全部移除。
3. **独立可用 + 跨仓协同**：`company-wiki` 既可独立做资料入库/解析/检索/摘要，又稳定支撑 `revenue-forecast`（RF）等下游消费。

## 分波施工方案

### Wave 0：清理仓库噪音 + 建立三文件 PWF
- 保留 `archive/pre-simplification-2026-12-22` Git Tag。
- 将 `tools/anti_trick_gate_spec/` 中 3 个纯 stdlib 测试辅助迁入 `tests/support/`，删除整个 `anti_trick_gate_spec/` 与 13 个一次性演练/重放工具包、15 个死工具脚本及其自测。
- 将仍在用的测试夹具（Sina 财报快照、P4 夹具、DU4/DU11 夹具）从 `docs/plans/` 迁入 `tests/fixtures/`；删除 `docs/plans/`、`docs/implementation/`、`docs/handoffs/`、`docs/archive/`、`.planning/`、`artifacts/`、`delivery/`、`assurance/`、`archive/`、`web/`、`drills/`、`control/`、`.state/`、`logs/` 及根目录历史产物。
- 保留生产依赖项：`future_lake/`、`tools/dayu_sdk_bridge.py`、`tools/public_catalog.py`、`tools/run_source_system_tests.py`、CI 辅助、`benchmarks/narrative_document_types/`、`设计思想.md`、`llm-wiki.md`。
- 建立三文件 PWF：`AGENTS.md` + `STATUS.md` + `docs/ACTIVE_PLAN.md`。
- **验收**：`compileall`、`config_doctor --structure-only`、`secret_audit` 与迁移测试全绿。

### Wave 1：零调用死代码清理 + 打破运行时环依赖（~17–19K LOC）
- 删除 11 个死 `scripts/`、9 个顶层死模块、`catalog_storage/legacy_*` 及其传递死代码、`source_catalog` 中已退役 rollout/parity/governance 模块、死 Office 表格栈与死 `pdf_ocr_page_adapter`/`ocr_page_text`/`pdf_extract_v3`、`source_contract/compatibility.py` + v1 export、`automation` 死控制壳与兼容 shim；`t3_workspace` 迁入 `tests/`。
- 打破 3 个运行时环（`public_read` ↔ `document_browser_command`、`document_normalization` ↔ `parser_adapters`、`source_contract.cli` ↔ `app.cli`）和 `source_catalog/__init__.py` 35 模块 `TYPE_CHECKING` barrel 环。
- 精简 `layer_boundary_scan.py` 与过时边界测试。
- **验收**：受影响单测/契约测试 + `tools/run_source_system_tests.py` 通过。

### Wave 2A：跨仓解除镜像门禁（`revenue-forecast` & `investment-dashboard`）
- **`C:\Users\郑曾波\Projects\revenue-forecast`**：
  - `scripts/rf_forecast/sources/company_wiki_narrative_contracts.py`：`source_read_policy_sha256` / `expected_read_policy_sha256` 改为可选（存在时校验 64 位 hex，缺失时不阻断）。
  - `scripts/rf_forecast/catalog/report_catalog_research_identity.py`：移除对 CWP 3 个 `.py` 源码文件（`local_reconcile.py`、`source_query_cli.py`、`source_reader_cli.py`）的 AST/SHA-256/inode 探测，改为基于包版本/契约版本的稳定标识。
- **`C:\Users\郑曾波\Projects\investment-dashboard`**：
  - `backend/dashboard/adapters/cwp.py`：统一收敛至 `public_read.CatalogReadClient`，移除调 StockWiki `proof_cli` 生成 `verified_issuer_proof` 再让 CWP 重跑 PyMuPDF 的双重核验，以及 5 条冗余 CLI fallback。
- **验收**：RF 与 Dashboard 各自测试套件全绿，分别独立提交。

### Wave 2B：移除 CWP 内部过度门禁与 R7 违背门
- 移除 `local_reconcile` 阻断式下载扫描与 `acquisition.py` 反门禁逻辑；下载写盘单遍计算 SHA-256。
- 发行人校验前移到入库期，`public_canonical_browser` 不再在浏览时重跑 PyMuPDF。
- 删除 `document_understanding/statement_grammar/`（含 10.75 MB NLTK/Jieba 权重与 4096 字符硬截断）、`decision_dependencies/`（含 138 文件 `code_sha256`），移除 `py3langid` 误杀门与正则篡改 LLM 摘要，移除 `observability` FC-1301 与 `policy_2x`。
- **验收**：CWP + RF + Dashboard + `run_source_system_tests.py` 联调通过。

### Wave 3A & 3B：核心引擎瘦身（AUTO + Narrative/DU）
- **Wave 3A（AUTO 引擎）**：将 13 表 8 迁移 6 锁的 `automation/` 重构为 2 表（`summary_ledger` + `llm_usage_log`）+ 1 进程锁（`bg-summary-tick.lock`）+ 单文档内联 3 档降级（`minimax → glm-5.3-flash → mimo`）+ 短命 PyMuPDF 崩溃隔离子进程；移除 `incremental_run_receipt.py` 磁盘/inode 门与 `runs.jsonl` 冷却门；保持 `NarrativeArtifactStore` 与 `narrative-bundle/2.x..3.x` 100% 兼容。
- **Wave 3B（Narrative / DU 引擎）**：在 PDF 解析层保留 PyMuPDF span 字号/加粗/bbox；用 ~5–7K LOC 的 `narrative/` 取代 56.4K `document_understanding/` + `source_catalog[narrative]` 膨胀层（同时退役 `tools/document_understanding_benchmark/`、`tools/n4c_live_preflight.py`、`tools/import_reading_policies.py`），完整保留 RF 所需的多市场文档路由（A股/港股/SEC 10-K/10-Q/20-F/招股书/增发/IR/电话会/PPTX）、字号章节树、双语分栏序、表头/单位/脚注绑定、Q&A 配对、附注边界（T4）及 `citation_views`（`support_evidence_ids` + `context_evidence_ids`）。
- **验收**：离线回归套件 + RF 消费契约 + `run_source_system_tests.py` 全绿。

### Wave 4：存储、解析器、Facade 与 CLI 收敛（已完成 — `5f9cad5f`）
- 将全部核心目录、metadata assertion 与 `financial_statements/` SQLite DDL 统一归口至 `catalog_storage/schema_ddl.py`，消除 `source_catalog/store.py` 与 `financial_statements/schema.py` 的散落 DDL。
- 去重 `source_catalog/normalizer.py` 中重复的 Win32 Job Object 实现，统一复用 `process_tree.WindowsJob`（保留 Dayu 可选缓存与文本指纹状态机兼容）。
- 删除 Wave 3A/3B 之后残留的 16 个零调用孤儿模块（`layout_snapshots/`、`pdf_table_observations/`、`document_model/reading_identity.py`、`processing_demand.py`、`adapters/parity.py` 等，共 -2K 生产 LOC + 清理 5 个过时契约测试）。
- 保留面向 `revenue-forecast`、`filing-fetch`、`investment-dashboard`、`StockWiki`、`rfa` 的全部 11 个 console script 与 `-m` CLI 入口及 `runtime_journal` / `diagnostic_redaction.py`。
- **结果**：生产代码由 `178,960` LOC 降至 `95,484` LOC（`-46.6%`），全仓文件 `-90.9%`，体积 `-91.8%`，运行时环依赖 `0`，四仓离线验收全绿。

### Wave 5A & 5B：二次深审清理、去 R7 过度门禁与活跃核心去重（已完成）
- **Wave 5A-1（跨仓联动）**：
  - `C:\Users\郑曾波\Projects\investment-dashboard`（`78d260c` → 当前 `2bd9e4b`）：`backend/dashboard/adapters/narrative.py` 放宽 `source_read_policy_sha256` 为可选。
  - `C:\Users\郑曾波\Projects\filing-fetch`（`86f25e4` → 当前 `edd951e`）：与 CWP 双仓同步退役 `t3_workspace` & `ff-t3-receipt`（`-1,248` LOC，更新 `ratchet_baseline.json`）。
- **Wave 5A-2（`0b26f52c` — 死子系统与退役入口清理）**：删除 52 个零调用生产文件、`config/resource_budget.yaml` 及 32 个过时测试（含 `extraction_quality`、`collect-announcement`、`t3_workspace`、旧 `narrative_batch_engine` 与旧 `policy` 链；`-26,033` 行）。
- **Wave 5A-3（`be29b9c8` — R7 过度门禁与 6 个阻塞 Bug 修复）**：移除 OCR 二次字表重加载与过紧表示截断门，修复 `public_canonical_browser` CN USCC 走持久化 `SecurityMasterStore` 索引及 `acquisition_journal` 幂等结果修复等 6 处阻塞问题。
- **Wave 5B（`a2d538cf` — 活跃核心去重与冗余 I/O 消除）**：删除死模块 `catalog_storage/catalog_quality_reads.py`；消除 `normalizer.py` 二次全盘校验及 SEC/HK/Sina 财报二次 JSON 解析（`prevalidated_reports`）；统一 4 个 transcript 模块复用 `wire_json`、两套浏览器共享 `document_browse_projection` token/filter 工具、`store`/`reader` 共享 `catalog_status_counts`/`summarize_scan_runs`、`security_identity` 复用缓存 `_load_with_link_ids()` 并消除 `register_issuer_link_evidence` 二次扫盘、`scanner._merge_document_row` 去重与 `runtime_config`/`narrative_contracts`/`app/cli` 精简（24 文件净减 `-557` LOC）。
- **最终结果（2026-12-28 清理后）**：生产代码 **`79,834` LOC**（`src/company_wiki/` `303` 文件 `78,758` LOC + `scripts/` `6` 文件 `1,076` LOC，较基线 `178,960` 净减 **`-99,126` LOC / `-55.4%`**），全仓追踪 `1,192` 文件（`-92.5%`）/ `16.39 MB`（`-93.5%`），Tarjan 环依赖 **`0`**，`pytest --collect-only` 零错误，10/10 console scripts `--help` 通过，跨仓离线验收全绿。
- **可选后续（不阻断当前使用）**：如需进一步拆分 `source_catalog/` 内大型领域文件（`resolver.py` / `service.py` / `scanner.py` / `security_identity.py`），可在原主力机完成 `StockWiki` & `rfa` 联调后按单模块增量进行。

## 原主力机收尾核验（已于 2026-12-28 全部关闭）

原延后清单中的两仓联调与定时任务核验已全部完成并关闭（详见 `STATUS.md` 第 4 节）：
- **`StockWiki`**：跨仓契约核验通过且已完成本仓架构瘦身（`StockWiki@5ba0365`，0 环依赖，CI 全绿）。
- **`revenue-forecast-audit`（`rfa`）**：`ruff` + `mypy` + 全量离线 `pytest`（1,122 passed / 303 subtests）全绿，跨仓 `test_current_public_bundle_import.py`（v2 + v3）2/2 通过，真实中文年报 PDF `narrative-bundle/2.0` 回放导入零诊断通过。
- **定时任务与后台摘要 worker**：全部 4 个 Windows 计划任务与 `public_catalog.py` / `dayu_sdk_bridge.py` / `config_doctor.py` 核验通过，并根因修复了 `parse_worker.py` 在 Windows `cp936` 代码页下的 UTF-8 子进程输出编码缺陷。
