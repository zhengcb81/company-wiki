# P3-R12 · MeetingConverter 第一梯队返工卡（根治 5 大类凭据泄露、stdout/exit-0 错误与 CI 静默断链）

> **优先级**：**P0（第一梯队）**。尽管 `P3-12` 已清零 `AT-11` 基线 `17→0`，但审计证实 `feedback_runtime.py:26-35` 存在 **5 大类凭据全漏（含全部 `api_key=/password=/secret=`）**、`transcribe_command` 无轮转文件且用 `logger.info` 记致命错、`company_manager` 7 处错误打 `stdout` 且返回退出码 `0`、`feedback_runtime` 剥除全部异常消息与非本仓栈帧、CI 零 `ruff`/`mypy`/`compileall` 且丢失 4 条原有 CI 护栏。
> **前置依赖**：必须先完成 [`P3-00`](p3-00-anti-trick-gate-v2.md) 并冻结 `anti_trick_gate_spec` v2.0.0。
> **规范基准**：遵从 [p3-remediation-spec.md](../p3-remediation-spec.md)。

> [12 月 2 日总控排序](../priority-and-dispatch-20261202.md) 将本卡中一个独立的业务门禁切片提前。该切片可先完成公开入口红绿和独审，全集工具同步及整卡 G1–G8 仍以 v2 冻结为前置。 本仓切片为 [MC-G01](g8-mc-engine-options.md)。

## 一、工区、基线与写入边界

- **所属仓库**：`MeetingConverter`（`C:/Users/郑曾波/Projects/MeetingConverter`，基线 `origin/master@0cb9861f3`）
- **建议独立工区与分支**：`C:/Temp/s6a/mc-r12`，分支 `codex/s6-p3-r12-mc-remediation`
- **允许写入范围**：
  - 本仓 `anti_trick_gate_spec/` 同步副本、`ratchet_baseline.json`、`test_policy.json`、`tests/contract/*`
  - `feedback_runtime.py`、`diagnostic_storage.py`、`transcribe_command.py`、`compare_engines.py`、`company_manager.py`、库模式调用上下文模块
  - `tests/test_ci_workflow_config.py`（恢复被丢弃的 4 条护栏）、`pyproject.toml`、`.github/workflows/*.yml`、`.githooks/pre-push`、B-04 测试
  - `docs/plans/s6-p3-12-mc/review/p3-r12/`
- **禁止触碰（保护路径）**：
  - 严禁破坏已验证的音视频转写输出格式、既有 CLI 参数优先级或调用真实外部转写/翻译付费服务。

## 二、逐项治本施工要求

1. **彻底重写脱敏规则并补全 `os.fsync`（`RC-06` — P0）**：
   - 重写 `feedback_runtime.py:26-35` 脱敏器，全面修复 **5 大类漏脱敏**（裸 `Bearer`/`Basic` 及折行、**全部 `api_key=`/`password=`/`secret=`/`access_token=`**、6–11 字符短 key、`gho_/ghu_/ghs_/ghr_`、单 token `https://tok@host` 及非 HTTP URL userinfo），100% 通过 32 向量脱敏合规套件且 4 正例零误伤；
   - 为 `diagnostic_storage.py:73` 补齐写后 `os.fsync()`，100% 通过 `R01–R05` 轮转持久化套件。
2. **根治双层日志割裂、错误打 `stdout`/误返 `0` 与堆栈剥离（`RC-07` — P0）**：
   - 修复 `transcribe_command.py:114-116`：将标准 `logging` 接入统一根包轮转文件 Handler（不再仅输出到 stderr）；将 `:167,183,190,210` 的致命错误从 `logger.info` 改为 `logger.error(..., exc_info=True)`；
   - 修复 `transcribe_command.py:123`、`compare_engines.py:36,54,103` 与 `company_manager.py`（全部 7 处）：禁止向 `stdout` 打印错误信息，统一走诊断日志 + stderr 告警，且 `company_manager.py` 发生错误时**必须返回非零退出码**（严禁误返 `0`）；
   - 修复 `feedback_runtime.py:116-130`：保留脱敏后的异常摘要消息与含第三方/stdlib 边界的尾栈帧（禁止一刀切剥空全部异常消息与外部栈帧）；
   - 隔离库模式（library mode）调用上下文：使用显式 per-call context/run_id（消除全局共享 `_PROCESS_RUN_ID`），复用受控轮转日志句柄（消除每次调用新建 `_Journal` 导致的 stderr 刷屏）。
3. **同步 `P1-00 v2`、激活全静态质量链并恢复 4 条 CI 护栏（`RC-02` / `RC-05` / `RC-08`）**：
   - 同步 v2.0.0 与 `spec_manifest.json`；升级 `ratchet_baseline.json` 为 `s6-static-baseline/2` 并通过 `--no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14`；
   - 在 `.github/workflows/*.yml` 与 `.githooks/pre-push` 中启用已在 `pyproject.toml` 配置却从未运行的 **全规则 `ruff check`**，并补齐 **`python -m compileall -q`** 与 **全包 `mypy`**（过 `ci-contract`）；
   - 在 `tests/test_ci_workflow_config.py` 中恢复 P1 重写时丢弃的 **4 条原有 CI 护栏**（含全分支 push 触发检查、双 OS 矩阵检查等）；
   - B-04 接入 Windows `assert_no_new_console_windows`（新增可见窗口 `== 0`）与真双 OS 进程并发轮转（R04）。
4. **运行时业务门禁去除与放松（10 条 → `1 REMOVE` / `6 RELAX` / `3 KEEP`，逐行详表见 [p3-runtime-gate-relaxation.md](../p3-runtime-gate-relaxation.md#m12-meetingconverter0cb9861f3--10-条1-remove--6-relax--3-keep)）**：
   - **彻底去除 1 条 `REMOVE`**：`MC-G01`（`cli/transcribe_command.py:76-77,92` 删除 `--model` 与 `--compute-type` 硬编码 `choices=`，放行 `large-v3-turbo`/本地离线模型/`int8_float16`/`auto`）。
   - **大幅放松 6 条 `RELAX`**：`MC-G02`（`pipeline/batch.py:16-44` 扩充 `.mp4`/`.mkv`/`.mov`/`.amr`/`.3gp` 容器、显式单文件直交底层探测、目录改大小写不敏感扫描）、`MC-G03`（`engines/mimo.py:111-115` 非 wav/mp3 自动经 `ffmpeg` 转临时 `.mp3` 送 MiMo 并在 `finally` 清理）、`MC-G04`（`core/config.py:58-77` 按模式拆分 `validate_for(engine, translate)` 解除 Whisper-only 与 DeepSeek 占位 key 耦合、`paragraph_max_chars>=1`）、`MC-G05`（`pipeline/pipeline.py:158-165` 原文已存但缺译文时跳过 STT 直接补跑翻译免重付费）、`MC-G06`（`mimo.py:117` 先判体积使 `ffprobe` 尽力而为、`audio_utils.py` 静音检测失败回退均匀切分、`-c copy` 空块回退重编码）、`MC-G07`（`translator.py` `translate_max_tokens` 可配置默认 8192，逐段保留已付费译文、失败段插 `[翻译失败 — 保留原文]` 占位与原段数对齐）。
   - **必须保留（配反例测试）**：`MC-G08`（原文/译文段数对齐防错位）、`MC-G09`（收到可计费 200 头后禁盲目重试）、`MC-G10`（强制付费引擎缺密钥与 SQLite 动作幂等冲突）。

## 三、分步施工检查点与必跑验收命令

> **严格按 4 步推进（详见 [p3-runtime-gate-relaxation.md](../p3-runtime-gate-relaxation.md#七旧门禁测试处置铁律4-阶段分步检查点与-runtime_gate_evidencejson-机检协议)）**：**Step 1** 在 `base_sha` 写 `tests/contract/test_runtime_gate_relaxation.py` 冻结 `red_freeze.json`（覆盖 `MC-G01..G07` RED + `MC-G08..G10` KEEP GREEN）→ **Step 2** 重写脱敏、删 Whisper 硬编码 `choices=`、扩容器与 MiMo 自动转码、拆配置校验与按段保译文，跑零残留 `git grep` → **Step 3** 反转旧门禁测试（附映射表）并产出 `runtime_gate_evidence.json` → **Step 4** 独立审查员冷复跑全部命令。

```powershell
# A. 运行时门禁回归 + 零残留机检（必须 0 命中）
pytest -q tests/contract/test_runtime_gate_relaxation.py
git grep -n -E "choices=\[\"tiny\"|choices=\[\"int8\"|paragraph_max_chars.*<\s*100" -- src/meeting_converter/  # 必须 0 命中

# B. 开发态门禁、静态链、脱敏/轮转与覆盖
python -m anti_trick_gate_spec verify-manifest --spec-dir <spec_dir> --expected-version 2.0.0
ruff check src tests
python -m compileall -q src
mypy src
python -m anti_trick_gate_spec scan --root . --pyproject pyproject.toml --source src --baseline ratchet_baseline.json --strict --no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14
python -m anti_trick_gate_spec baseline-diff --old <prev_baseline.json> --new ratchet_baseline.json
python -m anti_trick_gate_spec ci-contract --root . --config ci_contract.json
pytest -q tests/contract/test_redaction_compliance.py tests/contract/test_rollover_durability.py tests/contract/test_anti_trick_gates.py tests/test_ci_workflow_config.py
python -m anti_trick_gate_spec coverage --revision <HEAD> --repo-root . --platform linux --platform windows --policy test_policy.json linux_inv.json linux_exec.json win_inv.json win_exec.json
```

**硬指标**：`32/32` 脱敏向量 0 泄露；`company_manager` 错误路径 100% 返回非零退出码且零 `stdout` 污染；`baseline_slack == 0`；`AT-11/13/14 == 0`；全规则 `ruff` + `compileall` + 全包 `mypy` + 4 条 CI 护栏全绿；运行时门禁 `removed=1, relaxed=6, kept=3, new_unjustified=0` 且零残留 `git grep == 0`（实测 `large-v3-turbo`/`.mp4`/MiMo `.m4a` 自动转码/单段失败保其余已付费译文全过）；`R01–R05` 与 Win 无弹窗全绿；双平台 CI 全绿。

## 四、独立审查与交接

- 独立审查员在冻结 `HEAD` 上冷复跑命令并核验 `IR-01` ~ `IR-12`（重点实测 `api_key=/password=/secret=` 脱敏、`company_manager` 失败返回非零、`feedback_runtime` 保留脱敏异常消息与边界尾栈、库模式并发不共享 `_PROCESS_RUN_ID`、单段翻译失败不丢前 86 段已付费译文、旧门禁测试反转映射表）。
- 在 `docs/plans/s6-p3-12-mc/review/p3-r12/` 交付 `handoff.md`、`handoff.json`、`runtime_gate_evidence.json`（含 `red_freeze.json`）与经 `review --gate-evidence` 验证为 `0` 的 `review_receipt.json`。
