# P3-R07 · filing-fetch Phase 1/2 遗留治本收口（并入 `P3-07` 整卡出口）

> **优先级**：**P0（含 Windows 读锁轮转丢事件 + 9/24 凭据泄露）**。
> **前置依赖**：必须先完成 [`P3-00`](p3-00-anti-trick-gate-v2.md) 并冻结 `anti_trick_gate_spec` v2.0.0。
> **规范基准**：遵从 [p3-remediation-spec.md](../p3-remediation-spec.md)。本卡合并进入 `P3-07` 整卡收口。

> 12 月 2 日第二批的 [FF-G02 · FF 候选文档不再整批丢失](g8-ff-candidate-diagnostics.md) 单独占用 `C:/Temp/s6a/ff-r07`。整卡继续引用该切片的红绿和最终源码，统一规范与其余事项仍由原 owner 负责。

## 一、工区、基线与写入边界

- **所属仓库**：`filing-fetch`（`C:/Users/郑曾波/Projects/filing-fetch`，基线 `origin/main@3fd1dbd19` 及总控合并 `P3-07C` 后的最新主线）
- **允许写入范围**：
  - 本仓 `anti_trick_gate_spec/` 同步副本、`ratchet_baseline.json`、`test_policy.json`、`tests/contract/*`
  - `scripts/ff_runtime_log.py`（脱敏 + 轮转 `PermissionError` 延迟保护 + `os.fsync`）、`scripts/filing_fetch/` 下的 `short_filing.py`、`complete.py`、`transcript_companion.py`、以及 `ff_job_feedback.py`/`ff_scheduled_windows.py` 机器入口清单绑定
  - `tools/offline_contract_matrix/`（24 文件）与 `tools/config_doctor.py` 接入静态扫描、脱敏与日志包装
  - `pyproject.toml`（扩全包 `mypy`）、`.github/workflows/quality.yml`（移除旧 CWP SHA）、`.githooks/pre-push`、B-04 测试
  - `docs/plans/s6-p3-07-filing-usecase/review/p3-r07/`
- **禁止触碰（保护路径）**：
  - 严禁覆盖在途 [`P3-07C`](p3-07c-ff-feedback-publication-owner.md) 负责的 `ff_runtime_feedback.py` 与 `adapters/feedback_*.py` 协调职责；严禁破坏三市场（CN/HK/US）三表采集协议、schema 2.0 输出或发起真实下载。

## 二、逐项治本施工要求

1. **根治 P0 轮转丢当前事件与 9/24 凭据泄露（`RC-06` — P0）**：
   - 修复 `ff_runtime_log.py:211` `doRollover()`：严禁在未捕获 `PermissionError` 的情况下直接调 `os.replace()` 导致 Windows 共享读锁下**直接丢弃当前日志事件**！改为仅对暂态锁冲突（WinError 5/32/33）做退避重试并在仍被占用时延迟轮转、先把当前事件安全落盘（并 `os.fsync()`），待锁释放后的下次写入再完成轮转；对永久性目录错误走受控诊断告警，100% 通过 `R01–R05`；
   - 重构 `ff_runtime_log.py:23-32` 脱敏器，全面修复 **9/24 泄露向量**（裸 `Bearer`/`Basic` 及折行、`Authorization: Token`/`<raw>`、`token=`、`secret=`、`Cookie:`/`Set-Cookie:` 等），100% 通过 32 向量合规套件且 4 正例零误伤。
2. **清零 4 处静默吞错、纳管 `tools/` 并补全 `--machine-entry`（`RC-02` / `RC-03` / `RC-07`）**：
   - 同步 `P1-00 v2` 与 `spec_manifest.json`；收紧 `ratchet_baseline.json` 清零 **15 个 `AT-11` 松弛槽位**（升级 `s6-static-baseline/2`，纳入 Phase 3 新增 34 文件）；
   - 修复逃过旧扫描的 4 处多行/变体静默吞错：`short_filing.py:129`（`observation = None`）、`complete.py:51`、`transcript_companion.py:143,165`；
   - 将 `ff_job_feedback.py`、`ff_scheduled_windows.py`、`short_filing.py` 补入 `--machine-entry`；
   - 将 `tools/offline_contract_matrix/`（24 文件，清零其中的未脱敏 `{exc}` 与裸 `except Exception: pass`）和 `tools/config_doctor.py` 纳入 `scan` 范围与统一 `cli_bootstrap`（过 `AT-14`）。
3. **扩全包 `mypy`、移除钉死旧 CWP SHA 与补 B-04 Win 无弹窗（`RC-05` / `RC-08`）**：
   - 将 `mypy` 从仅 2 文件（含 65L shim，40+ 新 `scripts/filing_fetch/` 模块 0%）扩展至 `scripts/filing_fetch/` 与 `src/` 全包覆盖；
   - 移除 `.github/workflows/quality.yml` 中钉死的过时 CWP SHA `1a62edf1d0`；确保批次 CI 通过 `ci-contract`；
   - B-04 接入 Windows `assert_no_new_console_windows`（新增可见窗口 `== 0`）与真双 OS 进程并发轮转（R04）。
4. **运行时业务门禁去除与放松（11 条 → `3 REMOVE` / `5 RELAX` / `3 KEEP`，逐行详表见 [p3-runtime-gate-relaxation.md](../p3-runtime-gate-relaxation.md#m02-filing-fetch3fd1dbd19--11-条3-remove--5-relax--3-keep)）**：
   - **彻底去除 3 条 `REMOVE`（与 `P3-R08` ET / `P3-R02` CWP 同步）**：`FF-G01`（删 `transcript_tool_transport.py` `_verified_open` 额外起 `open` 子进程及 `et_v2_contract.py` 重复 SHA/闭集合/`"fmp"` 硬编码）、`FF-G02`（删 `operations.py`/`ff_source_candidate.py` 5 条诊断候选上限与 6 值枚举）、`FF-G03`（删 `filing_request.py:137-166` 旧 `authorization` 校验块，修复 `ff_et_process.py:187` 强制覆写 `"provider":"fmp"` 导致 `motley_fool` 不可用的缺陷）。
   - **大幅放松 5 条 `RELAX`**：`FF-G04`（允许扩展键、开放 ISO 市场码、消除 `reuse_only` 与 `acquisition_limits` 矛盾、`max_cost_usd` 改 `Decimal`）、`FF-G05`（本地准备上限改可配置放大、`ff-job get` 精确键等值改必需子集校验）、`FF-G06`（精准区分 `provider_timeout` 可重试错误，支持大响应文件指针）、`FF-G07`（损坏旧 `ffjob-*.json` 隔离跳过不瘫痪新提交、只读 `find_submission` 无锁、免费源 `max_cost_usd==0` 允许重试）、`FF-G08`（多匹配本地候选返回 `status="ambiguous"`、`_local_origin` 允许 `https://` 与受信任内网白名单）。
   - **必须保留（配反例测试）**：`FF-G09`（仅限付费源 `max_cost_usd>0` 未知费用防重派与幂等载荷冲突）、`FF-G10`（凭据泄露扫描与剥除 `FMP_API_KEY`）、`FF-G11`（共享截止进程树回收、真跨发行人冲突与必填目标参数）。

## 三、模块回归与发布批次命令

> **2026-12-05 极速清理口径（遵循 [SSOT 规则](../priority-and-dispatch-20261202.md#模块提交与批次发布)）**：本仓剩余单仓 `REMOVE`/`RELAX` 合为 **1 仓 1 卡 1 PR** 在同一分支连续改完（严禁顺手夹带非阻塞架构重构）；台账已核实的硬编码门禁**免切旧版录 RED**，直接删改并补新版正向与 `KEEP` 反例回归；废弃审批协议在全自有生态同波一刀切删除（死守落盘历史数据/原件/已付冷读）；纯 `REMOVE` 免独审、单仓 `RELAX` 最多 1 轮 P0/P1 独审；开发期跑秒级快检，合并前跑 **1 次**完整双平台离线全量，按[施工卡模板](CARD_TEMPLATE.md)以 PR 正文表作为回执直接合入。

```powershell
# A. 运行时门禁回归 + 零残留机检（必须 0 命中）
pytest -q tests/contract/test_runtime_gate_relaxation.py
git grep -n -E "def _verified_open|CANDIDATE_DETAIL_LIMIT\s*=\s*5|\"download_authorized\"\s*:\s*True|\"provider\"\s*:\s*\"fmp\"" -- scripts/  # 必须 0 命中

# B. 开发态门禁、静态链、脱敏/轮转与覆盖
python -m anti_trick_gate_spec verify-manifest --spec-dir <spec_dir> --expected-version 2.0.0
ruff check scripts tools tests
python -m compileall -q scripts tools
mypy scripts/filing_fetch
python -m anti_trick_gate_spec scan --root . --pyproject pyproject.toml --source scripts --source tools --baseline ratchet_baseline.json --strict --no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14
python -m anti_trick_gate_spec baseline-diff --old <prev_baseline.json> --new ratchet_baseline.json
python -m anti_trick_gate_spec ci-contract --root . --config ci_contract.json
pytest -q tests/contract/test_redaction_compliance.py tests/contract/test_rollover_durability.py tests/contract/test_anti_trick_gates.py
python -m anti_trick_gate_spec coverage --revision <HEAD> --repo-root . --platform linux --platform windows --policy test_policy.json linux_inv.json linux_exec.json win_inv.json win_exec.json
```

**硬指标**：`R01` Windows 共享读锁下哨兵事件 0 丢失；`32/32` 脱敏 0 泄露；`baseline_slack == 0`；`AT-11/13/14 == 0`；`scripts/filing_fetch/` 全包 `mypy` 通过；运行时门禁 `removed=3, relaxed=5, kept=3, new_unjustified=0` 且零残留 `git grep == 0`；Windows 新增可见窗口 `== 0`；双平台 CI 全绿。

## 四、独立审查与交接

- 本卡 owner 修复审查及并线发现的本卡问题。独立审查员复用同版证据并核对变化（重点实测 `R01` 共享读锁下不丢事件、`motley_fool` 透传且 0 次 `open` 子进程、`$0` 免费源允许重试、已退役行为及回归覆盖、`offline_contract_matrix` 零未脱敏 `{exc}`、未触碰 `P3-07C` 范围）。
- **G8 整仓清零期**：PR 正文贴 `Gate ID | 动作 | 回归测试节点` 表 + 合并前 1 次双平台正式全绿 CI 即完成交付（免手写四件套，合完不再另开文档 PR）。 **整仓 `G1–G8` 终审期（`P3-00 v2` 冻结后）**：再于 `docs/plans/s6-p3-07-filing-usecase/review/p3-r07/` 由脚本自动汇总 `handoff.json`、`runtime_gate_evidence.json` 与经 `review --gate-evidence` 验签为 `0` 的 `review_receipt.json`。
