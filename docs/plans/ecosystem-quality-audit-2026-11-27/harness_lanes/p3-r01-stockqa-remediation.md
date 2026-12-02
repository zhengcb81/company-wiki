# P3-R01 · StockQAbyLLM Phase 1/2 遗留治本收口（并入 `P3-01` 整卡出口）

> **前置依赖**：必须先完成 [`P3-00`](p3-00-anti-trick-gate-v2.md) 并冻结 `anti_trick_gate_spec` v2.0.0。
> **规范基准**：全部技术与审计硬指标遵从 [p3-remediation-spec.md](../p3-remediation-spec.md)。本卡合并进入 `P3-01` 整卡收口，不另拆业务二次返工。

> 12 月 2 日第二批的 [SQA-G13（语言子项） · StockQA 检索语言](g8-stockqa-search-locale.md) 单独占用 `C:/Temp/s6a/qa-r01`。整卡继续引用该切片的红绿和最终源码，统一规范与其余事项仍由原 owner 负责。

## 一、工区、基线与写入边界

- **所属仓库**：`StockQAbyLLM`（`C:/Users/郑曾波/Projects/StockQAbyLLM`）
- **参考审计基线**：`latest@df1a38148`（及在途切片 `qa-pq@174fa7c`、`qa-mp@97adda5`，后者已破 `AT-01` 并修尾栈/stderr 流/坏 checkpoint；实际开工基于总控合并后的最新 `P3-01` 集成分支）
- **允许写入范围**：
  - 本仓 `anti_trick_gate_spec/` 同步副本、`ratchet_baseline.json`、`test_policy.json`、`tests/contract/test_anti_trick_gates.py`、`tests/contract/test_redaction_compliance.py`、`tests/contract/test_rollover_durability.py`
  - 日志/脱敏/错误链/子进程传输模块：`src/utils/logger.py`、`src/utils/execution_feedback.py`、4 个裸 logger 消费模块、3 处 `subprocess.run` 封装、`src/runners/async_llm_provider.py`、`company_recovery_evidence.py`（或等价恢复证据模块）、`scripts/security_scan.py`
  - 19 处多行静默 `except Exception` 清理、`pyproject.toml` / `.github/workflows/*.yml` / `.githooks/pre-push`、`tests/composition/` 回归 CI 纳入配置
  - `docs/plans/s6-p3-01-stockqa/review/p3-r01/`
- **禁止触碰（保护路径）**：
  - 严禁与在途 [`P3-01D`](p3-01d-stockqa-company-model-orchestration.md)（`LLMRunner._run_single_company`）及 [`P3-01E`](p3-01e-stockqa-wheel-owner-acceptance.md) 冲突覆盖其业务语义；严禁改写历史费用台账、F4 原作业回执 schema 或发起任何真实 LLM/网络调用。

## 二、逐项治本施工要求（禁止打补丁）

1. **同步 `P1-00 v2` 与零松弛基线（`RC-02`）**：
   - 全量同步 v2.0.0 门禁包及 `spec_manifest.json`；收紧 `ratchet_baseline.json`（清零全部 **106 个 `AT-11` 松弛槽位**，升级 `s6-static-baseline/2`，`cycle_node_count == 0`、`cycle_edge_count == 0`）；将 `--machine-entry` 从仅 1/15 补全至全部机器协议入口。
2. **根治标准 `logging` 黑洞与持久化缺口（`RC-06` / `RC-07`）**：
   - 撤销 `src/utils/logger.py:609` 的无条件 `propagate = False`，以统一包根 logger 绑定轮转文件 Handler（含写入后 `os.fsync()`）；
   - 将 4 个裸 logger 模块（`quick_scan_owner_research.py:40`、`quick_scan_work_decision_authority.py:28`、`quick_scan_owner_budget_permissions.py:34`、`config_provider.py:75`）纳入根包日志桥（零黑洞、零未脱敏 `lastResort`）；
   - 将 `execution_feedback.py:19` 的相对路径 `Path("logs")` 改为显式根路径注入（缺配按部署目录解析，不依赖 CWD）；
   - 补齐 `execution_feedback.py:56` 非 HTTP URL userinfo（`postgresql://`/`redis://`/`socks5://`/`wss://`/`ftp://`）等脱敏规则，100% 通过 32 向量合规套件。
3. **根治子进程 `stderr` 丢弃、异步吞错、上下文断链与漏网入口（`RC-03` / `RC-07`）**：
   - 抽取单一有界 subprocess 执行辅助器，替换 3 处丢弃 `completed.stderr` 的调用点（`quick_scan_owner_refresh.py:175-198`、`quick_scan_refresh_consent.py:136-149`、`quick_scan_subject_owner.py:53-76`），失败与异常均记录脱敏截断后的 `stderr` 与退出码；
   - 修复 `async_llm_provider.py:520-535` 的 `asyncio.gather(..., return_exceptions=True)`，显式检查 `isinstance(item, BaseException)` 并记录脱敏错误与上下文，严禁静默转 `[]`；
   - 修复 `llm_runner.py:2666-2682`（→ `company_recovery_evidence.py:130-143`）补传 `logger`/`references`/`run_id`/`attempt_id`；
   - 清零全仓 **19 处多行静默 `except Exception`**；
   - 将已注册 `[project.scripts]` `security-scan`（`scripts/security_scan.py`）接入统一预导入 `cli_bootstrap`（过 `AT-14`）。
4. **收回 24 个被迁出 CI 的核心测试文件（`RC-04`）**：
   - 将迁至 `tests/composition/` 并被剔出 `testpaths`/`test_policy.json` 的 **24 个核心测试文件**（含 `test_owner_continuation_v15.py`、`test_owner_exposure_real_migration.py`、`test_saved_research_publication.py`、`test_ready_checkpoint_freshness.py` 等）重新纳入默认 CI 收集与 `s6-test-policy/2`（仅真正需付费/外网的单项可标 `@pytest.mark.live`，严禁整目录外迁），锁定 `min_ci_executed_cases`。
5. **补全 CI 静态检查链与 B-04 Win32 无弹窗（`RC-05` / `RC-08`）**：
   - CI 与本地等价脚本/pre-push 新增全规则 `ruff check`、`python -m compileall -q`、扩满 `mypy` 覆盖 `src/` + `main.py` + `main_with_llm.py` + `scripts/`、独立门禁扫描与双平台 `coverage --repo-root .`；
   - B-04 接入 `fixtures.py v2` 的 `assert_no_new_console_windows`、真双 OS 进程并发轮转（R04）与双只读故障（R05）。
6. **运行时业务门禁去除与放松（19 条 → `10 REMOVE` / `5 RELAX` / `4 KEEP`，逐行详表见 [p3-runtime-gate-relaxation.md](../p3-runtime-gate-relaxation.md#m10-stockqabyllmqa-mp97adda57c-双核-originmasterdf1a38148--19-条10-remove--5-relax--4-keep)）**：
   - **先松根因 `SQA-G11`**：解除 `budget_journal.py:190-198` / `uncertain_budget_repo.py` / `quick_scan_external_journal.py:306-332` 中单条未计价/未知尝试引发的**全公司全局预算锁死**与 `BudgetPolicyConflict`（改以单条 `reserved_cost_micros` 保守占位＋单条 `uncertain` 防重派，只要 `spent+reserved+attempt <= max_cost` 放行其余任务并允许上调 `max_cost`）。
   - **整链拆除 10 条 `REMOVE`（与 `P3-R03` StockWiki / `P3-R06` IQS 同步）**：`SQA-G01`（`rc1_`/`rc2_` 同意链）、`SQA-G02`（`wdg1_` 工作决策与封存授权链）、`SQA-G03`（报价前 StockWiki 权限子进程）、`SQA-G04`（`llm_runner.py:1816-1845` `spend_authorization.json` exit 2 预检）、`SQA-G05`（4 子进程两阶段准入）、`SQA-G06`（每 POST 双子进程权限/参数重检，恢复主备模型切换）、`SQA-G07`（19 字段手工续跑与硬编码 MiMo-only）、`SQA-G08`（强制 v3 `c06_authority` 与 `subject_dispatch_receipt`）、`SQA-G09`（`work_record_audit.py` 启动全量 15 表重哈希迁至只读 doctor）、`SQA-G10`（`llm_config.py`/`quick_scan_search_policy.py` 闭集合、`storage_rights.confirmed`/`cost_bound_verified`/1..20 域名绑定）。
   - **放松其余 4 条 `RELAX`**：`SQA-G12`（`llm_apis.json` 声明 `protocol`/`capabilities` 去硬编码 MiMo/DeepSeek 模型白名单）、`SQA-G13`（删 500 字/30k 静默裁证据与 32k token/30 题硬限）、`SQA-G14`（解耦 `pack_size`/`max_output_tokens`/`batch-file --require-search` 与治理参数，支持直接从 SQLite 恢复已付费答案）、`SQA-G15`（`<think>` 剥入 `reasoning_content`、缺 `x-request-id` 或 `search_verified=False` 保留已付费 200 答案体）。
   - **必须保留（配反例测试）**：`SQA-G16`（原子费用/请求/预付配额上限）、`SQA-G17`（单次发包许可/单条 `uncertain` 防重派/租约栅栏）、`SQA-G18`（凭据入配置/MCP 防泄露与路径穿越）、`SQA-G19`（缺密钥/跨公司 `scope_id`/非有限数）。

## 三、分步施工检查点与必跑验收命令

> **严格按 4 步推进（详见 [p3-runtime-gate-relaxation.md](../p3-runtime-gate-relaxation.md#七旧门禁测试处置铁律4-阶段分步检查点与-runtime_gate_evidencejson-机检协议)）**：**Step 1** 在 `base_sha` 写 `tests/contract/test_runtime_gate_relaxation.py` 冻结 `red_freeze.json`（覆盖 `SQA-G01..G15` 误拒 RED + `SQA-G16..G19` 反例 GREEN）→ **Step 2** 先按 6.1 改 `SQA-G11` 再按 5.1 链 1 切除 `SQA-G01..G10`（Stage 1 兼容忽略老参数，Stage 3 彻底删废文件）并跑下方零残留 `git grep` → **Step 3** 按 7.1 原地反转/替换旧门禁单测（附映射表）并产出 `runtime_gate_evidence.json` → **Step 4** 独立审查员冷复跑全部命令。

```powershell
# A. 运行时门禁回归 + 零残留机检（Stage 3 收口必须 0 命中）
pytest -q tests/contract/test_runtime_gate_relaxation.py
git grep -n -E "_spend_authorization_preflight|refresh_consent_deployment_required|owner_refresh_guard_rejected|subject_dispatch_receipt_missing_before_post|budget_reconciliation_required|owner_exposure_supported_carrier_required|saved_research_publication_capability" -- src/  # 必须 0 命中

# B. 开发态门禁、静态链、脱敏/轮转与覆盖
python -m anti_trick_gate_spec verify-manifest --spec-dir <spec_dir> --expected-version 2.0.0
ruff check src main.py main_with_llm.py scripts tests
python -m compileall -q src main.py main_with_llm.py scripts
mypy src main.py main_with_llm.py scripts
python -m anti_trick_gate_spec scan --root . --pyproject pyproject.toml --source src --source scripts --baseline ratchet_baseline.json --strict --no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14
python -m anti_trick_gate_spec baseline-diff --old <prev_baseline.json> --new ratchet_baseline.json
python -m anti_trick_gate_spec ci-contract --root . --config ci_contract.json
pytest -q tests/contract/test_redaction_compliance.py tests/contract/test_rollover_durability.py tests/contract/test_anti_trick_gates.py
# 双平台（Ubuntu + Windows）执行 pytest --s6-evidence ... 后运行：
python -m anti_trick_gate_spec coverage --revision <HEAD> --repo-root . --platform linux --platform windows --policy test_policy.json linux_inv.json linux_exec.json win_inv.json win_exec.json
```

**硬指标**：`internal_import_edges > 0`；`baseline_slack == 0`；`AT-11/AT-13/AT-14 == 0`；`32/32` 脱敏向量 0 泄露；`R01–R05` 全绿；`tests/composition/` 24 文件回归 CI；运行时门禁 `removed=10, relaxed=5, kept=4, new_unjustified=0` 且零残留 `git grep == 0`；Windows 新增可见窗口 `== 0`。

## 四、独立审查与交接

- 独立审查员在冻结 `HEAD` 上冷复跑全部命令并逐条核验规格书 `IR-01` ~ `IR-12`（重点抽查 `SQA-G11` 预算占位 SQL、零残留 `git grep == 0`、旧门禁单测反转映射表、`tests/composition/` 未缩水、`subprocess.stderr` 真落盘、4 模块日志真进入轮转文件）。
- 在 `docs/plans/s6-p3-01-stockqa/review/p3-r01/` 交付 `handoff.md`、`handoff.json`、`runtime_gate_evidence.json`（含 `red_freeze.json`）与经 `anti_trick_gate_spec review --revision <HEAD> --root . --gate-evidence <path> <receipt>` 验证为 `0` 的 `review_receipt.json`。
