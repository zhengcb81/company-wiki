# P3-R11 · industry-research 第二梯队返工卡（建立 `logging` 日志桥、补全静态链与技能同步器）

> **优先级**：第二梯队（`P3-11` 已清零 `AT-11` 基线 `14→0`，但审计证实 **0/54 生产文件导入 `logging`**、`deepseek_client.py:115` 仍写错误至 `stdout`、`ruff` 仅语法级 `E9`、`mypy` 仅 2/54、脱敏漏裸 `Basic` 与短 `AIza`、技能同步器仍缺 4 套路径与孤儿清理）。
> **前置依赖**：必须先完成 [`P3-00`](p3-00-anti-trick-gate-v2.md) 并冻结 `anti_trick_gate_spec` v2.0.0。
> **规范基准**：遵从 [p3-remediation-spec.md](../p3-remediation-spec.md)。

> [12 月 2 日总控排序](../priority-and-dispatch-20261202.md) 将本卡中一个独立的业务门禁切片提前。该切片可先完成公开入口红绿和独审，全集工具同步及整卡 G1–G8 仍以 v2 冻结为前置。 本仓切片为 [IR-G02](g8-ir-report-completeness.md)。

## 一、工区、基线与写入边界

- **所属仓库**：`industry-research`（`C:/Users/郑曾波/Projects/industry-research`，基线 `origin/main@8a4fa7955`）
- **建议独立工区与分支**：`C:/Temp/s6a/ir-r11`，分支 `codex/s6-p3-r11-ir-remediation`
- **已知 Phase 3 已修（零误报，保持兼容）**：`AT-11` 基线已清零；`native_feedback.py:489/296` 已有 `_warn_delivery`（非静默吞错）。
- **允许写入范围**：
  - 本仓 `anti_trick_gate_spec/` 同步副本、`ratchet_baseline.json`、`test_policy.json`、`tests/contract/*`
  - 统一根包 `logging` ↔ 轮转 JSONL 桥接模块、`deepseek_client.py`、`operations.py`、脱敏模块、`installer/sync.py` 及同步测试
  - `pyproject.toml`、`.github/workflows/*.yml`、`.githooks/pre-push`、B-04 测试
  - `docs/plans/s6-p3-11-ir/review/p3-r11/`
- **禁止触碰（保护路径）**：
  - 严禁修改已发布的 53 行业研究框架模板语义、破坏离线命令无 `--config` 行为或发起真实 DeepSeek API 调用；严禁写入真实全局用户技能目录（同步测试必须在 `tmp_path` 隔离进行）。

## 二、逐项治本施工要求

1. **建立全包标准 `logging` ↔ 轮转 JSONL 桥并清除 `stdout` 错误输出（`RC-07`）**：
   - 在核心包内建立单一根包 `logging` 配置与轮转 JSONL 桥接器（绑定脱敏 formatter + `os.fsync`），终结当前 **0/54 生产文件导入 `logging`** 的割裂态；
   - 清除 `deepseek_client.py:115` 向 `stdout` 打印错误的问题及 `operations.py` 中 12 处把错误/进度混打 `stdout` 的调用（业务数据协议输出与诊断日志严格分离），全入口经 `cli_bootstrap` 包装（过 `AT-14`）。
2. **同步 `P1-00 v2`、补齐 32 向量脱敏与全规则 `ruff`/全包 `mypy`（`RC-02` / `RC-05` / `RC-06`）**：
   - 同步 v2.0.0 与 `spec_manifest.json`；升级 `ratchet_baseline.json` 为 `s6-static-baseline/2` 并通过 `--no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14`；
   - 补齐裸 `Basic <b64>` 与短于 12 字符后缀的 `AIza` 等脱敏模式，100% 通过 32 向量脱敏套件与 `R01–R05`；
   - 废除 CI 中语法级 `ruff --select E9` 启用全规则 `ruff check`；将 `mypy` 从 2/54 文件（含 1 个 shim）扩至全部 54 个生产模块（过 `ci-contract`）。
3. **补全技能安装器 `installer/sync.py` 清单化与 B-04 Win 无弹窗（`RC-07` / `RC-08`）**：
   - 升级 `installer/sync.py`：显式清单化同步 `config.yaml`/`checklist.md`/`templates/`、支持全部 4 套目标目录（`.agents`/`.claude`/`.codex`/`.gemini/config`）、增加孤儿文件检测与清理、在 `tmp_path` 固化二次同步零写入与孤儿残留回归测试；
   - B-04 接入 Windows `assert_no_new_console_windows`（新增可见窗口 `== 0`）与真双 OS 进程并发轮转（R04）。
4. **运行时业务门禁去除与放松（11 条 → `3 REMOVE` / `5 RELAX` / `3 KEEP`，逐行详表见 [p3-runtime-gate-relaxation.md](../p3-runtime-gate-relaxation.md#m11-industry-research8a4fa7955--11-条3-remove--5-relax--3-keep)）**：
   - **彻底去除 3 条 `REMOVE`**：`IR-G01`（清除 `llm/operations.py` 10 处静默 `[:N]` 切片——含 L82 拼入提示词的注释与 L274 `company_dirs[:50]` 丢 183/233 家公司——改 token 感知分块并暴露 `--max-tokens`）、`IR-G02`（清除 `reporting/content.py` 10 处静默报告切片如 `companies[:5]`/`[:15]`/`data_sources[:3]`，改默认全量输出＋可选 `--top-companies`）、`IR-G03`（修复 `quick_scan/request.py:74-75` `commercial_stages max_items=6` 实 bug 与客户端 200 实体限、列表改自动保序去重、`config.py` 容忍未知键与主版本兼容）。
   - **大幅放松 5 条 `RELAX`**：`IR-G04`（修复 `cli.py:64-73` 默认 `--mode strict` 裸跑即崩、开放 ISO 市场码、自动生成 `--label`、修复 UTC 对 `UTC+8` 早间日期误拒）、`IR-G05`（`response.py`/`client.py` 兼容 `2.x` 协议、逐行隔离未知枚举、`capabilities()` 按本次请求操作检查）、`IR-G06`（`questions`/`companies` 改可选、`_normalize_score` 兼容 `"8/10"`/`"N/A"`、`_expect_*_list` 自动转字符串/对象）、`IR-G07`（`reporting/sections.py` 新增 `replace_section` 默认刷新已有快扫区块不再静默吞更新）、`IR-G08`（`deepseek_client.py:84-88` CLI 放开 `--data` 为可选）。
   - **必须保留（配反例测试）**：`IR-G09`（禁覆写 StockWiki `owner_root`）、`IR-G10`（feedback symlink/路径穿越防护）、`IR-G11`（缺 `DEEPSEEK_API_KEY`/0 文件合并/SQLite 幂等冲突）。

## 三、模块回归与发布批次命令

> **严格按 4 步推进（详见 [p3-runtime-gate-relaxation.md](../p3-runtime-gate-relaxation.md#七旧门禁测试处置铁律4-阶段分步检查点与-runtime_gate_evidencejson-机检协议)）**：**Step 1** 在 `base_sha` 写 `tests/contract/test_runtime_gate_relaxation.py` 冻结 `red_freeze.json`（覆盖 `IR-G01..G08` RED + `IR-G09..G11` KEEP GREEN）→ **Step 2** 清除 20 处静默 `[:N]` 切片、修 `commercial_stages max_items=6`、修默认 `--mode strict` 与 6.4 UTC+14 时区比较并跑零残留 `git grep` → **Step 3** 合并或删除失效的旧测试，验证受影响的公开行为 → **Step 4** 按[施工卡模板](CARD_TEMPLATE.md)交可合并 PR。同版证据直接引用。下列整仓命令供发布批次一次使用。

```powershell
# A. 运行时门禁回归 + 零残留机检（必须 0 命中）
pytest -q tests/contract/test_runtime_gate_relaxation.py
git grep -n -E "company_dirs\[:50\]|限制长度避免token超限|companies\[:5\]|data_sources\[:3\]|max_items=6|facts_direction_required_in_strict|facts_export_label_required" -- src/industry_research/  # 必须 0 命中

# B. 开发态门禁、静态链、脱敏/轮转与覆盖
python -m anti_trick_gate_spec verify-manifest --spec-dir <spec_dir> --expected-version 2.0.0
ruff check src tests
python -m compileall -q src
mypy src
python -m anti_trick_gate_spec scan --root . --pyproject pyproject.toml --source src --baseline ratchet_baseline.json --strict --no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14
python -m anti_trick_gate_spec baseline-diff --old <prev_baseline.json> --new ratchet_baseline.json
python -m anti_trick_gate_spec ci-contract --root . --config ci_contract.json
pytest -q tests/contract/test_redaction_compliance.py tests/contract/test_rollover_durability.py tests/contract/test_anti_trick_gates.py
python -m anti_trick_gate_spec coverage --revision <HEAD> --repo-root . --platform linux --platform windows --policy test_policy.json linux_inv.json linux_exec.json win_inv.json win_exec.json
```

**硬指标**：全规则 `ruff` + 全 54 模块 `mypy` 通过；`baseline_slack == 0`；`AT-11/13/14 == 0`；`32/32` 脱敏 0 泄露；运行时门禁 `removed=3, relaxed=5, kept=3, new_unjustified=0` 且零残留 `git grep == 0`（实测 40k 输入+233 公司不截断、25 公司全渲染、全 7 商业阶段与北京早 1:30 当日查询通过）；`R01–R05` + 技能同步器 4 目标目录隔离测试 + Win 无弹窗全绿；双平台 CI 全绿。

## 四、独立审查与交接

- 本卡 owner 修复审查及并线发现的本卡问题。独立审查员复用同版证据并核对变化（重点确认 20 处静默切片清零、`render-section` 真正更新已有区块、`deepseek_client`/`operations` 零错误污染 `stdout`、全 54 模块 `mypy` 真实执行、已退役行为及回归覆盖、`installer/sync.py` 仅测 `tmp_path` 不写用户目录）。
- 在 `docs/plans/s6-p3-11-ir/review/p3-r11/` 交付 `handoff.md`、`handoff.json`、`runtime_gate_evidence.json`（含 `red_freeze.json`）与经 `review --gate-evidence` 验证为 `0` 的 `review_receipt.json`。
