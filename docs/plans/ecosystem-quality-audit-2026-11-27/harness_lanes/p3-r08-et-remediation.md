# P3-R08 · earnings-transcripts 第二梯队返工卡（根治 3 文件漂移与 P3-08 关单松弛）

> **优先级**：第二梯队（`P3-08` 曾标完成 `f4edcb854`，但审计证实 `quality/anti_trick_gate_spec/` 3 文件全漂移且缺 Win8.3 修复、关单后仍留 **17 个 `AT-11` 松弛槽位**、脱敏漏 4/24、异常类丢失且 3 入口漏日志）。
> **前置依赖**：必须先完成 [`P3-00`](p3-00-anti-trick-gate-v2.md) 并冻结 `anti_trick_gate_spec` v2.0.0。
> **规范基准**：遵从 [p3-remediation-spec.md](../p3-remediation-spec.md)。

> [12 月 2 日总控排序](../priority-and-dispatch-20261202.md) 将本卡中一个独立的业务门禁切片提前。该切片可先完成公开入口红绿和独审，全集工具同步及整卡 G1–G8 仍以 v2 冻结为前置。 本仓切片为 [ET-G05](g8-et-short-transcripts.md)。

## 一、工区、基线与写入边界

- **所属仓库**：`earnings-transcripts`（`C:/Users/郑曾波/Projects/earnings-transcripts/earnings-transcripts`，基线 `origin/main@f4edcb854`）
- **建议独立工区与分支**：`C:/Temp/s6a/et-r08`，分支 `codex/s6-p3-r08-et-remediation`
- **允许写入范围**：
  - `quality/anti_trick_gate_spec/` 全量同步副本、`ratchet_baseline.json`、`test_policy.json`、`tests/contract/*`
  - `runtime_scope.py`（脱敏）、`retrieval_diagnostics.py`（`WorkerStderr._drain`）、`reader_cli.py`（HTTP 访问日志）、`tools/feedback_issue_cards.py`、`eval_translation.py`
  - `tests/test_transcript_audit.py`（消除函数体内动态 `pytest.skip`）、B-04 长路径/特殊字符/无弹窗测试、`pyproject.toml`、`.github/workflows/*.yml`、`.githooks/pre-push`
  - `docs/plans/s6-p3-08-et/review/p3-r08/`
- **禁止触碰（保护路径）**：
  - 严禁修改电话会原语言 TXT/JSON 登记协议（不翻译原则）、破坏既有 CLI 参数或发起真实下载/模型请求。

## 二、逐项治本施工要求

1. **终结 3 文件全漂移并收紧 17 槽松弛基线（`RC-02`）**：
   - 将 `quality/anti_trick_gate_spec/` 全量替换为 `P3-00` v2.0.0（含 `static_scan.py`、`evidence.py`、`pytest_probe.py` 与 `spec_manifest.json`，彻底补齐缺失的 Win8.3 路径修复）；
   - 将 `ratchet_baseline.json` 升级为 `s6-static-baseline/2`，纳入 Phase 3 新增 40 文件，彻底清零 **17 个 `AT-11` 松弛槽位**并通过 `--no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14`。
2. **修复脱敏 4/24 泄露、异常类截断与 3 处入口/HTTP 日志缺失（`RC-06` / `RC-07`）**：
   - 修复 `runtime_scope.py:21-41` 漏脱敏的 4 类向量（raw/Token `Authorization:`、`wss://` userinfo、`gho_`），100% 通过 32 向量合规套件与 `R01–R05`；
   - 修复 `retrieval_diagnostics.py:138-156` `WorkerStderr._drain`：取消 `_BUILTIN_ERRORS.get` 白名单截断，保留真实自定义/第三方异常类名与脱敏异常链；
   - 修复 `reader_cli.py:82-83` 用 `pass` 静默全部 HTTP 访问日志的问题，改为输出到受控轮转日志通道；
   - 将 `tools/feedback_issue_cards.py:263-283` 与 `eval_translation.py:main()` 接入统一预导入 `cli_bootstrap`（过 `AT-14`）。
3. **补全 `mypy`、消除函数体内 `pytest.skip` 与补齐 B-04 原生测试（`RC-04` / `RC-05` / `RC-08`）**：
   - 取消 `mypy` 的 `--follow-imports=silent`，将覆盖面从 5/63 文件扩展至全包（过 `ci-contract`）；
   - 消除 `test_transcript_audit.py:263` 函数体内动态 `pytest.skip`（改为确定性离线夹具执行，`max_runtime_skips == 0`）；
   - B-04 补齐含 `#`、`%` 及 `260+` 字符长路径的真子进程回归、真双 OS 进程并发轮转（R04）与 Windows `assert_no_new_console_windows`（新增可见窗口 `== 0`）。
4. **运行时业务门禁去除与放松（11 条 → `2 REMOVE` / `4 RELAX` / `5 KEEP`，逐行详表见 [p3-runtime-gate-relaxation.md](../p3-runtime-gate-relaxation.md#m03-earnings-transcriptsf4edcb854--11-条2-remove--4-relax--5-keep)）**：
   - **彻底去除 2 条 `REMOVE`（与 `P3-R07` FF 同步）**：`ET-G01`（删 `transcript_preflight.py` 等逐请求 `download_authorized: bool` 门禁，旧调用兼容忽略）、`ET-G02`（解除 `transcript_provider_settings.py:23` 写死无法开启的 `motley_fool_enabled = False`，默认启用公开免费源并支持配置开关，同时改 `worker.py:45` 闭集合校验）。
   - **大幅放松 4 条 `RELAX`**：`ET-G03`（删闭集合、128 字符 `request_id` 限与 2 位小数正则；交易所白名单仅作 `motley_fool` URL 提示，永不阻断全球 FMP 股票）、`ET-G04`（`transcript_fmp.py` 解析带时间日期如 `"2025-05-01 17:00:00"`、允许同域 301 重定向、多版本择最新并在诊断附备选）、`ET-G05`（取消 `MIN_CONTENT_CHARS=200` 失败判定改 warning、回退 `<main>`→`<article>`→最大块、年份支持 `19xx`/`2025Q3`）、`ET-G06`（`storage/lock.py` 全局非阻塞锁细化至 `(provider,ticker,period)`＋退避等待）。
   - **必须保留（配反例测试）**：`ET-G07`（HTTPS 主机白名单 SSRF/密钥外泄防护）、`ET-G08`（费用/请求/字节/超时预算）、`ET-G09`（FMP 密钥泄露扫描）、`ET-G10`（不可变原件防覆盖与身份冲突）、`ET-G11`（显式 `as_of_date` 截止）。

## 三、模块回归与发布批次命令

> **严格按 4 步推进（详见 [p3-runtime-gate-relaxation.md](../p3-runtime-gate-relaxation.md#七旧门禁测试处置铁律4-阶段分步检查点与-runtime_gate_evidencejson-机检协议)）**：**Step 1** 在 `base_sha` 写 `tests/contract/test_runtime_gate_relaxation.py` 冻结 `red_freeze.json`（覆盖 `ET-G01..G06` RED + `ET-G07..G11` KEEP GREEN）→ **Step 2** 按 5.2 链 2 Stage 1 拆除 `download_authorized` 强校验与 `motley_fool_enabled = False` 写死锁并跑零残留 `git grep` → **Step 3** 合并或删除失效的旧测试，验证受影响的公开行为 → **Step 4** 按[施工卡模板](CARD_TEMPLATE.md)交可合并 PR。同版证据直接引用。下列整仓命令供发布批次一次使用。

```powershell
# A. 运行时门禁回归 + 零残留机检（必须 0 命中）
pytest -q tests/contract/test_runtime_gate_relaxation.py
git grep -n -E "motley_fool_enabled:\s*bool\s*=\s*False|\"not_authorized\"|MIN_CONTENT_CHARS\s*=\s*200" -- src/earnings_transcripts/  # 必须 0 命中

# B. 开发态门禁、静态链、脱敏/轮转与覆盖
python -m quality.anti_trick_gate_spec verify-manifest --spec-dir quality/anti_trick_gate_spec --expected-version 2.0.0
ruff check src tools tests
python -m compileall -q src tools
mypy src tools
python -m quality.anti_trick_gate_spec scan --root . --pyproject pyproject.toml --source src --source tools --baseline ratchet_baseline.json --strict --no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14
python -m quality.anti_trick_gate_spec baseline-diff --old <prev_baseline.json> --new ratchet_baseline.json
python -m quality.anti_trick_gate_spec ci-contract --root . --config ci_contract.json
pytest -q tests/contract/test_redaction_compliance.py tests/contract/test_rollover_durability.py tests/contract/test_anti_trick_gates.py
python -m quality.anti_trick_gate_spec coverage --revision <HEAD> --repo-root . --platform linux --platform windows --policy test_policy.json linux_inv.json linux_exec.json win_inv.json win_exec.json
```

**硬指标**：`spec_manifest.json` 校验 exit `0`；`baseline_slack == 0`；`AT-11/13/14 == 0`；`32/32` 脱敏 0 泄露；`runtime_skips == 0`；运行时门禁 `removed=2, relaxed=4, kept=5, new_unjustified=0` 且零残留 `git grep == 0`；`R01–R05` + `#`/`%`/260+ 路径 + Win 无弹窗全绿；双平台 CI 全绿。

## 四、独立审查与交接

- 本卡 owner 修复审查及并线发现的本卡问题。独立审查员复用同版证据并核对变化（重点核对 `motley_fool` 默认可用且不传 `download_authorized` 通过、FMP 全球股票/带时间日期/多版本通过、`_BUILTIN_ERRORS` 已清退、`mypy` 无 `--follow-imports=silent`、已退役行为及回归覆盖）。
- 在 `docs/plans/s6-p3-08-et/review/p3-r08/` 交付 `handoff.md`、`handoff.json`、`runtime_gate_evidence.json`（含 `red_freeze.json`）与经 `review --gate-evidence` 验证为 `0` 的 `review_receipt.json`。
