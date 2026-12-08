# S6 Stage 3 外包施工卡提示词总汇（2026-12-06 · Option A 范围裁定 + 升级版 Harness 强制红队自检）

> **✅ 2026-12-08 全部结案（ARCHIVED / CLOSED）**：本表全部 **7 张外包施工卡（Wave 1 五卡 + Wave 2 两卡）** 及 **总控自研切片（`StockQA` B3/C1/C2 + 跨仓公开接缝实证 + 全生态 CI 修护）** 均已通过总控机械验收、独立只读对抗审查（0 P0 / 0 P1）与双平台离线 CI，全部合入各自官方主线，**Stage 3 五仓 5/5 正式闭环**！下方原施工卡文本保留作为审计追溯存档。
>
> **使用说明（历史存档）**：本文件汇总全部 **7 张 Stage 3 外包施工卡**（Wave 1 共 5 张、Wave 2 共 2 张）。
> - 每张施工卡均在独立 `~~~~text ... ~~~~` 块内完整自包含，直接全选该块内文字粘贴给外包 Harness 即可（无需额外附带其他文档）。
> - **方案 A（Option A）正式范围裁定**：Stage 3 聚焦合拢 5 仓全部 **Track 1 实质架构/存储/隔离与 `B-01/B-02/B-03` 退出缺口** + 跨仓公开接缝联调后即结案 Phase 3 进入 Phase 4；**Track 2**（45+ 个 `>600/700L` 超长单文件纯拆分、`company-wiki` 290 文件 `source_catalog/` 目录大重组、`filing-fetch`/`invest-quick-scan` 是否迁移 `src/`）定性为 advisory / 后续增量重构，**严禁外包在本轮擅自扩面**。
> - **升级版 Harness 内建防漏机制**：每张卡已内置 `RT-01 ~ RT-08` **强制可执行红队自检门禁** + 独立只读对抗审查回执门，把入口断链、跨平台 `mypy`、ReDoS/脱敏边界、事务关闭写守卫、`baseline-diff` 回退、CI `coverage` 遗漏等 P0/P1 全部左移拦在各外包 Harness 内部。

## 派发与结案总表（7/7 外包卡 + 总控切片全部闭环 ✅）

| 批次 | 卡号 | 目标仓库 | 基线分支与冻结 SHA | 核心任务 | 收口状态（2026-12-08） |
| --- | --- | --- | --- | --- | --- |
| **Wave 1** | **卡 1 `P3-07D`** | `filing-fetch` | `origin/main@77b8110cf6c0b8fcb28b9783b0ca3e3201fe5cc7` | `P3-07` 完整结案（B-03 全流程 wheel E2E + `mypy` 42→104 全 CLI + 20 `_private` 与 `adapters/__init__` + 2 文件 ≤500L + `host_assumption_guard` 纳管 + 终审收据） | ✅ [PR #33](https://github.com/zhengcb81/filing-fetch/pull/33) → `main@90711a1b` |
| **Wave 1** | **卡 2 `P3-06-T1`** | `invest-quick-scan` | `origin/master@6e0a2a601a18582fc5cfb9b7dd852e1d63636966` | `P3-06` Track 1 退出（`RequestPorts` 拆分 + `dispatch` 收敛 + 事务关闭写守卫 + 5 脚本真实空目录 `B-03` 同任务冷恢复 + `AT-02` 4→0 + 扩大边界扫描） | ✅ [PR #40](https://github.com/zhengcb81/invest-quick-scan/pull/40) → `master@71ae0cc2` |
| **Wave 1** | **卡 3 `P3-01-A+B1`** | `StockQAbyLLM` | `origin/master@7eed48eb509cb09e2c9d36928913f03cc6fb1974` | `P3-01` 切片 A+B1（`AT-02` 48→0 + `AT-08` 3→0 + `logger.py:49` `--log-context` + `service.bundle()` + Feedback 27 `AT-07` / 4 `sqlite3.connect` 归仓 `src/storage/feedback_repo.py`） | ✅ [PR #33](https://github.com/zhengcb81/StockQAbyLLM/pull/33) → `d4c29a21` |
| **Wave 1** | **卡 4 `P3-03-WP2+WP3`** | `StockWiki` *(本地单仓)* | `master@107fdcb531de937c08ee0815654315d825abee71` *(已含 WP-1 P0 修复)* | `P3-03` 行为实证与静态收尾（14 脚本入库版 `B-03` + 11 纯域 `B-01` + 4 服务 `B-02` + 移除 `test_f05` 3 域环豁免并扩至 322 文件 + 清 `AT-02`(8)/`AT-08`(2)/9 私名/`AT-06`(67)） | ✅ 本地 `master@a8481d03`（含后续 G2b 对齐 `3466b90`） |
| **Wave 1** | **卡 5 `P3-02-T1A`** | `company-wiki` | `origin/master@0fdbdcd4b4fb0b42a1ae05e0afc3d33421412f86` *(已含 PR #61 `cw-lr`)* | `P3-02` Track 1A（清 `AT-06` 355→0（保留 `# optional-sdk:`）、清 `AT-02` 75→0、修工具 `_bounded_process`、修 OI-1/OI-2/OI-3 安装期与基础包懒加载、补 `B-01`/`B-02` + 复跑 `B-03`） | ✅ [PR #62](https://github.com/zhengcb81/company-wiki/pull/62) → `46b49fc07`（+ CI 修护 [PR #63](https://github.com/zhengcb81/company-wiki/pull/63) `a25483133`） |
| **Wave 2** | **卡 6 `P3-02-T1B`** | `company-wiki` | `origin/master@a25483133317e5410d860f1d70395b6e69613208` | `P3-02` Track 1B（清退剩余 129 处 `AT-07` SQL 到 `catalog_storage/` 与 `automation/{narrative_run_transactions,unit_of_work}.py` + 严守冷恢复与迁移不变量） | ✅ [PR #64](https://github.com/zhengcb81/company-wiki/pull/64) → `master@9a6d24070`（一次零返工 `ACCEPTED`） |
| **Wave 2** | **卡 7 `P3-01-B2`** | `StockQAbyLLM` | `origin/master@d4c29a21` *(卡 3 并线后)* | `P3-01` 切片 B2（External Search & Continuation 35 处 `AT-07` SQL 归仓 `src/storage/` + B-01/B-02 + 付费续查冷恢复） | ✅ [PR #34](https://github.com/zhengcb81/StockQAbyLLM/pull/34) → `17cc5b71`（一次零返工 `ACCEPTED`） |

> **总控自研保留项全部结案 ✅**：`StockQAbyLLM` 切片 B3 [PR #35](https://github.com/zhengcb81/StockQAbyLLM/pull/35)（`b4a6d3db`）+ 切片 C1 [PR #36](https://github.com/zhengcb81/StockQAbyLLM/pull/36)（`7d08f1a1`）+ 切片 C2 [PR #37](https://github.com/zhengcb81/StockQAbyLLM/pull/37)（`35af93ca`，全仓反作弊 0 项）+ CI 加固 [PR #38](https://github.com/zhengcb81/StockQAbyLLM/pull/38)（`master@c7d9e163`）；最终跨仓接缝联调 `source-system.yml` [Run 48014348246](https://github.com/zhengcb81/company-wiki/actions/runs/48014348246)（Ubuntu+Windows `Verified release` 全绿）、`CWP@9a6d24070↔StockWiki@3466b90` 61/61、`StockWiki@3466b90↔IQS@71ae0cc2` 19/19 全部通过。

---

## 卡 1（Wave 1）：`P3-07D` — `filing-fetch` Phase-3 完整结案卡

> 复制下方 `~~~~text` 块内全部内容，直接粘贴给负责 `filing-fetch` 的外包 Harness。

~~~~text
# S6 Stage 3 施工卡：P3-07D（`filing-fetch` Phase-3 完整结案）

## 0. 身份、仓位与冻结基线（开工前必验）
- **目标仓库**：`C:\Users\郑曾波\Projects\filing-fetch`（远端 `https://github.com/zhengcb81/filing-fetch.git`）
- **官方主线与冻结基线**：`origin/main` @ `77b8110cf6c0b8fcb28b9783b0ca3e3201fe5cc7`
- **工作方式**：必须在**独立 git worktree + 新分支**（建议分支名 `codex/p3-07d-ff-closeout-20261206`，worktree 如 `C:\Temp\s6a\p3-07d-ff`）中开发，严禁污染主工作区（主工作区可能存在未跟踪草稿文件，禁止动主工作区）。开工前运行：
  `git fetch origin && git merge-base --is-ancestor 77b8110cf6c0b8fcb28b9783b0ca3e3201fe5cc7 origin/main`
- **冻结共享规范**：`tools/anti_trick_gate_spec/`（`v2.0.0`，`spec_manifest.json` LF SHA-256 `84568690e8b5d966dd87a63127b642cabe58a31f9bcb45a2680b698a9cd032e4`）**只读禁止修改**。

## 1. 范围裁定（Option A）与严禁越界项
本项目总控已拍板采用 **Option A**，你必须严格遵守以下边界：
- **明确不做（禁止越界）**：
  1. **严禁将 `scripts/` 迁移到 `src/filing_fetch/`**——正式保留现有单树 `scripts/` 布局（`package-dir = {"": "scripts"}` + `requires-python = ">=3.12"`），避免破坏 `sync_installs_b3.py`、`ff_t3_native.py` 及全局技能安装，并在 `docs/plans/s6-p3-07-filing-usecase/task_plan.md` / `review-phase3-exit.md` 登记此正式裁定。
  2. **保留** `scripts/filing_fetch/composition.py:68-70` 中为 `revenue-forecast` 兼容保留的 `pause_worker` / `worker_graceful_timeout_seconds` / `worker_resume_wait_seconds` 三个参数。
  3. **不改** `tools/offline_contract_matrix/runtime.py` 的 `sitecustomize` 机制（本卡不碰高搅动旧矩阵脚手架）。
  4. **不碰**跨仓 ET+FF+CWP 联调与 CWP `source-operation-failure/1` 激活（留给总控跨仓阶段）。
  5. **严禁新增任何无正当理由的运行时业务拒绝门禁（`IR-11`）**，严禁回退已清理的 G8 门禁（例如 `download_authorized` 在 `scripts/` 必须保持 0 命中；严禁恢复 64 KiB 武断读取上限）。

## 2. 必须完成的 6 项施工任务（精确到 `file:line`）

### 任务 1：补齐真实 `B-03` 安装态 Wheel 全流程端到端验证
- 现状缺陷：`tests/test_s6_owner_wheel.py:27-210` 仅覆盖 `--help` / 错 JSON / 空列表 / `ambiguous`，**未**在独立空目录安装的 wheel 中实测发现、下载、入库与 `ff-job` 崩溃恢复；历史脚本 `docs/plans/s6-p3-07-filing-usecase/evidence/verify_wheel.py:300` 仍断言已被 G8 删除的 `download_authorized is True` 且未入 CI。
- 实施要求：
  1. 扩展 `tests/test_s6_owner_wheel.py`（使用真实本地 wheel 构建 + 干净隔离 venv + **空工作目录** + 清除 `PYTHONPATH` + 本地 `127.0.0.1:0` loopback / `tests/fixtures/public_operation_isolation/` 替身，严格离线零外网），完整验证：
     - 全部 **7 个 `[project.scripts]`**（`filing-fetch`、`ff-statements`、`ff-job`、`ff-job-feedback`、`ff-scheduled-refresh`、`ff-scheduled-windows`、`ff-t3-receipt`）均能真实启动执行；
     - `filing-fetch` 发现（discovery）→ `ensure --allow-download` 采集（`downloaded_new`）→ 入库校验 SHA-256 → 二次复用（**0 新下载**）；
     - `ff-job` 完整作业生命周期与崩溃/未知状态冷恢复（`submit` → `run` → 中断/`uncertain` → `reconcile` 严格 **0 新下载、0 重复计费**）；
     - `ff-scheduled-refresh` tick/恢复闭环。
  2. 修复或归档退役过时的 `docs/plans/s6-p3-07-filing-usecase/evidence/verify_wheel.py:300`（不得保留失效的 `download_authorized` 断言）。

### 任务 2：`mypy` 覆盖由 `42/104` 扩展至全量 `104/104` `scripts/*.py`（纳入全部 7 个 CLI）
- 现状缺陷：`pyproject.toml:131-135`、`ci_contract.json:13-17`、`.github/workflows/quality.yml:217`、`tools/pre_push_gate.py:232-235` 仅对 `scripts/filing_fetch`、`scripts/filing_contracts.py`、`scripts/fetch_filing.py` 跑 `mypy`，其余 62 个平铺 `scripts/*.py`（含 6/7 个 CLI：`fetch_statements.py`、`ff_job.py`、`ff_job_feedback.py`、`ff_scheduled_refresh.py`、`ff_scheduled_windows.py`、`ff_t3_receipt.py`）完全未检查。
- 实施要求：
  1. 将 `mypy` 目标扩展为整个 `scripts`（全部生产 `.py` 文件），在 `pyproject.toml`、`ci_contract.json`、`.github/workflows/quality.yml`、`tools/pre_push_gate.py` 同步收紧。
  2. 诚实修复全部类型错误，开启 `--warn-unused-ignores`，**严禁**新增 `# type: ignore`、严禁新增 `follow_imports = "skip"`/`"silent"`。

### 任务 3：消除 20 处跨文件 `_private` 导入与 `adapters/__init__.py` 急切导入
- 精确位置：
  - `scripts/filing_fetch/usecases/resolve.py:28,34,41,42`（7 个来自 `domain.{identity,requests,resolutions,stats}` 的私有辅助）
  - `scripts/filing_fetch/adapters/legacy_resolution.py:9`（`_resolution_trace`, `_source_candidate`）
  - `scripts/filing_fetch/adapters/catalog.py:26,29`（`_clock`, `_handle_from_resolution`）
  - `scripts/filing_fetch/adapters/__init__.py:3,9`（`_run_legacy_filing_command`, `_run_source_query`, `as _validate_company_wiki_root`）以及 `:3-10` 急切导入 `adapters.catalog`
  - `scripts/filing_fetch/composition.py:12,15`（`_host`, `_normalize_stats`）
  - `scripts/filing_fetch/domain/operations.py:31`（`_record_download_events`）、`deadlines.py:8`（`_clock`）、`adapters/transport.py:42`（`_clock`）
  - `scripts/fetch_filing.py:41`（`_host`）、`scripts/ff_transcript_entrypoint.py:10`（`_host`）
- 实施要求：
  1. 将所有跨模块共享的域/契约/基础设施辅助正式提升为清晰公开名（禁止用 `pub = _priv` 洗白，以免触发 `AT-02`！）。
  2. 移除 `scripts/filing_fetch/adapters/__init__.py:3-10` 对 `adapters.catalog` 的急切导入（必要时用干净导出或直接从具体子模块导入，确保零循环依赖）。
  3. 增加 AST 守卫测试，锁定 `scripts/` 下跨文件 `_private` 导入数严格为 **`0`**。

### 任务 4：拆分仅剩的 2 个超 `500 LOC` 生产文件并清理 `E402`
- 精确文件：
  1. `scripts/transcript_tool_transport.py`（550 LOC，且 `:38` 有 `# noqa: E402` 中途导入）→ 拆至 `<= 500 LOC` 并消除 `E402`；
  2. `scripts/ff_job_contracts.py`（528 LOC）→ 拆至 `<= 500 LOC`。
- **关键联动检查（漏改必挂 B-03）**：任何新拆出的 `scripts/*.py` 模块，必须同步登记到：
  - `pyproject.toml` 的 `py-modules`；
  - `scripts/ff_direct_run.py` 与 `scripts/ff_job_runner.py` 的代码指纹模块列表；
  - `tests/contract/ratchet_baseline.json`（单调注册新源且 0 findings）。

### 任务 5：将 `tools/host_assumption_guard.py` 纳入静态扫描并修复 `AT-14`
- 现状：`tools/host_assumption_guard.py` 漏出 `SOURCES`（`tests/contract/test_anti_trick_gates.py:25-36` 与 `.github/workflows/quality.yml:218`），扫描会在 `:405` 暴露 1 处 `AT-14`（未绑定 `cli_bootstrap`）。
- 实施要求：将 `tools/host_assumption_guard.py` 的 `__main__` 接入统一 `cli_bootstrap`，将其加入 `SOURCES`（测试与 CI 同步）并更新 `tests/contract/ratchet_baseline.json` 保持全仓 `AT-00..AT-14` 全 **`0`**。

### 任务 6：结案 PWF 清单与独立审查收据
- 勾选并更新 `docs/plans/s6-p3-07-filing-usecase/task_plan.md` 与 `review-phase3-exit.md`（注明 Option A `scripts/` 布局保留裁定、B-03 证据、全量 `mypy` 证据）。
- 产出最终独立的 `docs/plans/s6-p3-07-filing-usecase/review/p3-07d/review_receipt.json`（单独 commit 绑定最终冻结源码 SHA）。

## 3. 四条铁律防线（严禁破坏）
1. 真实费用/token 上限与 `uncertain` 单次尝试防重发机制零退化；
2. 不可变原件与 SHA-256 校验零退化，严禁在日志/报错中泄露凭据；
3. 既有 `ff-job` / 定时刷新 / 历史账本冷恢复零退化；
4. Windows + Linux 双平台全量离线测试与联合 `coverage` 100% 绿证。

## 4. 【强制】Harness 内部红队自检门禁（`RT-01 ~ RT-08`，交接前必须由你自己全部跑绿，不得把 P0/P1 留给总控！）

请在最终源码提交冻结前、后分别严格执行以下可执行探针，全部 exit 0 方可进入独立审查与交接：

- **`RT-01` 规范零漂移与单调棘轮门**：
  ```bash
  python -m tools.anti_trick_gate_spec verify-manifest --spec-dir tools/anti_trick_gate_spec --expected-version 2.0.0
  git show 77b8110cf6c0b8fcb28b9783b0ca3e3201fe5cc7:tests/contract/ratchet_baseline.json > /tmp/old_ff_baseline.json
  python -m tools.anti_trick_gate_spec baseline-diff --old /tmp/old_ff_baseline.json --new tests/contract/ratchet_baseline.json
  python -m tools.anti_trick_gate_spec ci-contract --root . --config ci_contract.json
  python -m pytest tests/contract/test_anti_trick_gates.py -q
  ```
  要求：`verify-manifest` `valid: true`；`baseline-diff` `valid: true, errors: []`；`scan --strict --no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14` `rc == 0` 且全规则为 `0`、`cycles == []`、`slack == []`；`ci-contract` `valid: true`。

- **`RT-02` 全 `[project.scripts]` 入口模块级可导入 + 空目录安装态探针**（防 `console_entry` 误放 `if __name__ == "__main__":` 或漏登 `py-modules`）：
  1. 用独立 Python 脚本解析 `pyproject.toml` `[project.scripts]` 的全部 7 项 `mod:attr`，逐一 `importlib.import_module(mod)` + `getattr(m, attr)` 验证全部为可调用对象；
  2. 构建离线 wheel 安装到全新隔离 venv，在**空临时目录**且 `PYTHONPATH=""` 下真实调用全部 7 个控制台脚本 `--help` 均返回 0，并跑通扩展后的 `tests/test_s6_owner_wheel.py`（含 discovery/acquire/ingest/reuse/ff-job recovery）。

- **`RT-03` 双平台 `mypy --warn-unused-ignores` + 全仓 `ruff` + `compileall` 门**：
  ```bash
  ruff check scripts tools tests
  python -m compileall -q scripts tools
  python -m mypy --platform win32 --warn-unused-ignores scripts
  python -m mypy --platform linux --warn-unused-ignores scripts
  ```
  要求：两平台均 `0` error、0 新增 `# type: ignore`、0 未使用 ignore；检查 `scripts/` 最大文件行数 `<= 500 LOC` 且跨文件 `_private` 导入 `== 0`。

- **`RT-04` 安全、脱敏与轮转不退化门**：
  跑通 `redaction_compliance_suite` + `rollover_durability_suite` + `tests/contract/` 全部用例；确认若改动任何日志/子进程代码，无 ReDoS（对抗输入 `< 50 ms`）、无凭据泄露、Windows 无新增可见控制台窗口。

- **`RT-05` 真实双平台全量离线 CI 门（含 `workflow_dispatch`）**：
  推送分支、创建指向 `main` 的 PR，并用 `workflow_dispatch` 触发 `.github/workflows/quality.yml`；**必须等到 Windows 全分片 + Linux 全分片 + 联合 `coverage` Job 全部 GREEN（0 skipped required jobs）**，记录精确 Run URL。

- **`RT-06` 独立只读对抗审查门（必须在 Harness 内完成）**：
  在最终源码提交冻结后，**另起独立只读审查上下文**，严格审查 `git diff 77b8110..HEAD` 与 `RT-01..RT-05` 原始命令输出，重点猎杀：P0 入口断链、新模块漏登 `py-modules` 或指纹表、静默吞错、**空壳负例测试（`pytest.raises` 匹配过宽导致在更早检查短路、并未真正触发目标分支）**、测试跳过/造假、跨平台路径或类型差异、`IR-01..IR-12` 违规。
  - 若发现任何 P0 或 P1，**必须打回修复并重跑全套 `RT-01..RT-06`**，严禁带病交接；
  - 全部清空后由独立审查角色签署 `docs/plans/s6-p3-07-filing-usecase/review/p3-07d/review_receipt.json`（`verdict: "ACCEPTED"`，绑定冻结源码 SHA），并用 `python -m tools.anti_trick_gate_spec review --revision <source_sha> --root . docs/plans/s6-p3-07-filing-usecase/review/p3-07d/review_receipt.json` 验证返回 `0`，单独提交该收据并同步刷新 PR。

- **`RT-07` 交接清单（缺一不可）**：
  最终回复必须按以下格式给总控：
  1. 分支名、PR URL、冻结源码 SHA、回执提交 SHA、`review_receipt.json` 路径；
  2. `workflow_dispatch` 与 PR 的完整双平台 CI Run URL（标明 Windows/Linux/`coverage` 全绿）；
  3. 量化指标 Before → After 对照表（`mypy` 文件数 `42 -> 104`、跨文件 `_private` `20 -> 0`、超 500L 文件 `2 -> 0`、`host_assumption_guard` 纳管、`B-03` 覆盖矩阵、`AT-00..AT-14` 全 `0`）；
  4. 独立审查中发现并已提前拦截修复的问题列表（如有）。
~~~~

---

## 卡 2（Wave 1）：`P3-06-T1` — `invest-quick-scan` Track 1 实质退出卡

> 复制下方 `~~~~text` 块内全部内容，直接粘贴给负责 `invest-quick-scan` 的外包 Harness。

~~~~text
# S6 Stage 3 施工卡：P3-06-T1（`invest-quick-scan` Track 1 实质退出）

## 0. 身份、仓位与冻结基线（开工前必验）
- **目标仓库**：`C:\Users\郑曾波\Projects\invest-quick-scan`（远端 `https://github.com/zhengcb81/invest-quick-scan.git`）
- **官方主线与冻结基线**：`origin/master` @ `6e0a2a601a18582fc5cfb9b7dd852e1d63636966`
- **工作方式**：必须在**独立 git worktree + 新分支**（建议分支名 `codex/p3-06-t1-iqs-20261206`，worktree 如 `C:\Temp\s6a\p3-06-t1-iqs`）中开发，严禁污染主工作区。开工前运行：
  `git fetch origin && git merge-base --is-ancestor 6e0a2a601a18582fc5cfb9b7dd852e1d63636966 origin/master`
- **冻结共享规范**：`tools/anti_trick_gate_spec/`（`v2.0.0`，`spec_manifest.json` LF SHA-256 `84568690e8b5d966dd87a63127b642cabe58a31f9bcb45a2680b698a9cd032e4`）**只读禁止修改**。

## 1. 范围裁定（Option A）与严禁越界项
本项目总控已拍板采用 **Option A**，本卡严格聚焦 `priority-and-dispatch-20261202.md:142` 的 Track 1 实质退出项：
- **明确不做（禁止越界）**：
  1. **不要迁移 `scripts/iqs_scan/` 到 `src/iqs_scan/`**（保留 `pyproject.toml` `package-dir = {"": "scripts"}`）。
  2. **不要强拆 4 个 >930L workbench 大文件**（`dashboard_prepare.py`、`dashboard_execution.py`、`dashboard_job_facade.py`、`dashboard_batches.py`）或其他 >600L 文件（仅做任务 1/2 所需的最小精准提取）。
  3. **不要动** `scripts/dashboard_owner.py:11` 最后 1 处 `sys.modules[__name__]` shim（涉及跨仓 StockQA C06 夹具协调）、不要动 3 个冻结历史实验文件的 `AT-06`/`AT-08` 与 `test_shared_public_boundaries.py:826-830`、不要动 `owner_tests/` 跨仓 StockQA 测试导入、不要动 9 个独立只读诊断 CLI 的 `AT-07`。
  4. **严禁新增任何无正当理由的运行时业务拒绝门禁（`IR-11`）**，严禁破坏任何既有只读预览/搜索续页/GR-01 行为。

## 2. 必须完成的 4 项施工任务（精确到 `file:line`）

### 任务 1：收拢请求入口、拆分 `RequestPorts` 并补齐 `B-02` 纯协议替身实证
- 现状缺陷：
  - `scripts/iqs_scan/workbench/dashboard_request_context.py:35-46`：`RequestPorts` 仍是 8 个无类型 callable 的大袋子（`gateway`, `preparer`, `preparation_jobs`, `delivery_jobs`, `batches`, `job_facade`, `return_verifier`, `credential_presence`），目前 **0** 个测试用非继承 Protocol 替身验证它。
  - `scripts/iqs_scan/workbench/dashboard_requests.py:97-396`：`DashboardRequest.dispatch` 是 300 行单一 `if/elif` 巨石路由，且 `DashboardService.respond`（`scripts/iqs_scan/workbench/dashboard_service.py:204-208`）仍在外部单独截获 `PUT /api/product/setup`。
- 实施要求：
  1. 将 `RequestPorts` 拆分为若干职责单一的**类型化 `Protocol` 端口**（每个 `Protocol` `<= 5` 个方法，严禁继续保留 8-callable 无类型大袋子）。
  2. 将 `DashboardRequest.dispatch` 收敛拆分为清晰的按域分组请求处理器，并将 `PUT /api/product/setup` 统一纳入同一请求路由体系（保持 HTTP 状态码、响应结构、CSRF 与错误码 100% 向后兼容）。
  3. 新增 `B-02` 合同测试：使用**不继承任何生产类**的最小 `Protocol` 替身（纯内存 stub / `SimpleNamespace`）完整驱动各域请求处理器，证明业务分发零依赖真实磁盘/SQLite/子进程。

### 任务 2：全链路强制并验证“事务结束后无法继续写入”守卫
- 现状缺陷：
  - `scripts/iqs_scan/workbench/dashboard_job_command_journal.py:73-75` 与 `scripts/iqs_scan/workbench/dashboard_job_facade.py:326,351,357,365`：虽然 `submission()` 退出锁时会关闭 `_FileCommandSubmission`（`:107,119-125` 抛 `RuntimeError("command_submission_closed")`），但 `FileCommandJournal.save()` 仍是公开的无锁直写方法，`OwnerJobFacade` 直接绕过事务句柄调用它！
  - `scripts/iqs_scan/workbench/dashboard_job_recovery.py:16-25,34-36,74-84`：`FileJobRecoveryJournal` 把 `lock_action()` 与 `record_action()`/`save_observation()` 分开暴露，**没有作用域写句柄，也无锁退出后关闭守卫**。
  - `scripts/iqs_scan/workbench/dashboard_batch_records.py:142-143`（`BatchRecords.write`）、`scripts/iqs_scan/workbench/dashboard_jobs.py:131-181`、`scripts/iqs_scan/workbench/dashboard_delivery_jobs.py:336,474`：均缺少作用域事务写句柄与关闭后拒写守卫。
- 实施要求：
  1. 让 `OwnerJobFacade` 对 `FileCommandJournal` 的更新全部经由打开的作用域提交句柄（`CommandSubmission`）执行，关闭绕过事务的裸 `save()` 直写通道；
  2. 为 `FileJobRecoveryJournal` 引入带锁作用域写句柄（退出上下文即标记关闭，继续 `record_action`/`save_observation` 立即抛 `RuntimeError` 且**零磁盘字节变动**）；
  3. 为 `BatchRecords`、preparation jobs、delivery jobs 增加同样的作用域事务写句柄与退出后拒写守卫；
  4. 为全部上述 store 编写**反例回归测试**：拿到事务句柄 → 正常退出或异常退出事务 → 再次尝试写入 → 断言抛明确关闭异常且目标文件字节哈希前后 100% 不变、无残留临时文件！

### 任务 3：安装态空目录 `B-03` 全 5 脚本真实执行 + 同任务冷恢复实证
- 现状缺陷：`tests/test_temporal_install_entry.py:651-656` 的 `test_installed_workbench_commands_are_discoverable_in_the_same_wheel` 对 4/5 个脚本（`iqs-workbench`、`iqs-thin-scan`、`iqs-snapshot`、`iqs-query`）**只检查了 `.is_file()`**，从未实际运行；且全仓 **0** 个 wheel 测试覆盖“空目录安装态提交/落盘任务 → 全新独立解释器冷重启 → 同一 `command_id`/`owner_job_id` 恢复/重放且 0 重复派发”。
- 实施要求：
  1. 在 `tests/test_temporal_install_entry.py`（或新增入库测试 `tests/test_s6_installed_wheel_recovery.py`）中，构建真实离线 wheel、安装到隔离 venv，在**空 CWD** 且清除 `PYTHONPATH` 条件下：
     - 真实执行全部 **5 个 `[project.scripts]`**（`iqs-temporal-assess`、`iqs-query`、`iqs-snapshot`、`iqs-thin-scan`、`iqs-workbench`）验证真实退出与核心输出（不得仅 `.is_file()`！）；
     - 真实演练**同一任务的安装态冷恢复闭环**：在安装态持久化一个 workbench command / job 记录 → 结束进程并在全新干净解释器（空 CWD）冷打开同一状态目录 → 校验同一 `command_id`/`owner_job_id` 精确恢复/重放，且断言**重复派发计数严格为 `0`**、磁盘记录零损坏。

### 任务 4：清零 `AT-02`（4 → 0）并扩大 `test_dashboard_module_boundaries.py` 扫描范围
- 精确位置：
  1. `AT-02`（4 处）：
     - `scripts/iqs_scan/workbench/dashboard_http.py:262-263`（`do_POST = _write` / `do_PUT = _write` → 定义正常方法委托 `return self._write()` 即可，0 行为变化）；
     - `scripts/iqs_scan/workbench/dashboard_owner.py:77-78`（`OWNER_RESPONSE_LIMIT` / `owner_environment` 私有别名 → 改为正常公开定义，同步更新引用）；
     - 单调收紧 `tests/contract/ratchet_baseline.json`（`AT-02: 4 -> 0`，`slack == 0`）。
  2. `tests/test_dashboard_module_boundaries.py:139-143,202-209`：将 `test_migrated_owner_clients_only_call_public_commands` 从写死 6 个文件扩展到覆盖整个 `scripts/iqs_scan/workbench/` 包内全部模块，消除非 `dashboard_*.py` 漏扫。

## 3. 四条铁律防线（严禁破坏）
1. 真实费用/token 上限与 `uncertain` 防重发零退化；
2. 安全与不可变原件零退化，禁止日志/报错泄露凭据；
3. 既有 command journal / recovery journal / batch / delivery 历史状态冷恢复 100% 向后兼容；
4. Windows + Linux 双平台全量离线 CI 100% 绿证。

## 4. 【强制】Harness 内部红队自检门禁（`RT-01 ~ RT-07`，交接前必须全部自跑通过！）

- **`RT-01` 规范零漂移与单调棘轮门**：
  ```bash
  python -m tools.anti_trick_gate_spec verify-manifest --spec-dir tools/anti_trick_gate_spec --expected-version 2.0.0
  git show 6e0a2a601a18582fc5cfb9b7dd852e1d63636966:tests/contract/ratchet_baseline.json > /tmp/old_iqs_baseline.json
  python -m tools.anti_trick_gate_spec baseline-diff --old /tmp/old_iqs_baseline.json --new tests/contract/ratchet_baseline.json
  python -m tools.anti_trick_gate_spec ci-contract --root . --config ci_contract.json
  python -m pytest tests/contract/test_anti_trick_gates.py -q
  ```
  要求：`verify-manifest` `valid: true`；`baseline-diff` `valid: true, errors: []`（`AT-02` 从 `4 -> 0`）；`scan --strict --no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14` 通过且 `cycles == []`、`slack == []`；`ci-contract` `valid: true`。

- **`RT-02` 全 5 个 `[project.scripts]` 入口可导入 + 空目录 wheel 实测门**：
  1. 用脚本逐一导入 `pyproject.toml` `[project.scripts]` 全部 5 项 `mod:attr` 并验证可调用；
  2. 运行完整 wheel 套件（含新增的 5 脚本实测与同任务冷恢复测试），确保新拆分的模块全部纳入打包且无缺失依赖。

- **`RT-03` 双平台 `mypy --warn-unused-ignores` + `ruff` + `compileall` 门**：
  ```bash
  ruff check scripts tests
  python -m compileall -q scripts
  python -m mypy --platform win32 --warn-unused-ignores scripts
  python -m mypy --platform linux --warn-unused-ignores scripts
  ```
  要求：双平台 0 error、0 新增 `# type: ignore`、0 未使用 ignore。

- **`RT-04` 事务关闭写守卫 & 脱敏/轮转反例探针**：
  1. 确认任务 2 的全部 store（`FileCommandJournal`、`FileJobRecoveryJournal`、`BatchRecords`、`dashboard_jobs`、`dashboard_delivery_jobs`）均有独立反例测试验证**事务外/关闭后写入必失败且磁盘文件 SHA-256 零变化**；
  2. 跑通 `tests/contract/` 全部脱敏与轮转合规套件。

- **`RT-05` 真实双平台全量离线 CI 门（含 `workflow_dispatch`）**：
  推送分支、创建指向 `master` 的 PR，并用 `workflow_dispatch` 触发 `.github/workflows/quality.yml`；**必须等到 Windows + Linux + 联合 `coverage` 全绿（0 skipped required jobs）**，记录精确 Run URL。

- **`RT-06` 独立只读对抗审查门**：
  在最终源码提交冻结后，**新开独立只读审查上下文**对抗审查 `git diff 6e0a2a60..HEAD` 与 `RT-01..RT-05` 原始结果，严查：是否仍有任何绕过事务锁的直写口、是否真运行了全部 5 个 wheel CLI 而非只查 `.is_file()`、是否存在**空壳负例测试（`pytest.raises` 匹配过宽导致在前置检查短路）**、是否破坏 HTTP 路由/CSRF 语义、`RequestPorts` 是否彻底退出 8-callable 袋子、`IR-01..IR-12` 是否零触发。
  - 有任何 P0/P1 必须打回重修并重跑 `RT-01..RT-06`；
  - 全部通过后签署 `docs/plans/s6-p3-06-iqs/review/p3-06-t1/review_receipt.json`（`verdict: "ACCEPTED"`），通过 `anti_trick_gate_spec review --revision <source_sha> --root . <receipt>`（exit 0）后单独提交。

- **`RT-07` 交接清单**：
  回复必须提供：分支名、PR URL、冻结源码 SHA、回执提交 SHA、`review_receipt.json` 路径、双平台 `workflow_dispatch` + PR CI Run URL（含 `coverage` 绿证）、Before → After 量化指标表（`RequestPorts` 拆分、5 处事务写守卫、`B-03` 5/5 实跑与冷恢复、`AT-02: 4 -> 0`、`test_dashboard_module_boundaries` 覆盖文件数）、以及独立审查已拦截修复项。
~~~~

---

## 卡 3（Wave 1）：`P3-01-A+B1` — `StockQAbyLLM` 切片 A（静态清理）+ 切片 B1（Feedback SQLite 归仓）

> 复制下方 `~~~~text` 块内全部内容，直接粘贴给负责 `StockQAbyLLM` 的外包 Harness。

~~~~text
# S6 Stage 3 施工卡：P3-01-A+B1（`StockQAbyLLM` 切片 A 静态清理 + 切片 B1 Feedback 存储归仓）

## 0. 身份、仓位与冻结基线（开工前必验）
- **目标仓库**：`C:\Users\郑曾波\Projects\StockQAbyLLM`（远端 `https://github.com/zhengcb81/StockQAbyLLM.git`）
- **官方主线与冻结基线**：`origin/master` @ `7eed48eb509cb09e2c9d36928913f03cc6fb1974`
- **工作方式**：必须在**独立 git worktree + 新分支**（建议分支名 `codex/p3-01-a-b1-qa-20261206`，worktree 如 `C:\Temp\s6a\p3-01-ab1-qa`）中开发，严禁污染主工作区。开工前运行：
  `git fetch origin && git merge-base --is-ancestor 7eed48eb509cb09e2c9d36928913f03cc6fb1974 origin/master`
- **冻结共享规范**：`tools/anti_trick_gate_spec/`（`v2.0.0`，`spec_manifest.json` LF SHA-256 `84568690e8b5d966dd87a63127b642cabe58a31f9bcb45a2680b698a9cd032e4`）**只读禁止修改**。

## 1. 范围裁定（Option A）与严禁越界项（极重要！）
StockQAbyLLM 是付费执行账本核心仓，本卡严格限定在 **Slice A + Slice B1** 低风险、边界清晰的切面：
- **明确不做（严禁触碰，留给后续 Wave 2 与总控自做）**：
  1. **严禁修改** `src/utils/quick_scan_work_store.py` 内的 SQL 逻辑（仅允许完成任务 1 中该文件末尾的 13 处 `AT-02` 私有别名去别名清理，**不动任何 SQL/事务/付费尝试状态机**！）；
  2. **严禁修改** `quick_scan_external_journal.py` / `quick_scan_external_continuation.py` 的 SQL（属于 Wave 2 `P3-01-B2`；仅清 `quick_scan_external_journal.py:866` 1 处 `AT-02` 别名）；
  3. **严禁修改** 13 个业务 `ContextVar`（`AT-05`，属于总控 Slice C）、**不要**大面积重排 `AT-06`（255 处延迟导入，属于总控 Slice C）；
  4. **不要**拆分 >600L 大文件（Option A 裁定：不做 `<=600L` 大拆）；
  5. **严禁新增任何无正当理由的运行时业务拒绝门禁（`IR-11`）**。

## 2. 必须完成的 2 大切片任务（精确到 `file:line`）

### 切片 A：静态卫生与私名/路径注入清零
1. **清零全部 `48` 处 `AT-02`（46 处 `private-alias` + 2 处重复 `MODULE_API_PROTOCOL`）**：
   - 2 处重复 `MODULE_API_PROTOCOL` 定义：`src/providers/llm_client.py:2123,2147`、`src/utils/quick_scan_result_outbox.py:536,543` → 每文件仅保留唯一定义。
   - 46 处 `private-alias`（`pub = _priv`）分布于 11 个文件：
     - `src/utils/quick_scan_work_store.py:2128,2137-2139,2282-2290`（13）
     - `src/interfaces/quick_scan_work_values.py:657-665`（9）
     - `src/providers/llm_client.py:2136-2143,2148`（9）
     - `src/utils/quick_scan_known_outcome_journal.py:92-97`（5）
     - `src/utils/quick_scan_result_outbox.py:538-539,544`（3）
     - `src/utils/quick_scan_research_intent.py:204-205`（2）
     - `src/config/quick_scan_search_policy.py:782`（1）、`src/providers/llm_provider.py:1260`（1）、`src/providers/llm_response_parser.py:685`（1）、`src/utils/quick_scan_external_journal.py:866`（1）、`src/utils/quick_scan_owner_budget_continuation_v15.py:593`（1）。
   - 实施要求：将函数/常量直接以公开名定义（消除 `_priv` + `pub = _priv` 洗白），同步更新本仓内部调用方，**零破坏任何外部公开导出符号**（校验 `MODULE_API_EXPORTS` / `__all__` 完整）。
2. **清零全部 `3` 处 `AT-08`（`sys.path.insert` 路径注入垫片）**：
   - `scripts/validate_and_fix_skipped.py:12`（若为废弃一次性脚本且无任何测试/文档引用则规范移除或改为包导入，并检查 `ratchet_baseline.json` `stale_baseline_sources` 同步干净）；
   - `src/utils/quick_scan_saved_research_publication.py:782`（动态伴生 `iqs_company_agent_lab` 导入，改为无全局 `sys.path` 污染的显式导入/依赖注入或标准已安装包/子进程契约，严禁修改全局 `sys.path`！）；
   - `src/utils/quick_scan_shared_company.py:138`（动态伴生 `shared_company_engine` 导入，同上，严禁修改全局 `sys.path`！）。
3. **登记唯一日志型 `ContextVar`**：
   - 将 `src/utils/logger.py:49`（`_FAILURE_CONTEXT`）正式通过 `--log-context src/utils/logger.py:_FAILURE_CONTEXT` 登记到 `tests/contract/test_anti_trick_gates.py` 与 `.github/workflows/ci.yml`（使 `AT-05` 由 `14 -> 13`，仅剩真正业务型 `ContextVar`）。
4. **消除全仓最后 1 处跨模块私有属性调用**：
   - `src/utils/quick_scan_native_execution.py:356` 调用了 `service._bundle(...)`（定义在 `src/utils/quick_scan_refresh_admission.py:231`）→ 在 `quick_scan_refresh_admission.py` 提供公开方法 `bundle(...)` 并替换调用方。

### 切片 B1：Feedback 子系统 SQLite 归仓（`27` 处 `AT-07` + `4` 处 `sqlite3.connect` → `src/storage/feedback_repo.py`）
- 精确迁移目标（全部 3 个文件，**27 处 `AT-07`，含 4 处直连 `sqlite3.connect`**）：
  1. `src/utils/quick_scan_feedback_observation.py:122,194,201,210,216,274,290,301,311,640`（10 处）
  2. `src/utils/quick_scan_feedback_owner.py:255,276,278,284,334,335,340,341,355`（9 处，含 `:276,:334` 2 处 `sqlite3.connect`）
  3. `src/utils/quick_scan_feedback_registry.py:46,47,52,53,72,84,87,91`（8 处，含 `:46,:84` 2 处 `sqlite3.connect`）
- 实施要求：
  1. 在 `src/storage/` 下建立单一存储属主模块 `src/storage/feedback_repo.py`（复用 `src/storage/sqlite_engine.py` 连接/只读/事务契约，保持现有数据库 schema、表名、列名、WAL/只读语义、错误码与历史 DB 冷读 100% 兼容！）。
  2. 上述 3 个 `src/utils/quick_scan_feedback_*.py` 文件中 **`sqlite3` 导入、`sqlite3.connect`、字面量 SQL 全部清零**，改经由 `src/storage/feedback_repo.py`（并定义窄 `Protocol` 端口供上层依赖）。
  3. 补齐 `B-01`（新鲜子进程 `MetaPathFinder` 阻断 `sqlite3` 与 `src.storage` 验证上层 feedback 逻辑纯洁性）与 `B-02`（纯内存非继承 `Protocol` 替身测试），并验证已有 feedback 历史库冷重启恢复测试 100% 通过。
  4. 单调收紧 `tests/contract/ratchet_baseline.json`：
     - `AT-02`: `48 -> 0`
     - `AT-08`: `3 -> 0`
     - `AT-05`: `14 -> 13`
     - `AT-07`: `99 -> 72`（净减 27，0 回退，0 slack）

## 3. 四条铁律防线（严禁破坏）
1. 真实费用/token 上限、`uncertain` 防重发、CATL 账本不变量零触碰、零退化；
2. 安全/脱敏/凭据保护零退化；
3. 历史 feedback SQLite 库与 `stockqa-feedback-owner` CLI 冷读/续跑 100% 兼容；
4. Windows + Linux 双平台 `ci.yml` + `installed-wheel.yml` 全绿。

## 4. 【强制】Harness 内部红队自检门禁（`RT-01 ~ RT-07`，交接前必须全部自跑通过！）

- **`RT-01` 规范零漂移与单调棘轮门**：
  ```bash
  python -m tools.anti_trick_gate_spec verify-manifest --spec-dir tools/anti_trick_gate_spec --expected-version 2.0.0
  git show 7eed48eb509cb09e2c9d36928913f03cc6fb1974:tests/contract/ratchet_baseline.json > /tmp/old_qa_baseline.json
  python -m tools.anti_trick_gate_spec baseline-diff --old /tmp/old_qa_baseline.json --new tests/contract/ratchet_baseline.json
  python -m tools.anti_trick_gate_spec ci-contract --root . --config ci_contract.json
  python -m pytest tests/contract/test_anti_trick_gates.py tests/unit/test_quick_scan_module_boundaries.py -q
  ```
  要求：`verify-manifest` `valid: true`；`baseline-diff` `valid: true, errors: []`；`AT-02 == 0`、`AT-08 == 0`、`AT-01/03/04/11/13/14 == 0`、`AT-07 <= 72`、`slack == []`；`ci-contract` `valid: true`。

- **`RT-02` 全 18 个 `[project.scripts]` 入口可导入 + `stockqa-feedback-owner` 实测门**：
  1. 用脚本逐一导入 `pyproject.toml` `[project.scripts]` 全部 18 项 `mod:attr`（`stockqa`, `stockqa-with-llm`, `stockqa-basic`, `stockqa-llm`, `stockqa-continuation-bank`, `stockqa-delivery-control`, `stockqa-delivery-scope`, `stockqa-execution-inspect`, `stockqa-feedback-owner`, `stockqa-model-policy`, `stockqa-refresh-admission`, `stockqa-refresh-inspect`, `stockqa-ledger-doctor`, `stockqa-work-decision-apply`, `stockqa-work-decision-inspect`, `docs-serve`, `docs-build`, `security-scan`）确认模块级全部可调用；
  2. 验证去除 `AT-02` 别名后所有外部导出符号零缺失、无 `ImportError`/`AttributeError`。

- **`RT-03` 双平台 `mypy --warn-unused-ignores` + `ruff` + `compileall` 门**：
  ```bash
  ruff check src scripts main.py main_with_llm.py tests
  python -m compileall -q src scripts main.py main_with_llm.py
  python -m mypy --platform win32 --warn-unused-ignores src main.py main_with_llm.py scripts
  python -m mypy --platform linux --warn-unused-ignores src main.py main_with_llm.py scripts
  ```
  要求：两平台 0 error、0 新增 `# type: ignore`、0 未使用 ignore。

- **`RT-04` Feedback 存储不变量 & 脱敏/轮转合规门**：
  1. 跑通 `tests/contract/` 全量合规测试（含脱敏 + 轮转）；
  2. 跑通 feedback 相关全部单测 + 新增 `B-01`/`B-02` + 历史 feedback SQLite 库只读/冷重启回归测试；
  3. 确认 3 个 `src/utils/quick_scan_feedback_*.py` 中 `sqlite3` 导入与 SQL 字面量严格为 `0`。

- **`RT-05` 真实双平台全量离线 CI 门（必须同时跑 `ci.yml` 与 `installed-wheel.yml`！）**：
  推送分支、创建指向 `master` 的 PR，并用 `workflow_dispatch` **分别**触发 `.github/workflows/ci.yml` 与 `.github/workflows/installed-wheel.yml`（注意 `installed-wheel.yml` 的 `paths:` 过滤不包含 `src/storage/**`，所以必须手动 `workflow_dispatch`！）；**必须等到两个 workflow 的 Windows + Linux + `coverage` + 18/18 安装态脚本全绿**，记录两个 Run URL。

- **`RT-06` 独立只读对抗审查门**：
  在最终源码提交冻结后，**新开独立只读审查上下文**审查 `git diff 7eed48eb..HEAD` 与 `RT-01..RT-05` 原始结果，严查：是否误动 `quick_scan_work_store.py` SQL 或付费状态机、是否删掉外部仍引用的公开符号、`sys.path.insert` 替换后跨仓伴生调用是否仍兼容、`feedback_repo.py` 是否保留只读/WAL/schema 兼容、是否存在**空壳负例测试（`pytest.raises` 匹配过宽短路）**、`IR-01..IR-12` 是否零触发。
  - 有任何 P0/P1 必须打回修复并重跑 `RT-01..RT-06`；
  - 全部通过后签署 `docs/plans/s6-p3-01-stockqa/review/p3-01-a-b1/review_receipt.json`（`verdict: "ACCEPTED"`），用 `anti_trick_gate_spec review --revision <source_sha> --root . <receipt>` 校验返回 0 后单独提交。

- **`RT-07` 交接清单**：
  回复必须提供：分支名、PR URL、冻结源码 SHA、回执提交 SHA、`review_receipt.json` 路径、`ci.yml` + `installed-wheel.yml` 双平台 Run URL、Before → After 量化对照表（`AT-02: 48->0`、`AT-08: 3->0`、`AT-05: 14->13`、`AT-07: 99->72`、跨模块私调 `1->0`、B-01/B-02 用例数）、以及独立审查已拦截修复项。
~~~~

---

## 卡 4（Wave 1）：`P3-03-WP2+WP3` — `StockWiki` 全量行为实证与静态收尾卡（本地单仓）

> 复制下方 `~~~~text` 块内全部内容，直接粘贴给负责 `StockWiki` 的外包 Harness。

~~~~text
# S6 Stage 3 施工卡：P3-03-WP2+WP3（`StockWiki` 14 脚本 B-03 / B-01 / B-02 + 静态与域环清零，本地单仓）

## 0. 身份、仓位与冻结基线（开工前必验）
- **目标仓库**：`C:\Users\郑曾波\Projects\StockWiki`（**无远端本地单仓**）
- **官方主线与冻结基线**：本地 `master` @ `107fdcb531de937c08ee0815654315d825abee71`（已由总控合入 WP-1：`RefreshRecordStore.publish()` 写前校验 P0 修复 + 消除 2 处 `._publish` 私调）
- **【最高优先级卫生警告】主工作区保护**：
  `C:\Users\郑曾波\Projects\StockWiki` 主工作区存在并行在途的未提交修改（`stockwiki/framework*.py`、`findings.md`/`progress.md`/`task_plan.md`、`tests/test_e2e_real_workspace.py`、`tests/test_runtime_feedback.py`）与未跟踪文件（`stockwiki/admin_identity_change.py`、`stockwiki/issuer_metric_scope.py`、`dashboard_identity_change_cli.py`、`dashboard_issuer_metric_scope_cli.py` 等）。
  - **严禁在主工作区做任何改动、严禁 `git checkout`/`git reset`/`git clean` 主工作区！**
  - 你必须从冻结提交 `107fdcb531de937c08ee0815654315d825abee71` 切出全新独立 worktree 与分支：
    `git -C C:\Users\郑曾波\Projects\StockWiki worktree add -b codex/p3-03-wp23-sw-20261206 C:\Temp\s6a\p3-03-wp23-sw 107fdcb531de937c08ee0815654315d825abee71`
    全程只在 `C:\Temp\s6a\p3-03-wp23-sw` 中施工与测试；**严禁**修改或纳入上述任何在途未跟踪文件！
- **冻结共享规范**：`tools/anti_trick_gate_spec/`（`v2.0.0`，`spec_manifest.json` LF SHA-256 `84568690e8b5d966dd87a63127b642cabe58a31f9bcb45a2680b698a9cd032e4`）**只读禁止修改**。

## 1. 范围裁定（Option A）与严禁越界项
本项目总控已拍板采用 **Option A**：
- **明确不做（禁止越界）**：
  1. **不要**拆分 13 个 `> 600 LOC` 文件（如 `identity_membership_ledger.py`、`runtime_feedback.py`、`quick_scan_work_decision_owner.py`、`public_company_assessments.py` 等——Option A 已将 `<=600L` 列为 advisory）。
  2. **不要**破坏已合入的 WP-1 `RefreshRecordStore.publish()` 写前校验不变量（`tests/test_quick_scan_refresh_records.py` 必须继续全绿）。
  3. **严禁新增任何无正当理由的运行时业务拒绝门禁（`IR-11`）**。

## 2. 必须完成的 2 大工作包（精确到 `file:line`）

### 工作包 WP-2：全包 `B-01`、`B-02` 与入库版 14 脚本 `B-03` 干净 Wheel 端到端实证
1. **入库版 14 脚本 `B-03` Wheel E2E（新增 `tests/test_installed_wheel_b03.py`）**：
   - 现状：仓库中入库测试仅有 `tests/test_regenerate_wiki_installed.py`（1/14 脚本）；原 13 脚本记录绑定在陈旧 SHA `fae2da2`/`73e0996` 上。
   - 实施要求：构建单一离线 wheel → 安装至隔离 venv → 在**空工作目录**且清除 `PYTHONPATH` 下，真实执行全部 **14 个 `[project.scripts]`**：
     `stockwiki`, `stockwiki-assessment`, `stockwiki-assessment-operator`, `stockwiki-analysis-subject`, `stockwiki-identity-bridge`, `stockwiki-issuer-proof`, `stockwiki-membership-request`, `stockwiki-onboarding`, `stockwiki-profile-sources`, `stockwiki-regenerate-wiki`, `stockwiki-research-binding`, `stockwiki-research-source-link`, `stockwiki-security-id-repair`, `stockwiki-feedback-owner`。
   - 除逐一真实调用外，必须验证：F4 故障冷恢复 + 只读路径存储字节零变化（SHA-256 前后一致）+ Windows 与 WSL Linux 均可运行（无硬编码 Windows 路径）。
2. **补全纯域/契约层 `B-01`（新增 `tests/contract/test_p3_03_b01_b02.py`）**：
   - 在新鲜 `-I -B` 子进程中注册 `MetaPathFinder` 阻断 `sqlite3`、`stockwiki.storage`、`stockwiki.ui` 及 CLI 模块，验证剩余 **11 个纯契约/规则模块**均可干净导入并执行核心纯逻辑：
     `quick_scan_rules`, `quick_scan_value_rules`, `quick_scan_conditions`, `quick_scan_facts_contract`, `route_contract`, `analysis_subject_contract`, `dashboard_onboarding_contract`, `dashboard_research_binding_contract`, `research_profile_keys`, `observation_contract`, `assessment_manifest`。
3. **补全非评估服务 `B-02`（纳入 `tests/contract/test_p3_03_b01_b02.py`）**：
   - 使用**不继承任何生产类**的最小 `Protocol` 替身（纯内存 stub）驱动 `WorkDecisionOwnerService`、`QualificationReviewService`、`FactsQueryService` 及 `Onboarding`/`ResearchBinding` 关键路径，验证无真实 SQLite/文件系统依赖。

### 工作包 WP-3：移除 `test_f05` 域环豁免、扩大边界扫描至全仓 322 模块，并清零残留静态债
1. **彻底移除 `tests/test_f05_module_api_boundaries.py:113-136` 的 3 域环豁免（`refresh <-> query <-> delivery`）并扩大扫描**：
   - 现状保留了 6 条跨蓝图域边：
     - `refresh -> query`：`quick_scan_subject_refresh -> quick_scan_query_v2`
     - `query -> refresh`：`quick_scan_query_contract -> quick_scan_subject_authority`
     - `query -> delivery`：`quick_scan_profiles -> quick_scan_delivery`
     - `delivery -> refresh`：`quick_scan_work_decision_owner -> {quick_scan_refresh_records, quick_scan_subject_authority}`、`quick_scan_saved_research_publication -> quick_scan_subject_authority`
   - 实施要求：将共享纯契约/记录基础设施（如 `quick_scan_subject_authority` 与 `quick_scan_refresh_records` 的纯契约层）下沉到单向基础层（保持文件级 `AT-01 == 0`），彻底删除 `test_f05_module_api_boundaries.py:113-136` 的 3 域环豁免，并将 `:24-26, 498, 622, 638` 的扫描覆盖从 `quick_scan_*.py`（69 文件）扩展至全包 `stockwiki/**/*.py`（全部 322 文件）。
2. **清零 `AT-02`（8 → 0）**：
   - `stockwiki/quick_scan_backup_manifest.py:118`（`bad`）、`:137`（`sha256_file`）；
   - `stockwiki/quick_scan_freshness.py:474`（`todo_key`）；
   - `stockwiki/quick_scan_module_refresh.py:66-67`（`question_scope`, `question_scope_id`）；
   - `stockwiki/quick_scan_rows.py:290-292`（`variant_key_text`, `information_time_key`, `entity_rows_by_field`）。
3. **清零 `AT-08`（2 → 0）**：
   - `scripts/run_rehearsal.py:15`、`scripts/warm_parse_cache.py:22` 移除 `sys.path.insert`（使用标准已安装包导入）。
4. **清零 9 处跨模块私有导入**：
   - `stockwiki/dashboard_research_source_link.py:16`（`dashboard_research_binding_contract._contains_locator`）
   - `stockwiki/enrichment.py:12`（`analysis._find_snippet`）
   - `stockwiki/hypothesis_ledger.py:14` & `stockwiki/question_timeline.py:24`（`timeline_review._load_selected_questions`）
   - `stockwiki/regenerate_wiki.py:23`（`analysis._load_selected_questions`）
   - `stockwiki/integrations/dayu_cli.py:19`（`dayu_metadata._now`）
   - `stockwiki/llm_classifier.py:20`（`llm_review._load_dotenv`）
   - `stockwiki/news_import.py:10`（`news_helpers._TITLE_DEDUPE_THRESHOLD`）
   - `stockwiki/ui_summary.py:18`（`ui_wiki._wiki_files`）
   - 将被跨模块复用的符号正式提升为公开名并同步更新调用方。
5. **清零 `AT-06`（67 处延迟导入 → 0，除明确 `# optional-sdk:` 第三方可选依赖外）**：
   - 当前文件级无环（`AT-01 == 0`），绝大多数为可直接提升至顶层的惰性导入；逐一提升至模块顶层并确保零新增循环依赖。
6. **统一只读 URI 构造**：
   - `stockwiki/storage/company_assessment_registry.py:325` 的 `path.as_uri() + "?mode=ro"` 统一改用 `stockwiki/sqlite_uri.py` 的 `existing_database_uri(path)`。
7. **单调收紧 `tests/contract/ratchet_baseline.json`**：
   - `AT-02 == 0`、`AT-08 == 0`、`AT-06 == 0`（或仅剩真正第三方 `# optional-sdk:`）、全仓 `AT-01/03/04/05/07/10/11/13/14 == 0`、`slack == []`。

## 3. 四条铁律防线（严禁破坏）
1. 真实费用/token 限额与 `uncertain` 语义零退化；
2. 安全/脱敏/不可变控制文件与 `RefreshRecordStore.publish()` 写前校验零退化；
3. 历史 SQLite / C06 互操作 / Saga 崩溃恢复 100% 绿证；
4. 无远端本地单仓必须提供**原生 Windows + WSL Linux ext4 双平台全量离线测试 + 联合 `anti_trick_gate_spec coverage`** 等价绿证。

## 4. 【强制】Harness 内部红队自检门禁（`RT-01 ~ RT-07`，交接前必须全部自跑通过！）

- **`RT-01` 规范零漂移与单调棘轮门**：
  ```bash
  python -m tools.anti_trick_gate_spec verify-manifest --spec-dir tools/anti_trick_gate_spec --expected-version 2.0.0
  git show 107fdcb531de937c08ee0815654315d825abee71:tests/contract/ratchet_baseline.json > /tmp/old_sw_baseline.json
  python -m tools.anti_trick_gate_spec baseline-diff --old /tmp/old_sw_baseline.json --new tests/contract/ratchet_baseline.json
  python -m tools.anti_trick_gate_spec ci-contract --root . --config ci_contract.json
  python scripts/run_quality_gate.py
  ```
  要求：`verify-manifest` `valid: true`；`baseline-diff` `valid: true, errors: []`；`scripts/run_quality_gate.py` 全通过（`QUALITY GATE PASSED`）；`AT-02 == 0`、`AT-08 == 0`、`AT-06 == 0`（除真实 `# optional-sdk:`）、`cycles == []`、`slack == []`。

- **`RT-02` 全 14 个 `[project.scripts]` 入口可导入 + 空目录 wheel 实测门**：
  1. 用脚本逐一导入 `pyproject.toml` `[project.scripts]` 全部 14 项 `mod:attr` 验证模块级可调用；
  2. 运行 `tests/test_installed_wheel_b03.py` 与 `tests/contract/test_p3_03_b01_b02.py` 全绿；
  3. 运行 `tests/test_f05_module_api_boundaries.py` 验证 0 域环豁免 + 覆盖全仓 322 模块。
  4. 若改动或重命名了 `quick_scan_*` 任何方法/符号，必跑 `python scripts/check_c06_interop.py --iqs-repo C:\Users\郑曾波\Projects\invest-quick-scan -k "test_c06_qualification_review or test_c06_execution_qualification"` 确认 `interop/` 测试替身同步通过。

- **`RT-03` 双平台 `mypy --warn-unused-ignores` + `ruff` + `compileall` 门**：
  ```bash
  ruff check stockwiki scripts tests
  python -m compileall -q stockwiki scripts
  python -m mypy --platform win32 --warn-unused-ignores stockwiki
  python -m mypy --platform linux --warn-unused-ignores stockwiki
  ```
  要求：两平台 0 error、0 新增 `# type: ignore`、0 未使用 ignore。

- **`RT-04` 双平台全量离线测试 + 联合 `coverage` 等价门（Windows + WSL Linux ext4）**：
  1. 在 Windows worktree 跑通全量离线 pytest（含 `pytest_probe` 产出 `windows` 证据 JSON，且 `interop/` 28 文件或策略登记范围全部符合 `test_policy`）；
  2. 将 worktree 提交用 `git bundle` 克隆至 WSL Linux ext4（如 `/tmp/sw-wp23-linux`），跑通 Linux 全量离线 pytest（含 `pytest_probe` 产出 `linux` 证据 JSON）；
  3. 用 `python -m tools.anti_trick_gate_spec coverage` 联合核账 Windows + Linux 证据，确认 `issues == []`、0 漏测！

- **`RT-05` 主工作区零污染校验门**：
  执行 `git -C C:\Users\郑曾波\Projects\StockWiki status --short`，确认与开工前 100% 一致（未动主工作区任何文件，未把在途脏文件混入本分支）。

- **`RT-06` 独立只读对抗审查门**：
  在最终源码提交冻结后，**新开独立只读审查上下文**对抗审查 `git diff 107fdcb531de937c08ee0815654315d825abee71..HEAD` 与 `RT-01..RT-05` 原始输出，严查：是否真去除了 `test_f05` 3 域环豁免而非换名豁免、`B-03` 是否真实执行全部 14 个脚本而非只查文件存在、重命名跨模块符号后是否连同 `interop/` 全部测试替身同步对齐、是否存在**空壳负例测试（`pytest.raises` 匹配过宽短路）**、提升 `AT-06` 后是否存在导入副作用或性能/平台问题、WSL 证据是否与 Windows 同一 revision、`IR-01..IR-12` 是否零触发。
  - 有任何 P0/P1 必须打回修复并重跑 `RT-01..RT-06`；
  - 全部通过后签署 `docs/plans/s6-p3-03-stockwiki/review/p3-03-wp23/review_receipt.json`（`verdict: "ACCEPTED"`），用 `anti_trick_gate_spec review --revision <source_sha> --root . <receipt>` 校验返回 0 后单独提交。

- **`RT-07` 交接清单**：
  回复必须提供：worktree 路径与分支名（**不要**直接 merge 到主工作区 `master`，留给总控校验并 fast-forward）、冻结源码 SHA、回执提交 SHA、`review_receipt.json` 路径、Windows + WSL Linux 全量测试通过数与联合 `coverage`（`issues: []`）证据、Before → After 量化对照表（`B-03: 1->14`、`B-01: +11`、`B-02: +4`、`test_f05: 69->322 & 0 waiver`、`AT-02: 8->0`、`AT-08: 2->0`、`AT-06: 67->0`、9 跨模块私名→0）、以及独立审查已拦截修复项。
~~~~

---

## 卡 5（Wave 1）：`P3-02-T1A` — `company-wiki` Track 1A（延迟依赖/私名清零 + 安装期 OI-1/2/3 修复 + B-01/B-02/B-03）

> 复制下方 `~~~~text` 块内全部内容，直接粘贴给负责 `company-wiki` 的外包 Harness。

~~~~text
# S6 Stage 3 施工卡：P3-02-T1A（`company-wiki` 延迟依赖与私名清零、安装期修复与 B-01/B-02/B-03 收尾）

## 0. 身份、仓位与冻结基线（开工前必验）
- **目标仓库**：`C:\Users\郑曾波\Projects\company-wiki`（远端 `https://github.com/zhengcb81/company-wiki.git`）
- **官方主线与冻结基线**：`origin/master` @ `0fdbdcd4b4fb0b42a1ae05e0afc3d33421412f86`（已由总控合入 PR #61 `cw-lr` 阅读结果账本，`narrative_artifact_store.py` `AT-07` 已由 10 降至 5）
- **工作方式**：必须在**独立 git worktree + 新分支**（建议分支名 `codex/p3-02-t1a-cwp-20261206`，worktree 如 `C:\Temp\s6a\p3-02-t1a-cwp`，直接从 `origin/master` 最新 HEAD 切出（包含已并线的 PR #61 `0fdbdcd4b4fb0b42a1ae05e0afc3d33421412f86` 及本批次总控规划文档））中开发，严禁污染主工作区，**严禁触碰 `config/source_catalog.yaml`**（交接前必跑 `python scripts/config_doctor.py` 返回 `OK`！）。开工前运行：
  `git fetch origin && git merge-base --is-ancestor 0fdbdcd4b4fb0b42a1ae05e0afc3d33421412f86 origin/master`
- **冻结共享规范**：`tools/anti_trick_gate_spec/`（`v2.0.0`，`spec_manifest.json` LF SHA-256 `84568690e8b5d966dd87a63127b642cabe58a31f9bcb45a2680b698a9cd032e4`）**只读禁止修改**。

## 1. 范围裁定（Option A）与严禁越界项（极重要！）
本项目总控已拍板采用 **Option A**，并将 `company-wiki` Track 1 拆为本卡（T1A）与后续 Wave 2（T1B，剩余 119 处 `AT-07` SQL 归仓）：
- **明确不做（严禁越界）**：
  1. **严禁重组** `src/company_wiki/source_catalog/` 的 290 个平铺文件目录结构；
  2. **严禁大拆** 45 个 `> 700 LOC` 文件（Option A 已列为 advisory，避免大范围扰动 `implementation_identity.code_sha256` 与 `reading_algorithm_hashes`）；
  3. **严禁搬移** `scripts/` 下 101 个已冻结的历史脚本；
  4. **本卡不迁** 剩余 119 处 `AT-07` SQL（留给 Wave 2 `P3-02-T1B`，防止与本卡大规模改导入产生冲突）；
  5. **严禁触碰** `config/source_catalog.yaml` 与 `config/source_acquisition.yaml` 生产配置；
  6. **严禁新增任何无正当理由的运行时业务拒绝门禁（`IR-11`）**，严禁引入 StockWiki 投资研究结论语义。

## 2. 必须完成的 5 项施工任务（精确到 `file:line`）

### 任务 1：清零 `AT-06` 延迟内部导入（`355 -> 0`，仅允许真正第三方可选依赖加 `# optional-sdk:`）
- 现状：`288` 条目 / `355` 处跨 `92` 文件（集中于 `source_catalog/` 204、`automation/` 104、`document_understanding/` 32、`document_normalization/` 10 等；Top 热点：`narrative_evidence.py` 17、`narrative_batch.py` 16、`narrative_model_scoped.py` 15、`reading_identity.py` 15、`service.py` 13、`narrative_decision_inventory.py` 12、`resolver.py` 12、`narrative_generation.py` 11、`automation/cli.py` 9、`official_source_flow.py` 9）。
- 实施要求：
  1. 当前全仓 `AT-01 == 0`（零循环依赖），将所有非可选 SDK 的函数内延迟导入全部提升至模块顶层，**严禁引入任何新循环依赖**（`runtime_import_cycles() == ()` 且 `AT-01 == 0` 必须始终成立！）；
  2. 若确有真正的可选第三方 SDK（如 `lxml` / `docling` / `fitz` / `docx` 等，对应任务 3 基础包安装隔离），明确使用 `# optional-sdk:` 注解并确保有对应基础包安装测试证明其必要性——**严禁给内部 `company_wiki.*` 导入滥贴 `# optional-sdk:` 绕过机检**！
  3. 同步收紧 `tests/contract/ratchet_baseline.json` 中 `AT-06` 至 `0`（仅剩合法 `# optional-sdk:` 不计入）。

### 任务 2：清零 `AT-02` 私有别名导出（`75 -> 0`）+ 修复 2 处工具导入私有 `_bounded_process`
- 精确位置：
  1. `AT-02`（75 处跨 13 文件）：`narrative_group_candidates.py` (24)、`narrative_candidates.py` (22)、`narrative_business_meaning.py` (8)、`narrative_neighbors.py` (6)、`narrative_evidence.py` (4)、`narrative_business_groups.py` (2)、`narrative_pdf_groups.py` (2)、`narrative_reading_admission.py` (2)，以及 5 处单点（`automation/worker_process.py:41`、`bounded_process.py:15`、`extraction_quality.py:139`、`local_reconcile.py:1178`、`normalizer.py:129`）→ 全部以清晰公开名直接定义，同步更新内部引用并保持既有公开 API 与 `test_layer_public_boundaries.py` 全绿；
  2. `tools/pre_push_gate.py:49` 与 `tools/run_source_system_tests.py:24`：将私有导入 `company_wiki._bounded_process`（含 `# noqa: E402`）改为公开 `company_wiki.bounded_process`。

### 任务 3：关闭 P3-02B 安装态遗留项 `OI-1` / `OI-2` / `OI-3`
- 精确位置与修复要求：
  1. **OI-1（安装态默认路径报错不可操作）**：`src/company_wiki/resource_budget.py:55-57`（`budget_policy_path`）、`src/company_wiki/model_config.py:34`（`repository_models_path`）、`src/company_wiki/runtime_config.py:36`（`WIKI_ROOT`）在安装态 wheel 中回退到 `<venv>/Lib/config/...` 并抛裸 `FileNotFoundError`。改为：若显式环境变量/参数未提供且默认文件不存在，抛出**清晰可操作的配置错误**（明确点名所需环境变量如 `COMPANY_WIKI_BUDGET_CONFIG` / 对应配置文件路径），且保持仓库源码态既有行为不变。
  2. **OI-2 & OI-3（基础包安装态急切导入 `lxml`/`docx_parser`）**：`src/company_wiki/document_normalization/__init__.py:28` 当前急切导入 `docx_parser`（拖入可选依赖 `lxml`），导致仅安装基础包（base-only install，不含可选 parser extras）时 4/11 控制台脚本（`company-wiki-identify`、`company-wiki-narrative-read`、`company-wiki-narrative-batch`、`company-wiki-source-catalog`）连 `--help` 都失败！改为延迟/按需解析可选解析器依赖（使用合法 `# optional-sdk:` 仅包裹第三方可选包），确保 **11/11 个 `[project.scripts]` 在 base-only 干净 wheel 环境下 `--help` 全部返回 0**！

### 任务 4：补齐 `B-01`（`source_contract`）与 `B-02`（`narrative_batch` 协议注入）边界缺口
1. **B-01 补全**：在 `tests/unit/test_source_contract_reader_port.py:108`（及统一 B-01 隔离测试）中，用新鲜 `-I -B` 子进程 `MetaPathFinder` 同时阻断 `sqlite3`、`company_wiki.catalog_storage`、`company_wiki.source_catalog`、`company_wiki.automation`、`company_wiki.document_model`、`company_wiki.document_understanding`、`company_wiki.app`，验证 `source_contract`、`document_model`、`document_understanding` 三层纯洁性。
2. **B-02 补全**：消除 `src/company_wiki/automation/narrative_batch.py:1318-1319,1423-1424` 硬编码直接构造具体类 `AutomationStore(db_path)` / `NarrativeRunStore(db_path)` 的耦合，提供可注入存储 `Protocol` 端口的入口（保持原有 CLI/默认路径构造行为 100% 兼容）；新增纯 `B-02` 合同测试，使用**不继承具体 store 的纯内存 `Protocol` 替身**驱动 `narrative_batch` 核心执行与恢复路径（无需 monkeypatch 内部类和调用私有 `_run_prepared`）。

### 任务 5：在最终改动后的安装态 Wheel 上复跑 `B-03` 公开读取与恢复验收
- 扩展并跑通 `tests/contract/test_installed_package_acceptance.py`：
  - 验证 **11/11 个 `[project.scripts]`** 在 base-only 干净隔离 venv 空目录无 `PYTHONPATH` 下 `--help` 全通过（闭合 OI-2/OI-3）；
  - 验证 OI-1 缺失预算/模型配置时在安装态给出可操作环境变量提示；
  - 验证 `source-read`、`narrative-read`、`narrative-batch` 公开读取、拒绝与冷重启恢复在最终 wheel 下全通过。

## 3. 四条铁律防线（严禁破坏）
1. 真实费用/token/时间/空间预算上限与 `uncertain` 防重发零退化；
2. 不可变原件、SHA-256 与 `config/source_catalog.yaml` 零触碰（`python scripts/config_doctor.py` 必过）；
3. 历史 SQLite / 叙述批处理 / 已付费响应冷恢复与 `implementation_identity` 兼容性零退化；
4. Windows + Linux 双平台全量离线 `ci.yml` 100% 绿证。

## 4. 【强制】Harness 内部红队自检门禁（`RT-01 ~ RT-07`，交接前必须全部自跑通过！）

- **`RT-01` 规范零漂移与单调棘轮门**：
  ```bash
  python scripts/config_doctor.py
  python -m tools.anti_trick_gate_spec verify-manifest --spec-dir tools/anti_trick_gate_spec --expected-version 2.0.0
  git show 0fdbdcd4b4fb0b42a1ae05e0afc3d33421412f86:tests/contract/ratchet_baseline.json > /tmp/old_cwp_baseline.json
  python -m tools.anti_trick_gate_spec baseline-diff --old /tmp/old_cwp_baseline.json --new tests/contract/ratchet_baseline.json
  python -m tools.anti_trick_gate_spec ci-contract --root . --config ci_contract.json
  python -m pytest tests/contract/test_anti_trick_gates.py tests/contract/test_layer_public_boundaries.py -q
  ```
  要求：`config_doctor.py` OK；`verify-manifest` `valid: true`；`baseline-diff` `valid: true, errors: []`（`AT-06 -> 0`、`AT-02 -> 0`、`AT-01/08/11/13/14 == 0`、`cycles == []`、`slack == []`）；`test_layer_public_boundaries.py` 全绿；`ci-contract` `valid: true`。

- **`RT-02` 全 11 个 `[project.scripts]` 模块级可导入 + Base-Only 空目录 Wheel 实测门**：
  1. 逐一导入 `pyproject.toml` `[project.scripts]` 全部 11 项 `mod:attr`（`company-wiki-source-export`, `company-wiki-collect-announcement`, `company-wiki-source-catalog`, `company-wiki-source-read`, `company-wiki-source-query`, `company-wiki-company-sources`, `company-wiki-source-export-v2`, `company-wiki-identify`, `company-wiki-transcript-import`, `company-wiki-narrative-read`, `company-wiki-narrative-batch`）验证可调用；
  2. 跑通 `tests/contract/test_installed_package_acceptance.py`（验证 11/11 base-only `--help` + OI-1 错误提示 + 公开读取与冷恢复）。

- **`RT-03` 双平台 `mypy --warn-unused-ignores` + `ruff` + `compileall` 门**：
  ```bash
  ruff check src tests/unit tests/contract tools/feedback_loop tools/pre_push_gate.py tools/run_source_system_tests.py
  python -m compileall -q src tools/feedback_loop
  python -m mypy --platform win32 --warn-unused-ignores src
  python -m mypy --platform linux --warn-unused-ignores src
  ```
  要求：两平台 0 error、0 新增 `# type: ignore`、0 新增 `follow_imports = "skip"`/`"silent"`。

- **`RT-04` 严查假 `# optional-sdk:` 与反例探针**：
  用 grep 审计全仓所有 `# optional-sdk:` 注解，**确认 100% 仅用于真正第三方可选依赖（如 `lxml`/`docling`/`fitz`/`docx`），0 处贴在 `company_wiki.*` 内部导入上**！并跑通脱敏与轮转合规测试套件。

- **`RT-05` 真实双平台全量离线 CI 门（含 `workflow_dispatch`）**：
  推送分支、创建指向 `master` 的 PR，并用 `workflow_dispatch` 触发 `.github/workflows/ci.yml`；**必须等到全部 28 个 Job（Windows 8 分片 + Linux 8 分片 + 双平台 8 fixtures + 联合 `coverage`）全绿（0 skipped required jobs）**，记录精确 Run URL。

- **`RT-06` 独立只读对抗审查门**：
  在最终源码提交冻结后，**新开独立只读审查上下文**对抗审查 `git diff 0fdbdcd4b4fb0b42a1ae05e0afc3d33421412f86..HEAD` 与 `RT-01..RT-05` 原始结果，严查：是否有内部导入被假冒 `# optional-sdk:` 掩盖、提升顶层导入后是否拖慢或破坏 base-only 入口、是否误改 `config/source_catalog.yaml` 或 `implementation_identity` 语义、`narrative_batch` 协议注入是否仍兼容所有既有调用、是否存在**空壳负例测试（`pytest.raises` 匹配过宽短路）**、`IR-01..IR-12` 是否零触发。
  - 有任何 P0/P1 必须打回修复并重跑 `RT-01..RT-06`；
  - 全部通过后签署 `docs/plans/ecosystem-quality-audit-2026-11-27/review/p3-02-t1a/review_receipt.json`（`verdict: "ACCEPTED"`），用 `anti_trick_gate_spec review --revision <source_sha> --root . <receipt>` 校验返回 0 后单独提交。

- **`RT-07` 交接清单**：
  回复必须提供：分支名、PR URL、冻结源码 SHA、回执提交 SHA、`review_receipt.json` 路径、双平台 `workflow_dispatch` + PR CI Run URL、Before → After 量化对照表（`AT-06: 355->0`、`AT-02: 75->0`、base-only `--help`: `7/11 -> 11/11`、OI-1/OI-2/OI-3 闭环、B-01/B-02/B-03 证据、`config_doctor.py` OK）、以及独立审查已拦截修复项。
~~~~

---

## 卡 6（Wave 2 — 已定稿可发，Stage-3 最后一张外包卡）：`P3-02-T1B` — `company-wiki` 剩余 129 处 `AT-07` SQL 归仓卡

> **✅ 已定稿可立即派发**：卡 5（`P3-02-T1A`，PR #62）与 CI 双平台修复（PR #63）均已合入 `company-wiki@master`，下方基线已填入最新 `origin/master` SHA **`a25483133317e5410d860f1d70395b6e69613208`**，并校准为实仓精确的 **12 个文件共 129 处 `AT-07` SQL**，直接复制下方代码块给外包 Harness 即可。

~~~~text
# S6 Stage 3 施工卡（Wave 2，Stage-3 最后一张外包卡）：P3-02-T1B（`company-wiki` 剩余 129 处 `AT-07` SQL 归仓）

## 0. 身份、仓位与冻结基线（开工前必验）
- **目标仓库**：`C:\Users\郑曾波\Projects\company-wiki`（远端 `https://github.com/zhengcb81/company-wiki.git`）
- **官方主线与冻结基线**：`origin/master` @ **`a25483133317e5410d860f1d70395b6e69613208`**（已合入 PR #61 `cw-lr`、PR #62 卡 5 `P3-02-T1A` 及 PR #63 CI 双平台修复；当前 `ratchet_baseline.json` 精确计数：`AT-01=0, AT-02=0, AT-05=1, AT-06=0, AT-07=129 [12 文件], AT-08=0, AT-10=21, AT-11/13/14=0`，`cycles=0/0/0`）
- **工作方式（务必严格遵守防 CRLF 坑）**：
  - 必须在**独立干净 LF git worktree + 新分支**中开发：
    ```powershell
    git -C C:\Users\郑曾波\Projects\company-wiki -c core.autocrlf=false worktree add -b codex/p3-02-t1b-cwp-sql-20261207 C:\Temp\s6a\p3-02-t1b-cwp a25483133317e5410d860f1d70395b6e69613208
    git -C C:\Temp\s6a\p3-02-t1b-cwp config core.autocrlf false
    ```
  - **严禁触碰主工作区 `C:\Users\郑曾波\Projects\company-wiki` 与生产配置 `config/source_catalog.yaml`**（交接前必跑 `python scripts/config_doctor.py` 返回 `OK`）。
  - **Windows 本地测试运行时注意事项**：请使用系统 `python`（Python 3.13，勿用主目录 `.venv\Scripts\python.exe` 以免 uv 3.14 `_ssl` DLL 报错），并始终设置：
    `PYTHONPATH=C:\Temp\s6a\p3-02-t1b-cwp\src`（防 user site-packages `.pth` 串读主仓 `src`）、`COMPANY_WIKI_NETWORK=blocked`、`COMPANY_WIKI_REAL_LLM=0`、`PYTHONUTF8=1`、`PYTHONDONTWRITEBYTECODE=1`（跑 `test_public_canonical_browser.py` 时加 `CWP_SW_CHECKOUT=C:\Users\郑曾波\Projects\StockWiki`）。
- **冻结只读文件（严禁修改）**：
  - `tools/anti_trick_gate_spec/`（`v2.0.0`，`spec_manifest.json` LF SHA-256 `84568690e8b5d966dd87a63127b642cabe58a31f9bcb45a2680b698a9cd032e4`）
  - `ci_contract.json`
  - `config/source_catalog.yaml`
  - **`.github/workflows/ci.yml` 与 `tests/contract/test_anti_trick_gates.py` 中的 `STORAGE` / `--storage` 列表**（当前已登记的存储层目录与仓储文件已完全够用，**严禁扩加业务模块进 `--storage` 作弊消零！**）

## 1. 范围裁定（Option A）与严禁越界项
- **聚焦目标**：将全仓剩余 **12 个文件共 129 处 `AT-07` SQL** 全部迁入**已登记的单一存储属主层**，使 **`AT-07: 129 -> 0`**，且 `AT-01/02/06/08/11/13/14` 保持 `0`、`cycles == 0/0/0`、`0 slack`。
- **明确不做**：
  - 不重组 `src/company_wiki/source_catalog/` 平铺目录、不强拆无关 `> 700 LOC` 大文件、不搬移 `scripts/` 历史脚本；
  - 不新增任何无理运行时拒绝门禁（`IR-11`）；
  - 不改变 `service.SourceCatalog`（纯存储属主）与 `catalog_facade.SourceCatalog`（组合公开入口）的既有契约，不破坏跨仓消费方（`StockWiki`/`filing-fetch`/`revenue-forecast`/`investment-dashboard`）；
  - 不允许任何上层业务模块在抽离后保留运行态 `sqlite3` 导入或拼接 SQL 字符串走私进仓储层。

## 2. 必须完成的施工任务：12 个文件共 129 处 `AT-07` SQL 全量归仓

当前 `a25483133` 已在 `.github/workflows/ci.yml` 与 `tests/contract/test_anti_trick_gates.py` 中正式登记的 `--storage` 属主位置为：
- `src/company_wiki/catalog_storage/`（整个目录）
- `src/company_wiki/source_catalog/store.py`
- `src/company_wiki/automation/{attempt_repo,effect_repo,event_repo,idempotency,job_repo,narrative_run_repo,narrative_run_transactions,unit_of_work}.py`

请将以下 **12 个文件共 129 处 `AT-07` SQL** 全部迁入上述既有存储属主层（无需改动 `--storage` 白名单）：

### A. `automation/` 组（5 个文件，76 处 `AT-07`）
1. `src/company_wiki/automation/narrative_run_store.py`（**38** 处）→ 迁入 `src/company_wiki/automation/narrative_run_repo.py` 与 `narrative_run_transactions.py`；
2. `src/company_wiki/automation/migrations.py`（**20** 处）→ 迁入 `src/company_wiki/catalog_storage/` 纯存储迁移模块（例如 `catalog_storage/automation_migrations.py` 或合并至 `catalog_storage/automation_database.py`）；`automation/migrations.py` 仅保留薄门面/兼容导出（如测试或调用方需要）；
3. `src/company_wiki/automation/execution_snapshot.py`（**7** 处）→ 迁入 `src/company_wiki/automation/job_repo.py` / `attempt_repo.py` / `unit_of_work.py`（或 `catalog_storage/`）；
4. `src/company_wiki/automation/dag_persistence.py`（**6** 处）→ 迁入 `src/company_wiki/automation/job_repo.py` / `unit_of_work.py`（或 `catalog_storage/`）；
5. `src/company_wiki/automation/store_transactions.py`（**5** 处）→ 迁入 `src/company_wiki/automation/unit_of_work.py`。

### B. `source_catalog/` 组（7 个文件，53 处 `AT-07`）
6. `src/company_wiki/source_catalog/scanner.py`（**19** 处）→ 迁入 `src/company_wiki/catalog_storage/` 扫描仓储；
7. `src/company_wiki/source_catalog/financial_statements/repository.py`（**13** 处）→ 迁入 `src/company_wiki/catalog_storage/` 财报仓储（保留 `financial_statements/repository.py` 公开兼容入口与既有 monkeypatch/异常语义）；
8. `src/company_wiki/source_catalog/activation.py`（**6** 处）→ 迁入 `src/company_wiki/catalog_storage/`；
9. `src/company_wiki/source_catalog/assertion_records.py`（**6** 处）→ 迁入 `src/company_wiki/catalog_storage/`；
10. `src/company_wiki/source_catalog/narrative_artifact_store.py`（**5** 处）→ 迁入 `src/company_wiki/catalog_storage/`；
11. `src/company_wiki/source_catalog/prompt_injection.py`（**3** 处）→ 迁入 `src/company_wiki/catalog_storage/`；
12. `src/company_wiki/source_catalog/producer_journal.py`（**1** 处）→ 迁入 `src/company_wiki/catalog_storage/`。

### 关键架构与不变量约束（铁红线）
1. **依赖方向严守单向（`test_layer_public_boundaries.py` 113/113 全绿）**：
   - `src/company_wiki/catalog_storage/` 属于下层纯存储模块，**禁止向上导入 `source_catalog` / `automation` 业务编排模块**；每个新建模块必须声明显式 `__all__`；
   - 保持 `0 / 0 / 0` 环依赖（`AT-01 == 0`）、`0` 新增延迟导入（`AT-06 == 0`）、`0` 新增私有别名（`AT-02 == 0`）。
2. **4 条铁红线零回退**：
   - SQLite 表结构、旧库多版本升级迁移（`migrations.py`）、`PRAGMA`（`WAL`/`foreign_keys`/`busy_timeout`/`query_only`）、事务边界（`BEGIN IMMEDIATE`/savepoint/rollback）与锁粒度 100% 等价；
   - 付费响应、预算控制、单次 `uncertain` 封口防重发、批处理冷恢复与 `readonly` 零写语义 100% 保持；
   - 异常分类（如捕获 `sqlite3.Error` / `IntegrityError` / `OperationalError`）可在存储层通过 `is_storage_error` 或存储层异常转换保持精确等价，避免上层保留运行态 `import sqlite3`；
   - **严防破坏测试 monkeypatch 晚绑定**：若测试对某模块函数打桩，引用处使用模块属性访问（`mod.func(...)`）而非按值提升绑定，严禁让既有负例回归守卫沉默失效！
3. **实质性 B-01 / B-02 隔离证明**：
   - 新增专门测试文件（例如 `tests/unit/test_p3_02_t1b_storage_isolation.py`）：
     - **B-01**：在新鲜子进程中用 `MetaPathFinder` 阻断 `sqlite3` 与存储引擎实现，**真正导入并执行**被抽离的上层业务模块逻辑（不得提前短路、不得跳过执行，配合 AST 检查证实上层无运行态 `sqlite3` 与字面 SQL）；
     - **B-02**：用不继承具体 SQLite 类的**纯内存 `Protocol` 替身**驱动关键上层逻辑（含正向路径 + 篡改/冲突负例），禁止 `<3.11 skipif`、禁止宽泛 `pytest.raises(Exception)`。
4. **单调收紧 `tests/contract/ratchet_baseline.json`**：
   - 重新生成基线：`AT-07: 129 -> 0`、`AT-01/02/06/08/11/13/14 == 0`、`AT-05 == 1`、`AT-10 == 21`、所有新文件登记入 `source_files`、`0 slack`、`0/0/0` 环。

## 3. 【强制】Harness 内部红队自检门禁（`RT-01 ~ RT-07`）
- **`RT-01` 配置卫生 + 反作弊 v2 零松弛门**：
  ```powershell
  python scripts/config_doctor.py
  python -m tools.anti_trick_gate_spec verify-manifest --spec-dir tools/anti_trick_gate_spec --expected-version 2.0.0
  python -m tools.anti_trick_gate_spec ci-contract --root . --config ci_contract.json
  python -m pytest tests/contract/test_anti_trick_gates.py tests/contract/test_layer_public_boundaries.py -q
  ```
  并用 `baseline-diff` 对照 `a25483133317e5410d860f1d70395b6e69613208` 验证 `valid: true, errors: []`（`AT-07: 129 -> 0`，`AT-02/06 == 0`，`cycles == 0/0/0`，`slack == []`）。
- **`RT-02` 11/11 `[project.scripts]` + 安装态 Wheel + 旧库迁移/冷恢复全绿**：
  - 验证全部 11 个 `[project.scripts]` 模块级可导入可调用；
  - 跑通 `tests/contract/test_installed_package_acceptance.py`、`tests/contract/test_public_canonical_browser.py`（带 `CWP_SW_CHECKOUT`）、新建 B-01/B-02 隔离测试，以及全部迁移/冷恢复/扫描/财报/批处理单测与集成测试。
- **`RT-03` 双平台 `mypy` + `ruff` + `compileall` + LF 洁净门**：
  ```powershell
  python -m ruff check src tests/unit tests/contract tools/feedback_loop tools/pre_push_gate.py tools/run_source_system_tests.py
  python -m compileall -q src tools/feedback_loop scripts tests
  python -m mypy --platform win32 src
  python -m mypy --platform linux src
  ```
  要求：两平台标准 `mypy src` 均 **0 error**；`git diff a25483133..HEAD` 中 **0 新增 `# type: ignore`**、**0 CRLF 文件**、`git diff --check` 洁净。
- **`RT-04` 严查伪白名单与 SQL 等价性**：
  - 确认 `.github/workflows/ci.yml`、`tests/contract/test_anti_trick_gates.py`、`ci_contract.json`、`tools/anti_trick_gate_spec/`、`config/source_catalog.yaml` 相对 `a25483133` **全部零修改**；
  - 逐条核对抽离出的 129 处 SQL 文本、参数顺序、事务/回滚边界与旧库迁移兼容性无漂移。
- **`RT-05` 真实双平台全量离线 CI 门（含 `workflow_dispatch`）**：
  - 推送分支、创建指向 `master` 的 PR，并用 `workflow_dispatch` 触发 `.github/workflows/ci.yml`；
  - **必须等到 `workflow_dispatch` 全部 28 个 Job（双平台 16 分片 + 8 fixtures + `Verified release`）与 `PR CI`（Ubuntu + Windows `module-tests`）全部全绿**，记录精确 Run URL。
- **`RT-06` 独立只读对抗审查 + 规范 LF 回执验签门**：
  - 在最终源码提交冻结后，**新开独立只读审查上下文**（禁止写文件）逐文件对抗审查 `a25483133317e5410d860f1d70395b6e69613208..HEAD`：核查 129 处 SQL 等价性、事务原子性与锁、旧库迁移、付费/批处理冷恢复、无反向 `storage -> business` 走私、B-01 不短路、B-02 纯内存不继承、无被破坏的 monkeypatch 回归守卫；
  - 有任何 P0/P1 必须打回修复并重跑 `RT-01..RT-06`；
  - 0 P0/0 P1 后，用**纯 LF 字节**（`b"\r\n" not in raw`）计算所有修改/新增文件的 `file_sha256`，签署 `docs/plans/ecosystem-quality-audit-2026-11-27/review/p3-02-t1b/review_receipt.json`（`schema_version: "anti-trick-review-receipt/1"`, `verdict: "ACCEPTED"`），运行：
    ```powershell
    python -m tools.anti_trick_gate_spec review docs/plans/ecosystem-quality-audit-2026-11-27/review/p3-02-t1b/review_receipt.json --revision <FROZEN_SOURCE_SHA> --root .
    ```
    确认返回 `{"errors": [], "valid": true}`（exit 0）后单独提交并推入 PR。
- **`RT-07` 交接清单**：
  回复必须提供：分支名、PR URL、冻结源码 SHA、回执提交 SHA、`review_receipt.json` 路径、`workflow_dispatch` + `PR CI` Run URL、Before → After 量化对照表（`AT-07: 129 -> 0`、`AT-02/06: 0`、环依赖 `0/0/0`、Win/Linux `mypy` 0 error、`config_doctor.py` OK、B-01/B-02 实证）以及独立审查已拦截修复项。
~~~~

---

## 卡 7（Wave 2 — 待卡 3 `P3-01-A+B1` 并线后再发）：`P3-01-B2` — `StockQAbyLLM` External Search & Continuation SQL 归仓卡

> **⚠️ 派发时机**：务必等 **卡 3（`P3-01-A+B1`）合并入 `StockQAbyLLM@master` 后**，将下方 `<POST_AB1_MASTER_SHA>` 替换为最新 `origin/master` HEAD 再复制粘贴给外包 Harness。

~~~~text
# S6 Stage 3 施工卡（Wave 2）：P3-01-B2（`StockQAbyLLM` 外部搜索与续查 SQL 归仓 `src/storage/`）

## 0. 身份、仓位与冻结基线（开工前必验）
- **目标仓库**：`C:\Users\郑曾波\Projects\StockQAbyLLM`（远端 `https://github.com/zhengcb81/StockQAbyLLM.git`）
- **官方主线与冻结基线**：`origin/master` @ `<POST_AB1_MASTER_SHA>`（已合入卡 3 `P3-01-A+B1`）
- **工作方式**：必须在**独立 git worktree + 新分支**（建议分支名 `codex/p3-01-b2-qa-ext-sql-20261206`，worktree 如 `C:\Temp\s6a\p3-01-b2-qa`）中开发。
- **冻结共享规范**：`tools/anti_trick_gate_spec/`（`v2.0.0`，`spec_manifest.json` LF SHA-256 `84568690e8b5d966dd87a63127b642cabe58a31f9bcb45a2680b698a9cd032e4`）**只读禁止修改**。

## 1. 范围裁定（Option A）与严禁越界项
- **聚焦目标**：仅抽离外部搜索日志与外部续查两个模块的 **35 处 `AT-07` SQL** 至 `src/storage/`，并从 `STORE_SQL_ADAPTERS` 中正式摘除这 2 个文件（`11 -> 9`）。
- **明确不做**：不碰 `quick_scan_work_store.py` SQL、不碰 `question_pack`/`saved_publication`/`refresh_admission`、不碰 13 业务 `ContextVar`、不做 `>600L` 大拆、严禁新增无理运行时拒绝门禁（`IR-11`）。

## 2. 必须完成的施工任务（精确到 `file:line`）
1. **迁移 35 处 `AT-07` SQL 到 `src/storage/` 新建专属仓储**（例如 `src/storage/external_search_repo.py` + `src/storage/external_continuation_repo.py`，复用 `src/storage/sqlite_engine.py`）：
   - `src/utils/quick_scan_external_journal.py:135,138,159,163,221,303,312,395,428,445,453,473,479,507,545,626,629,667,706,802,812,823`（22 处）
   - `src/utils/quick_scan_external_continuation.py:69,83,94,113,174,188,197,204,247,254,260,304,326`（13 处）
2. **摘除白名单**：从 `tests/unit/test_quick_scan_module_boundaries.py:22-34` 的 `STORE_SQL_ADAPTERS` 中永久移除 `quick_scan_external_journal.py` 与 `quick_scan_external_continuation.py`。
3. **行为实证与付费续查冷恢复护航**：
   - 补齐 `B-01`（新鲜子进程 `MetaPathFinder` 阻断 `sqlite3` 与 `src.storage` 验证上层业务纯洁性）与 `B-02`（纯内存非继承 `Protocol` 替身测试）；
   - 验证付费外部搜索与续查银行（`stockqa-continuation-bank`）在崩溃/未知结果下的冷恢复与 **0 重复计费/0 重复外呼** 不变量 100% 通过！
4. **单调收紧 `tests/contract/ratchet_baseline.json`**：`AT-07` 再净减 `35`（`72 -> 37`），0 回退，0 slack。

## 3. 【强制】Harness 内部红队自检门禁（`RT-01 ~ RT-07`）
- **`RT-01`**：`verify-manifest v2.0.0` `valid: true`；`baseline-diff --old <POST_AB1_MASTER_SHA> --new tests/contract/ratchet_baseline.json` `valid: true, errors: []`（`AT-07` 净降 35）；`scan --strict --no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14` 通过；`test_quick_scan_module_boundaries.py` 通过且 `STORE_SQL_ADAPTERS` 缩减 2 项；`ci-contract` `valid: true`。
- **`RT-02`**：全 18 个 `[project.scripts]` 模块级可导入，重点回归 `stockqa-continuation-bank` 与全部 external context/journal/continuation 测试。
- **`RT-03`**：`ruff` + `compileall` + 双平台 `mypy --platform win32 --warn-unused-ignores` & `mypy --platform linux --warn-unused-ignores`（`src main.py main_with_llm.py scripts`）全 0 error、0 新增 `# type: ignore`。
- **`RT-04`**：脱敏/轮转合规套件全绿；严查事务原子性、只读连接隔离与付费续查防重发反例。
- **`RT-05`**：推送分支、创建 PR，并分别 `workflow_dispatch` 跑绿 `.github/workflows/ci.yml` 与 `.github/workflows/installed-wheel.yml`（Windows + Linux + `coverage` + 18/18 安装态脚本全绿）。
- **`RT-06`**：冻结源码后新开独立只读对抗审查，严查付费外部搜索账本原子性、SQL 参数化防注入、事务回滚一致性与冷恢复，0 P0/P1 后签署 `docs/plans/s6-p3-01-stockqa/review/p3-01-b2/review_receipt.json`（`anti_trick_gate_spec review` exit 0）单独提交。
- **`RT-07`**：提交完整交接包（分支/PR/源码 SHA/回执 SHA/双 workflow Run URL/Before→After 量化对照表/已拦截修复项）。
~~~~
