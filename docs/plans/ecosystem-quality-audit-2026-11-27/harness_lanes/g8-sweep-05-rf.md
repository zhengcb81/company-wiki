# 整仓清零施工卡 · revenue-forecast（RF 剩余 10 条门禁一次性清零 → 14/14）

> 全局执行、分级审查与回执复用统一遵循 [S6 总控规则（SSOT）](../priority-and-dispatch-20261202.md#模块提交与批次发布)，本卡不重复粘贴总规。

## 派工（1 仓 = 1 卡 = 1 PR）

- **模块与正式分支 / 基线**：`revenue-forecast` / `main` / `d78783697`（`RF-G04, G08, G09, G10` 已并线，本卡清完即达 **14/14 G8 整仓清零**）
- **独立工区与分支**：`C:/Temp/s6a/sweep-rf`（分支 `codex/g8-sweep-rf`）
- **本卡清零 Gate ID 清单（6 `REMOVE` + 4 `RELAX`，全单仓零跨仓写依赖）**：
  - **`REMOVE`（免独立审查 Agent）**：
    1. **`RF-G01`** — `scripts/rf_forecast/catalog/report_catalog_research_publication.py` (`_review`, `import_research_publication`)：`publication-review.json` 降为可选附属元数据（缺或坏标 `review_status="unreviewed"`），删 `<=64` 步数硬限。**回归**：80 步无 `publication-review.json` 顺利入库。
    2. **`RF-G02`** — `report_catalog_research_publication.py:292-295` (`_budget_and_events`)：删除 `new_source_downloads == 0 and paid_external_model_calls == 0` 禁令，改核实际消耗 `<= configured_limit`（有配置时）并透明记账。**回归**：`downloads=2, paid_llm_calls=4` 在预算内入库成功。
    3. **`RF-G03`** — `catalog/report_catalog_research_capture.py`：删单文件 8 MiB / 总证据 32 MiB / 10 万节点 / depth 64 / 512 事件硬限与二次全量重读 `recheck()`，JSONL 流式单遍算 SHA。**回归**：1,000 行事件与 12 MiB 结果 JSON 入库成功。
    4. **`RF-G05`** — `catalog/report_catalog_source_alias.py:119-120` (`_assert_proof_pathless`)：改迭代栈遍历，删 `depth <= 24` 硬限。**回归**：40 层嵌套合法 proof 无异常。
    5. **`RF-G06`** — `catalog/report_catalog_rf_job_import.py:106-144` (`validate_source_export`)：删 8 MiB 上限，闭集合改必需子集校验，允许非空 `evidence_spans` 与扩展字段。**回归**：10 MiB 含扩展键与非空 spans 的 CWP 导出包导入成功。
    6. **`RF-G07`** — `catalog/report_catalog_research_publication.py` & `report_catalog_filesystem.py`：删除硬编码单次历史文件 `web-capture-q3-2026` / `annual2025-source-record.json` 恢复分支，改通用 `source_evidence` 清单绑定。**回归**：无 `q3-2026` 文件的 FY2026 Q1 出版入库成功。
  - **`RELAX`（最多 1 轮 P0/P1 独审）**：
    7. **`RF-G11`** — `contracts/document.py`、`evidence.py`、`source_clock.py`：UTC 时钟加 ±24h 边界容差（彻底解决北京时间 00:00–08:00 触发 `source_clock_conflict`）；无发布日期标 `availability_status="unknown"`（0 新鲜度分）；外部基准源无 CWP capture 标 `unverified_external` 不阻断。**回归**：`2026-04-01T17:00:00Z` 配 `2026-04-02` 本地日 + 无日期 IR 稿通过（仍拦截严格大于 `as_of_date` 的未来泄露，保 `RF-G17`）。
    8. **`RF-G12`** — `engine/research/targets.py` (`validate_management_target_coverage`)：缺失沟通类别记 `not_checked`；`not_available` 仅需非空 `rationale`，`search_event` 哈希回执改可选。**回归**：A 股 `investor_day="not_available"` 无 `search_event` 通过。
    9. **`RF-G13`** — `engine/research/coverage.py` (`validate_research_coverage`)：缺研究维度填入既有 `gap_messages`（`not_checked`）；上下文未入公式参数记 `unmodeled_parameter_ids` 不崩溃。**回归**：4 维度 + 1 行业基准参数顺利算出。
    10. **`RF-G14`** — `contracts/company_wiki_original.py`、`sources/company_wiki_source_v2.py`、`company_wiki_narrative_contracts.py`：CWP 候选/清单/bundle 全部改必需子集校验；内部受信任 CWP CLI 读取信任已验 `read_receipt` 免整文件重哈希（保留 `--reverify-bytes` 显式复核）。**回归**：CWP 候选含扩展字段免重哈希通过。
- **保留防线（`KEEP`，不可破坏）**：`RF-G15..G18`（未确认外部效果不盲目自动续跑、路径 containment/幂等异载荷冲突/花费上限、有限数/非负收入/输入哈希绑定/严格 `> as_of_date` 未来泄露、只读 `--owner-root` 禁写）。
- **范围防火墙**：只改上述 10 条门禁与对应测试；严禁顺手碰 `P3-R04` 的 `package-dir` 导入图、脱敏或 `tools/` 补日志。

## 实施与验证

1. 同一分支连续改完 10 条，**免切旧版录 RED**，直接写新版正向与 `KEEP` 反例回归（离线零外网、零付费、统一 UTF-8）。
2. 开发快检：`python .github/scripts/ci_scope.py test --base main` + `ruff check` + 本卡修改测试文件。
3. 分级审查：6 条纯 `REMOVE` 免独审；对 4 条 `RELAX`（`RF-G11..G14`）做 **最多 1 轮 P0/P1 独审**（P2/P3 不打回）。
4. 合并前双平台全量（1 次）：在最终冻结分支手动触发 1 次 [`quality.yml`](https://github.com/zhengcb81/revenue-forecast/blob/main/.github/workflows/quality.yml)（Python 3.12 Windows + Ubuntu 全绿），PR 正文贴 Gate 表即合入，**合完不另开文档 PR**。

## PR 即回执

| Gate ID | 裁决 | 改造要点与反例 | 回归测试节点 |
|---|---|---|---|
| `RF-G01..G03,G05..G07` | `REMOVE` | 逐条填改造要点 | `<pytest 节点>` |
| `RF-G11..G14` | `RELAX` | 逐条填改造要点与反例 | `<pytest 节点>` |
