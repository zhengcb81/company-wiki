# P3-R10 · revenue-forecast-audit 第一梯队返工卡（根治 P0 折行明文泄露与幽灵 CI）

> **优先级**：**P0（第一梯队）**。尽管 `P3-10` 曾标完成 `7c37e5f0f`，但审计证实 `rf_audit/core/redaction.py:15-16` 存在 **P0 明文凭据泄露**（`Authorization: Bearer\r\n\t<tok>` 与 `Basic\r\n  <tok>` 第二行完整泄露）、关单仍留 4 槽松弛、**无远端仓幽灵 CI + 残缺 `pre-push`**、`feedback_owner` 仍向 `stdout` 打印错误 JSON、`audit_adoption_replay.py` 零日志。
> **前置依赖**：必须先完成 [`P3-00`](p3-00-anti-trick-gate-v2.md) 并冻结 `anti_trick_gate_spec` v2.0.0。
> **规范基准**：遵从 [p3-remediation-spec.md](../p3-remediation-spec.md)。本仓无 Git 远端，以全等价本地质量门禁 + 原生复验 + 独审回执为准。

> 12 月 2 日第二批的 [RFA-G05 · Audit 长、深证据定位](g8-audit-evidence-pointer.md) 单独占用 `C:/Temp/s6a/rfa-r10`。整卡继续引用该切片的红绿和最终源码，统一规范与其余事项仍由原 owner 负责。

## 一、工区、基线与写入边界

- **所属仓库**：`revenue-forecast-audit`（`C:/Users/郑曾波/Projects/revenue-forecast-audit`，本地主线 `main@7c37e5f0f`）
- **建议独立工区与分支**：`C:/Temp/s6a/rfa-r10`，分支 `codex/s6-p3-r10-audit-remediation`
- **允许写入范围**：
  - 本仓 `anti_trick_gate_spec/` 同步副本、`ratchet_baseline.json`、`test_policy.json`、`tests/contract/*`
  - `rf_audit/core/redaction.py`、`diagnostics.py`、`feedback_owner.py`、`audit_run.py`、`tools/audit_adoption_replay.py` 及 `tools/` 15 文件
  - `pyproject.toml`、`.github/workflows/ci.yml`、本地统一质量脚本 `scripts/run_quality_gate.py` 与 `.githooks/pre-push`、B-04 测试
  - `docs/plans/s6-p3-10-audit/review/p3-r10/`
- **禁止触碰（保护路径）**：
  - 严禁破坏 7 步审计工作流语义、已有审计收据格式或发起真实 LLM 审查调用。

## 二、逐项治本施工要求

1. **立即根治 P0 折行明文凭据泄露与 0.25s 极短锁超时（`RC-06` — P0）**：
   - 修复 `rf_audit/core/redaction.py:15-16`：允许 `Authorization` / `Bearer` / `Basic` 与凭据之间跨物理折行（`[\r\n]+[ \t]+`）及 repr 转义折行（`(?:\\r|\\n)+[ \t\\t]+`），彻底消除 `V07`/`V08`/`V09`/`V10`/`V12`/`V14` 泄露，100% 通过 32 向量脱敏合规套件且 4 正例零误伤；
   - 将 `diagnostics.py:37` 硬编码 `0.25s` 锁超时提升至可配置且默认 `>= 2.0s`，通过 `R01–R05` 轮转持久化套件。
2. **修复 `feedback_owner` 错误打 `stdout`、`audit_run` 压制告警与 `audit_adoption_replay` 零日志（`RC-03` / `RC-07`）**：
   - 修复 `feedback_owner.py:85-93`：禁止将错误 JSON 打印到 `stdout`（绕过旧版仅查 `except` 块内的检查），改为走约定错误通道并附带脱敏后的结构化诊断原因；
   - 修复 `audit_run.py:206,215` 对 5 个动作静默压制双失败告警的问题（交由日志器自负告警）；
   - 将已列入 `MACHINE_ENTRIES` 的 `tools/audit_adoption_replay.py` 及 `tools/` 下其余活跃入口全部纳入 `cli_bootstrap` 与静态扫描（过 `AT-14`）。
3. **同步 `P1-00 v2`、收紧 4 槽松弛并终结“幽灵 CI”（`RC-02` / `RC-05`）**：
   - 同步 v2.0.0 与 `spec_manifest.json`；收紧 `ratchet_baseline.json` 清零 **4 个 `AT-11` 松弛槽位**（纳入 Phase 3 新增 120 文件与 `tools/` 15 文件），通过 `--no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14`；
   - 彻底替换仅跑 `pytest -q tests/contract -m "not e2e_offline"` 的残缺 `.githooks/pre-push`：新建全等价 `scripts/run_quality_gate.py` 并由 `pre-push` 与 `.github/workflows/ci.yml` 共同调用——涵盖全规则 `ruff check`（废除 `--select E9`）、`python -m compileall -q`、扩满 `mypy`（覆盖 `src/` + `skills/` 159 文件 + `tools/`）、独立 `scan --strict --no-slack`、脱敏+轮转套件、全量单元测试与离线 E2E（过 `ci-contract`）。
4. **补齐 B-04 `ThreadingHTTPServer` 与 Win32 无弹窗（`RC-08`）**：
   - B-04 接入 `fixtures.LocalLoopbackStub`（`127.0.0.1:0`）、真双 OS 进程并发轮转（R04）与 Windows `assert_no_new_console_windows`（新增可见窗口 `== 0`）。
5. **运行时业务门禁去除与放松（13 条 → `6 REMOVE` / `4 RELAX` / `3 KEEP`，逐行详表见 [p3-runtime-gate-relaxation.md](../p3-runtime-gate-relaxation.md#m06-revenue-forecast-audit7c37e5f0f--13-条6-remove--4-relax--3-keep)）**：
   - **彻底去除 6 条 `REMOVE`**：`RFA-G01`（`review/evidence/definitions.py:35-43,117-135` 解除 `1 MiB` 单文件/8 MiB 总上限且**禁止调用方调高**的硬限，默认全部改 `None`）、`RFA-G02`（`summary_review_contracts.py` 等全部 8/16 MiB、4096 行、16384 引用硬限改 `None` 完整落盘）、`RFA-G03`（`pool/contracts.py:73-88` 删 64 KiB 观测 / **256 KiB 池状态** / 256 字 / 16 引用硬限）、`RFA-G04`（`blob_store.py:91` 删 4,096 文件瘫痪上限与非普通杂项报错，改哈希前缀分桶按需 stat）、`RFA-G05`（`audit_contracts.py:106-116` 删 JSON pointer 4096/128 硬限）、`RFA-G06`（`execution_request.py:155-200` 去 3 适配器白名单与 FF 闭集合校验，未知项改 `unmapped` 诊断）。
   - **大幅放松 4 条 `RELAX`**：`RFA-G07`（`capture/request.py:5-6` stdout/stderr 全量流式落盘免 1 MiB 截断引发 `output_complete=False` 连锁拒收，取消 4 MiB 输入冻结限）、`RFA-G08`（允许模板收紧 cap，未知键与非 pin 配置指纹漂移降诊断告警）、`RFA-G09`（`numeric_audit.py:82-86` 空数值账本返 `NOT_APPLICABLE` 不崩溃）、`RFA-G10`（`observability/packet.py:129-145` 坏可选 `.ready` 告警后直接消费完整包体）。
   - **必须保留（配反例测试）**：`RFA-G11`（凭据入请求/argv 防护）、`RFA-G12`（费用预算放大拦截/显式磁盘预算/根目录 containment）、`RFA-G13`（历史状态禁覆盖与 OS 内核写锁）。

## 三、分步施工检查点与必跑验收命令

> **严格按 4 步推进（详见 [p3-runtime-gate-relaxation.md](../p3-runtime-gate-relaxation.md#七旧门禁测试处置铁律4-阶段分步检查点与-runtime_gate_evidencejson-机检协议)）**：**Step 1** 在 `base_sha` 写 `tests/contract/test_runtime_gate_relaxation.py` 冻结 `red_freeze.json`（覆盖 `RFA-G01..G10` RED + `RFA-G11..G13` KEEP GREEN）→ **Step 2** 修 P0 折行脱敏、拆除 `RFA-G01..G06` 全部固定字节/行数/文件数硬限并流式落盘 stdout，跑零残留 `git grep` → **Step 3** 反转旧门禁测试（附映射表）并产出 `runtime_gate_evidence.json` → **Step 4** 独立审查员冷复跑全部命令。

```powershell
# A. 运行时门禁回归 + 零残留机检（必须 0 命中）
pytest -q tests/contract/test_runtime_gate_relaxation.py
git grep -n -E "<=\s*DEFAULT_LIMITS\[|audit_blob_inventory_file_limit|state_too_large|observation_too_large|output_byte_limit exceeded|native_adapter_unknown|empty ledger cannot verify" -- skills/ src/  # 必须 0 命中

# B. 开发态门禁、静态链、脱敏/轮转与无远端等价本地门禁
python -m anti_trick_gate_spec verify-manifest --spec-dir <spec_dir> --expected-version 2.0.0
ruff check src skills tools tests
python -m compileall -q src skills tools
mypy src skills tools
python -m anti_trick_gate_spec scan --root . --pyproject pyproject.toml --source src --source skills --source tools --baseline ratchet_baseline.json --strict --no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14
python -m anti_trick_gate_spec baseline-diff --old <prev_baseline.json> --new ratchet_baseline.json
python -m anti_trick_gate_spec ci-contract --root . --config ci_contract.json
pytest -q tests/contract/test_redaction_compliance.py tests/contract/test_rollover_durability.py tests/contract/test_anti_trick_gates.py
python scripts/run_quality_gate.py
```

**硬指标**：`V07`/`V08` 等 `32/32` 脱敏向量 **0 泄露**；`baseline_slack == 0`；`AT-11/13/14 == 0`；`skills/` 159 文件 `mypy` 通过；运行时门禁 `removed=6, relaxed=4, kept=3, new_unjustified=0` 且零残留 `git grep == 0`（实测 5 MiB 证据/12 MiB 摘要/>300 KiB 池状态/5000 CAS 文件/3 MiB stdout 全通过）；本地等价门禁 + 原生 Windows/Linux 全量测试通过；Windows 新增可见窗口 `== 0`。

## 四、独立审查与交接

- 独立审查员在冻结本地 `HEAD` 上冷复跑 `scripts/run_quality_gate.py` 与全部命令，核验 `IR-01` ~ `IR-12`（重点确认 `V07`/`V08` 折行凭据彻底脱敏、`<= DEFAULT_LIMITS[...]` 等 6 条硬上限彻底清零、`feedback_owner` 退出 stdout 错误输出、`pre-push` 不再跳过 unit/e2e/ruff/mypy、旧门禁测试反转映射表）。
- 在 `docs/plans/s6-p3-10-audit/review/p3-r10/` 交付 `handoff.md`、`handoff.json`（含 `source_tree`）、`runtime_gate_evidence.json`（含 `red_freeze.json`）与经 `review --gate-evidence` 验证为 `0` 的 `review_receipt.json`。
