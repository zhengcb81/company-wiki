# P3-R05 · investment-dashboard 第二梯队返工卡（根治 33/38 `cause=` 缺失与静态链空白）

> **优先级**：第二梯队（`P3-05` 曾标完成 `c7a4fafe5`，但审计证实 13 个 adapter 文件 33/38 处 `fail()` 仍缺 `cause=`、基线留 8 槽松弛、CI 零静态检查、`metrics_publish`/`uvicorn` 缺轮转日志）。
> **前置依赖**：必须先完成 [`P3-00`](p3-00-anti-trick-gate-v2.md) 并冻结 `anti_trick_gate_spec` v2.0.0。
> **规范基准**：遵从 [p3-remediation-spec.md](../p3-remediation-spec.md)。

> 12 月 2 日第二批的 [DASH-G04 · Dashboard 能力误报](g8-dashboard-capabilities.md) 单独占用 `C:/Temp/s6a/dash-r05`。整卡继续引用该切片的红绿和最终源码，统一规范与其余事项仍由原 owner 负责。

## 一、工区、基线与写入边界

- **所属仓库**：`investment-dashboard`（`C:/Users/郑曾波/Projects/investment-dashboard`，基线 `origin/main@c7a4fafe5`）
- **建议独立工区与分支**：`C:/Temp/s6a/dash-r05`，分支 `codex/s6-p3-r05-dashboard-remediation`
- **已知 Phase 3 已修（零误报，保持兼容）**：幽灵 `correlation_id`、`_RuntimeLog` 锁与轮转、`cwp_stream.py` `child_result()`、前端 4 文件 `correlationId` 透传均已落地；`request_feedback.py:536-539` 已有 `_warn_delivery`。
- **允许写入范围**：
  - 本仓 `anti_trick_gate_spec/` 同步副本、`ratchet_baseline.json`、`test_policy.json`、`tests/contract/*`
  - `backend/dashboard/adapters/common.py` 及全部 13 个 adapter 文件、`backend/dashboard/request_feedback.py`、`backend/dashboard/feedback_owner.py`、`backend/dashboard/metrics_publish.py`、`scripts/generate_contract.py`、`uvicorn`/标准 `logging` 轮转日志桥、脱敏模块
  - `pyproject.toml`、`.github/workflows/*.yml`、`.githooks/pre-push`、被删回归测试核查恢复与 B-04 测试
  - `docs/plans/s6-p3-05-dashboard/review/p3-r05/`
- **禁止触碰（保护路径）**：
  - 严禁破坏已验收的 M0–M9 API 路由、前端 `correlationId` 展示协议、既有公开端口与 HTTP 响应 schema。

## 二、逐项治本施工要求

1. **从 API 签名层面根治 AP-10：清零 33/38 处无 `cause=` 的 `fail()`（`RC-07`）**：
   - 在 `backend/dashboard/adapters/common.py` 中，将 `except` 块内构造失败结果统一收口为强制关键字参数 `fail_from(..., *, cause: BaseException)`（缺 `cause` 即静态+运行期 `TypeError`），一次性迁移其余 **13 个 adapter 文件共 33 处 `fail()`**，禁止只在试点文件 `cwp_stream.py` 生效；
   - 修复 `request_feedback.py:383-384` `_log_outcome` 丢弃 `bool` 返回值的问题（由日志器自负双失败告警）；
   - 修复 `feedback_owner.py:265-266` 静默吞 `(ValueError, RecursionError)`，记录脱敏错误链。
2. **补齐漏网入口与 `uvicorn`/标准 `logging` 轮转文件桥（`RC-07`）**：
   - 将 `backend/dashboard/metrics_publish.py:80-107` 与 `scripts/generate_contract.py` 接入统一预导入 `cli_bootstrap`（过 `AT-14`）；
   - 为 `uvicorn` 及 `cwp_stream.py:39`、`job_references.py:21` 所用标准 `logging` 挂载统一根包轮转文件 Handler（禁止掉入无脱敏 `lastResort`）。
3. **同步 `P1-00 v2`、收紧 8 槽松弛与补全 32 向量脱敏（`RC-02` / `RC-06`）**：
   - 同步 v2.0.0 与 `spec_manifest.json`；收紧 `ratchet_baseline.json` 消除 **8 个 `AT-11` 松弛槽位**并通过 `--no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14`；
   - 补齐裸 `Basic <b64>` 与单 token URL userinfo（`https://tok@host`）等脱敏模式，100% 通过 32 向量脱敏套件与 `R01–R05`。
4. **补全 CI 静态检查链并核查测试排除/删除（`RC-04` / `RC-05` / `RC-08`）**：
   - 补齐 CI 与本地 `.githooks/pre-push` 缺失的 **全规则 `ruff check`、`python -m compileall -q`、全包 `mypy`** 与独立门禁扫描（过 `ci-contract`）；
   - 逐一复核 P1/P2 标为 `@pytest.mark.live` 的 **14 处测试** 及提交 `f429a849` 删除的 2 个回归文件（`test_quickscan_history_links.py`、`test_combined_bounds.py`）：可离线化用例全部恢复进默认 CI，确属外部真接口的登记在 `s6-test-policy/2` 并锁定 `min_ci_executed_cases`；
   - B-04 接入 Windows `assert_no_new_console_windows` 与真双 OS 进程并发轮转（R04）。
5. **运行时业务门禁去除与放松（19 条 → `7 REMOVE` / `7 RELAX` / `5 KEEP`，逐行详表见 [p3-runtime-gate-relaxation.md](../p3-runtime-gate-relaxation.md#m09-investment-dashboardc7a4fafe5--19-条7-remove--7-relax--5-keep)）**：
   - **彻底去除 7 条 `REMOVE`**：`DASH-G01`（`quickscan_projection.py` + `QuickScan.tsx` 去掉仅限 `formal`/需 `release_authority` 隐藏与拒 `aggregate_score`，改为状态徽章全展示）、`DASH-G02`（`storage/views.py` 去 100 视图与 64 KiB 硬限加分页）、`DASH-G03`（`http.py:108` 忽略未知查询参数，适配器去运行时冻结 OpenAPI 闭集合 502）、`DASH-G04`（`capabilities.py:51-57` 去 32 项/512 字拒绝）、`DASH-G05`（`ff_job.py`/`rf_job.py` 透传 `limits_ref` 不预拒）、`DASH-G06`（移除 `cwp.py`/`narrative.py`/`canonical_documents.py` 及前端 `forecastLineage.ts` 重复缓冲重算 SHA 与 NFC 拦截）、`DASH-G07`（`ff_scheduled_refresh.py` 删 5/128/256 字长限，支持 `HH:MM:SS`）。
   - **大幅放松 7 条 `RELAX`**：`DASH-G08`（`cwp.py` 实现 HTTP `206 Range` 分块流式预览，解除 16 MiB PDF 预览与 128 MiB 硬限，支持 20–80 MB 年报分页加载）、`DASH-G09`（放大 `MAX_BODY>=16 MiB`/`stdout>=64 MiB`，删 16K/64K/1.25M/100k节点/200行硬限）、`DASH-G10`（`company.py`/`Company.tsx`/`OwnerOnboarding.tsx` 放开未上市无 `listing_id` 主体进入资料/研究/快扫/预测与加名单）、`DASH-G11`（`Company.tsx:52-54` 停止向发行人接口强注 `analysis_subject_id`，后端遇不支持窄 scope/`information_as_of` 返 200 发行人数据＋`scope_note` 取代 503）、`DASH-G12`（`adapters/filing_fetch.py` 删硬编码 `SSE/SZSE` 与日历季末、修 `UTC+8` 早间误拒、`as_of` 缺省默认最新、展示 Q3 累计标注 `9M_cumulative`）、`DASH-G13`（多叉 `and`/`or` + AST 1024/64、去 2000 股筛选上限支持 5300+ A 股、新增 `document_version_id` 引用直查）、`DASH-G14`（开放语言/来源类枚举、`stale` 照常显示＋待刷新徽章）。
   - **必须保留（配反例测试）**：`DASH-G15`（`HostGuardMiddleware`）、`DASH-G16`（同源＋CSRF）、`DASH-G17`（静态路径穿越/argv 空字节/SSRF/开放重定向）、`DASH-G18`（未知付费作业防重派，保留 reconcile）、`DASH-G19`（跨主体身份冲突）。

## 三、分步施工检查点与必跑验收命令

> **严格按 4 步推进（详见 [p3-runtime-gate-relaxation.md](../p3-runtime-gate-relaxation.md#七旧门禁测试处置铁律4-阶段分步检查点与-runtime_gate_evidencejson-机检协议)）**：**Step 1** 在 `base_sha` 写 `tests/contract/test_runtime_gate_relaxation.py`（含前端单测）冻结 `red_freeze.json`（覆盖 `DASH-G01..G14` RED + `DASH-G15..G19` KEEP GREEN）→ **Step 2** 按 5.1 链 1 Stage 2、6.2 HTTP `206 Range` 契约与 6.4 UTC+14 实施改造并跑零残留 `git grep` → **Step 3** 反转旧门禁测试（附映射表）并产出 `runtime_gate_evidence.json` → **Step 4** 独立审查员冷复跑全部命令。

```powershell
# A. 运行时门禁回归（后端+前端） + 零残留机检（必须 0 命中）
pytest -q tests/contract/test_runtime_gate_relaxation.py
git grep -n -E "G-IQS-02_company_result_not_formal|G-CWP-01_subject_scope_unsupported|G-CWP-02_range_not_supported|G-SW-01_subject_scope_unsupported|saved_view_limit_exceeded|unexpected_query_parameter|捕获原文编码不规范" -- backend/ apps/web/src/  # 必须 0 命中

# B. 开发态门禁、静态链、脱敏/轮转与覆盖
python -m anti_trick_gate_spec verify-manifest --spec-dir <spec_dir> --expected-version 2.0.0
ruff check backend scripts tests
python -m compileall -q backend scripts
mypy backend/dashboard
python -m anti_trick_gate_spec scan --root . --pyproject pyproject.toml --source backend/dashboard --source scripts --baseline ratchet_baseline.json --strict --no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14
python -m anti_trick_gate_spec baseline-diff --old <prev_baseline.json> --new ratchet_baseline.json
python -m anti_trick_gate_spec ci-contract --root . --config ci_contract.json
pytest -q tests/contract/test_redaction_compliance.py tests/contract/test_rollover_durability.py tests/contract/test_anti_trick_gates.py
python -m anti_trick_gate_spec coverage --revision <HEAD> --repo-root . --platform linux --platform windows --policy test_policy.json linux_inv.json linux_exec.json win_inv.json win_exec.json
```

**硬指标**：38/38 处 adapter 异常路径全部传递 `cause=`；`baseline_slack == 0`；`AT-11/13/14 == 0`；`ruff`+`compileall`+`mypy` 双平台 CI 全绿；`32/32` 脱敏 0 泄露；运行时门禁 `removed=7, relaxed=7, kept=5, new_unjustified=0` 且零残留 `git grep == 0`（实测 40 MiB PDF 走 `206 Range`、5500 股筛选与 `analysis_subject_id` 返 200）；`R01–R05` 与 Win 无弹窗全绿。

## 四、独立审查与交接

- 独立审查员在冻结 `HEAD` 上冷复跑全部命令并核验 `IR-01` ~ `IR-12`（重点抽查全部 13 个 adapter 文件 `cause=` 真实串联、`206 Range` 真实分块流式不读整文件进内存、`Company.tsx` 停止自注触发 503、2 个被删测试处置依据、旧门禁单测反转映射表）。
- 在 `docs/plans/s6-p3-05-dashboard/review/p3-r05/` 交付 `handoff.md`、`handoff.json`、`runtime_gate_evidence.json`（含 `red_freeze.json`）与经 `review --gate-evidence` 验证为 `0` 的 `review_receipt.json`。
