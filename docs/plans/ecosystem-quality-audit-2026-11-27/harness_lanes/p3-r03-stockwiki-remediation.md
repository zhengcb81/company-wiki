# P3-R03 · StockWiki Phase 1/2 遗留治本收口（并入 `P3-03` 整卡出口）

> **前置依赖**：必须先完成 [`P3-00`](p3-00-anti-trick-gate-v2.md) 并冻结 `anti_trick_gate_spec` v2.0.0。
> **规范基准**：全部技术与审计硬指标遵从 [p3-remediation-spec.md](../p3-remediation-spec.md)。本卡合并进入 `P3-03` 整卡收口（**无远端仓**，以本地等价质量门禁 + 原生 Windows/Linux 复验 + 独审回执为准）。

> 12 月 2 日第二批的 [SW-G12（品质标记子项） · StockWiki 兼容新来源标记](g8-stockwiki-quality-flags.md) 单独占用 `C:/Temp/s6a/sw-r03`。整卡继续引用该切片的红绿和最终源码，统一规范与其余事项仍由原 owner 负责。

## 一、工区、基线与写入边界

- **所属仓库**：`StockWiki`（`C:/Users/郑曾波/Projects/StockWiki`，本地主线 `master@3e0c0f37f` 及总控合并 `P3-03B`/`P3-03C` 后的最新整卡基线）
- **允许写入范围**：
  - 本仓 `anti_trick_gate_spec/` 同步副本、`ratchet_baseline.json`、`test_policy.json`、`tests/contract/test_anti_trick_gates.py`、`tests/contract/test_redaction_compliance.py`、`tests/contract/test_rollover_durability.py`、B-04 并发测试
  - `stockwiki/research_feedback.py`、`stockwiki/remediation.py`（仅脱敏异常消息，不破坏 `P3-03C` 接口）、`stockwiki/ui.py`、`observe_cli` 定义模块、4 处 `return ""/0` + 18 处多行静默吞错所在模块
  - 根 CLI / `pyproject.toml` / `.github/workflows/*.yml` / 本地统一质量脚本 `scripts/run_quality_gate.py` 与 `.githooks/pre-push`
  - `docs/plans/s6-p3-03-stockwiki/review/p3-r03/`
- **禁止触碰（保护路径）**：
  - 严禁与在途 [`P3-03C`](p3-03c-stockwiki-wiki-regeneration.md) 冲突覆盖 `remediate_findings` 重生成语义；严禁触碰真实公司资料库、真实 SQLite 与生产备份目录。

## 二、逐项治本施工要求

1. **同步 `P1-00 v2` 与清零 98 槽 `AT-11` 松弛 + 22 处静默吞错（`RC-02` / `RC-03`）**：
   - 同步 v2.0.0 与 `spec_manifest.json`；收紧 `ratchet_baseline.json`（清零 **98 个 `AT-11` 松弛槽位**，纳入 Phase 3 新增 58 文件），通过 `--no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14`；
   - 逐一修复逃过旧扫描的 **4 处 `return ""`/`return 0`** 与 **18 处多行静默 `except Exception`**；
   - 消除 `stockwiki/ui.py:54` 跨模块导入 4 个私有 helper（改为调用所属模块公开只读接口）。
2. **修复 `observe_cli` 默认静默告警与脱敏缺口（`RC-06` / `RC-07`）**：
   - 将 `observe_cli` 的默认参数从 `machine_error=True` 改为显式由各入口按真实协议声明（`machine_error=False` 为默认，仅实际向 stderr 输出整份机器 JSON 的入口显式传 `True` 且仅在成功输出机器 JSON 时抑制人类告警），恢复 25/28 CLI 的双失败 stderr 告警能力；
   - 修复 `stockwiki/remediation.py:98,103,197` 中直接拼入未脱敏 `{exc}` 的问题，统一经脱敏函数处理；
   - 补齐 `research_feedback.py:116` 的非 HTTP URL userinfo 等脱敏规则，100% 通过 32 向量合规套件与 `R01–R05`。
3. **纳管 28 个游离的 `interop/test_c06_*.py`（`RC-04`）**：
   - 将位于 `test_policy.json` `roots:["tests"]` 之外的 **28 个 `interop/test_c06_*.py`** 纳入 `s6-test-policy/2`（加入 `roots` 由 CI/本地门禁正式收集运行，或在 `excluded_test_dirs` 登记跨仓依赖原因并给出独立 C06 组合门禁与锁定上限，禁止静默游离），锁定 `min_ci_executed_cases`。
4. **终结“无远端幽灵 CI”，落地全量本地等价门禁（`RC-05`）**：
   - 新建 `.githooks/pre-push` 与 `scripts/run_quality_gate.py`，并与 `.github/workflows/ci.yml` 保持完全一致：全规则 `ruff check`（含 11 个根 `dashboard_*_cli.py`，不再仅 `F/I/W`）、`python -m compileall -q`、全包 `mypy`（清零当前 0% 覆盖）、独立 `scan --strict --no-slack`、脱敏+轮转合规套件、`AT-12 v2` 覆盖聚合。
5. **B-04 替换进程内线程为真双 OS 进程并发（`RC-08`）**：
   - 将当前使用 `ThreadPoolExecutor(2)` 冒充并发轮转的测试替换为 `fixtures.run_multiprocess_rotation_race()`（真实 2 个 OS 进程），并补齐 Windows `assert_no_new_console_windows`（新增可见窗口 `== 0`）。
6. **运行时业务门禁去除与放松（20 条 → `12 REMOVE` / `5 RELAX` / `3 KEEP`，逐行详表见 [p3-runtime-gate-relaxation.md](../p3-runtime-gate-relaxation.md#m07-stockwiki3e0c0f37f--20-条12-remove--5-relax--3-keep)）**：
   - **彻底去除 12 条 `REMOVE`（与 `P3-R01` StockQA / `P3-R06` IQS 同步）**：`SW-G01`（`quick_scan_refresh_approval.py` `isatty()` 终端确认 #1）、`SW-G02`（`quick_scan_refresh_delegation.py` 委托/撤销 JSON 链）、`SW-G03`（`quick_scan_work_decision_owner.py:378-379` `isatty()` #2 + 24h 工作委托）、`SW-G04`（`quick_scan_saved_research_publication.py:170` 默认禁用保存研究发布与一次性能力 JSON）、`SW-G05`（`quick_scan_qualification_review.py` `isatty()` #3 + 过期白名单 + 32 KiB 限）、`SW-G06`（`quick_scan_refresh_records.py` 512 条/64 MiB 永久瘫痪限 + 崩溃死锁 `O_CREAT|O_EXCL` 改 OS 内核锁）、`SW-G07`（32 快照/16 MiB/1h 硬过期）、`SW-G08`（`dashboard_issuer_proof.py` 64 KiB / 1 MiB / `MAX_JSON_DEPTH=6`）、`SW-G09`（引用/绑定/主体小字节字数限）、`SW-G10`（5000 行/8 MiB/512 KiB/512 题硬限）、`SW-G11`（只读改 WAL 事务快照不因并发写中止）、`SW-G12`（`_source_reader_v2_wire.py`/`_narrative_bundle.py` 闭集合重哈希与封闭 `quality_flags`）。
   - **大幅放松 5 条 `RELAX`**：`SW-G13`（部分评估登记记 `coverage_status="partial"`）、`SW-G14`（允许无 CWP 引用临时主体以 `provisional_binding` 绑定）、`SW-G15`（`quick_scan_import.py` 允许扩展字段与非空 `extensions`）、`SW-G16`（`quick_scan_freshness.py` 路由指纹变动不失效答案、缺发布日回退 `observed_at`、规则支持 `allow_stale=True`）、`SW-G17`（批量刷新分流 `planned`/`skipped_entities` 不因 1 家拖死全批）。
   - **必须保留（配反例测试）**：`SW-G18`（`cost_cap_micros` 费用天花板）、`SW-G19`（载荷哈希防篡改/防自授正式信任/跨公司覆盖绑定）、`SW-G20`（路径穿越与 symlink 逃逸）。

## 三、分步施工检查点与必跑验收命令

> **严格按 4 步推进（详见 [p3-runtime-gate-relaxation.md](../p3-runtime-gate-relaxation.md#七旧门禁测试处置铁律4-阶段分步检查点与-runtime_gate_evidencejson-机检协议)）**：**Step 1** 在 `base_sha` 写 `tests/contract/test_runtime_gate_relaxation.py` 冻结 `red_freeze.json`（覆盖 `SW-G01..G17` RED + `SW-G18..G20` KEEP GREEN）→ **Step 2** 按 5.1 链 1（Stage 1 除 `isatty`/默认禁发布，Stage 3 删废弃委托链）与 6.5 OS 内核锁改造并跑零残留 `git grep` → **Step 3** 按 7.1 反转/替换旧单测（附映射表）并产出 `runtime_gate_evidence.json` → **Step 4** 独立审查员冷复跑全部命令。

```powershell
# A. 运行时门禁回归 + 零残留机检（Stage 3 收口必须 0 命中）
pytest -q tests/contract/test_runtime_gate_relaxation.py
git grep -n -E "isatty\(|saved_research_publication_default_disabled|refresh_record_retention_limit|MAX_JSON_DEPTH\s*=\s*6|snapshot_retention_limit|extensions_must_be_empty" -- stockwiki/  # 必须 0 命中

# B. 开发态门禁、静态链、脱敏/轮转与无远端等价本地门禁
python -m anti_trick_gate_spec verify-manifest --spec-dir <spec_dir> --expected-version 2.0.0
ruff check stockwiki scripts dashboard_*_cli.py tests
python -m compileall -q stockwiki scripts
mypy stockwiki
python -m anti_trick_gate_spec scan --root . --pyproject pyproject.toml --source stockwiki --baseline ratchet_baseline.json --strict --no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14
python -m anti_trick_gate_spec baseline-diff --old <prev_baseline.json> --new ratchet_baseline.json
python -m anti_trick_gate_spec ci-contract --root . --config ci_contract.json
pytest -q tests/contract/test_redaction_compliance.py tests/contract/test_rollover_durability.py tests/contract/test_anti_trick_gates.py
python scripts/run_quality_gate.py
```

**硬指标**：本地等价质量门禁 + 原生 Windows/Linux 全量测试通过；`baseline_slack == 0`；`AT-11/13/14 == 0`；`32/32` 脱敏 0 泄露；真双 OS 进程 `R04` 与 Win 无弹窗全绿；28 个 C06 测试全部受 `AT-12 v2` 纳管；运行时门禁 `removed=12, relaxed=5, kept=3, new_unjustified=0` 且 `stockwiki/` 内 `isatty` 命中 `== 0`。

## 四、独立审查与交接

- 独立审查员在冻结本地 `HEAD` 上冷复跑 `scripts/run_quality_gate.py` 与全部命令，逐条核验 `IR-01` ~ `IR-12`（重点确认 3 处 `isatty()` 与 `O_CREAT|O_EXCL` 崩溃死锁彻底清零、旧单测反转映射表真实、非线程冒充双进程、25/28 CLI 双失败告警恢复、`remediation.py` 零明文 `{exc}`）。
- 在 `docs/plans/s6-p3-03-stockwiki/review/p3-r03/` 交付 `handoff.md`、`handoff.json`（含 `source_tree`）、`runtime_gate_evidence.json`（含 `red_freeze.json`）与经 `review --gate-evidence` 验证为 `0` 的 `review_receipt.json`。
