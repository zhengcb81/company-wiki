# P3-R06 · invest-quick-scan Phase 1/2 遗留治本收口（并入 `P3-06` 整卡出口）

> **前置依赖**：必须先完成 [`P3-00`](p3-00-anti-trick-gate-v2.md) 并冻结 `anti_trick_gate_spec` v2.0.0。
> **规范基准**：全部技术与审计硬指标遵从 [p3-remediation-spec.md](../p3-remediation-spec.md)。本卡合并进入 `P3-06` 整卡收口（重点根治全生态最严重的 **55+/77 入口漏日志** 与 **180 项测试脱离 CI**）。

> 12 月 2 日第二批的 [IQS-G05（已注册透镜子项） · IQS 自定义题库透镜](g8-iqs-lens-routing.md) 单独占用 `C:/Temp/s6a/iq-r06`。整卡继续引用该切片的红绿和最终源码，统一规范与其余事项仍由原 owner 负责。

## 一、工区、基线与写入边界

- **所属仓库**：`invest-quick-scan`（`C:/Users/郑曾波/Projects/invest-quick-scan`，基线 `origin/master@7b44c3fcf` / `iq-si@c27da34` 及总控合并 `P3-06D` 后的最新整卡基线）
- **允许写入范围**：
  - 本仓 `anti_trick_gate_spec/` 同步副本、`ratchet_baseline.json`、`test_policy.json` / `ci_test_policy.json`、`tests/contract/*`
  - 统一 `cli_bootstrap` 模块及全部 77 个 CLI 入口（含 `[project.scripts]` 5/5 入口：`iqs-query`、`iqs-temporal-assess` 等与 `open_dashboard.py`）
  - `runtime_feedback.py`、`feedback_owner.py`、`process_logs.py`、`runtime_log.py`、40 处多行静默 `except Exception` 清理
  - `owner_tests/` 与 `@pytest.mark.owner_assets` 回归 CI 治理、`pyproject.toml`、`.github/workflows/*.yml`、`.githooks/pre-push`、B-04 真子进程测试
  - `docs/plans/s6-p3-06-iqs/review/p3-r06/`
- **禁止触碰（保护路径）**：
  - 严禁覆盖在途 [`P3-06D`](p3-06d-iqs-contract-validation-owners.md) 的身份/分析主体合同所有权；严禁写入真实生产扫描结果、真实 StockQA 回执或发起真实外部请求。

## 二、逐项治本施工要求

1. **统一单一 `cli_bootstrap` 一次性覆盖全部 77 入口（`RC-07` — 严禁逐个脚本打补丁）**：
   - 在包内建立唯一预导入 `cli_bootstrap` 入口执行器；
   - 结合 `P3-06` 打包清退 145 个垫片，将 **全部 5/5 官方 `[project.scripts]`（补齐 `iqs-query`、`iqs-temporal-assess`）**、**`open_dashboard.py:165-186,232-238`** 以及所有活跃子 CLI（彻底收口当前 55+/77 漏网入口）全部收敛经由该 `cli_bootstrap` 执行（由 `AT-14` 100% 机检验证）。
2. **修复 `runtime_feedback` 拒绝存摘要与 `feedback_owner` 未脱敏泄露（`RC-07`）**：
   - 修复 `runtime_feedback.py:170-196`：开放脱敏后的结构化诊断摘要与尾栈记录（落实 Phase 2 蓝图要求，同时 100% 经 32 向量脱敏器过滤）；
   - 修复 `feedback_owner.py:405-418`：运行错误必须落本地轮转诊断日志，且 `ValueError` 等异常绝不得将未脱敏 `str(error)` 直接打印到 `stdout`。
3. **收回或受控纳管 180 项脱离 CI 的测试（`RC-04`）**：
   - 逐一审查提交 `ec4bb0a` 迁至 `owner_tests/` 的 **13 个原生 E2E/引擎测试文件（105 defs）** 与被 `ci_test_policy.json` 排除的 **75–76 项 `@pytest.mark.owner_assets`**：
     - 所有不依赖私有生产数据/付费接口的离线测试（使用合成夹具）全部迁回 `tests/` 并纳入默认 CI；
     - 确属依赖本机私有大资产的少量测试，必须在 `s6-test-policy/2` 的 `excluded_test_dirs` / `legacy_marker_caps` 中逐项登记不可膨胀上限并留存本机实跑证明，禁止静默移出目录逃避 `AT-12`。
4. **同步 `P1-00 v2`、清零 69 槽松弛 + 40 处多行静默吞错、补全静态链（`RC-02` / `RC-03` / `RC-05`）**：
   - 同步 v2.0.0 与 `spec_manifest.json`；清零 `ratchet_baseline.json` **69 个 `AT-11` 松弛槽位**与 **40 处多行静默 `except Exception`**，通过 `--no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14`；
   - 补齐当前完全空白的 **全规则 `ruff check`、`python -m compileall -q`、全包 `mypy` 与 `.githooks/pre-push`**（过 `ci-contract`）。
5. **修复脱敏 3/19 泄露、`os.fsync` 与真子进程 B-04（`RC-06` / `RC-08`）**：
   - 修复 `process_logs.py:67-109` 裸折行 `Bearer` 与非 HTTP userinfo 泄露（过 32 向量套件）；
   - 给 `runtime_log.py:62` 补齐 `os.fsync()` 并过 `R01–R05`；
   - 将双只读目录告警测试从进程内 `monkeypatch` 替换为 `fixtures.run_dual_readonly_fault()` 真子进程实测，并加 Windows `assert_no_new_console_windows`（新增可见窗口 `== 0`）。
6. **运行时业务门禁去除与放松（21 条 → `10 REMOVE` / `7 RELAX` / `4 KEEP`，逐行详表见 [p3-runtime-gate-relaxation.md](../p3-runtime-gate-relaxation.md#m08-invest-quick-scaniq-sic27da34bf--21-条10-remove--7-relax--4-keep)）**：
   - **彻底去除 10 条 `REMOVE`（与 `P3-R01` StockQA / `P3-R03` StockWiki 同步）**：`IQS-G01`（`dashboard_prepare.py` 4 跳委托 TTL 仪式折为单步登记）、`IQS-G02`（`dashboard_execution.py` 删 `_registered_permissions`，永不因委托过期阻断启动或**只读封存已付费响应**）、`IQS-G03`（删整套 `search_exposure` 审批 JSON 链）、`IQS-G04`（`deployment_contract.py` 删 G0–G6 与 `release_set_id` 运行时锁）、`IQS-G05`（`routing.py` 投资透镜与手动覆盖去过期 `{actor,reason,valid_until}`）、`IQS-G06`（`refresh_contract.py` 去 `requires_user_confirmation`、过期硬拒、8 MiB 限与闭集合）、`IQS-G07`（9 文件全线清退 64 KiB–16 MiB / 1000 线索 / depth 20 / 50 条分页硬限）、`IQS-G08`（`dashboard_requests.py` 搜索快照 15 分钟过期改透明重查返 200）、`IQS-G09`（`dashboard_job_facade.py` 动态读配置 `limits_ref` 并放行 `draft` 作业显式标注）、`IQS-G10`（去跨层重复重哈希与纯本地财报答案强制外部搜索回执门）。
   - **大幅放松 7 条 `RELAX`**：`IQS-G11`（`cancel` 映射协作排空，`retry` 在 `not_sent`/`failed_retryable` 放行）、`IQS-G12`（允许子集 scope、去并发 `<=4` 硬限、加 `--force-abandon` 释放僵尸批次）、`IQS-G13`（放行无挂牌退市主体走实体 scope、缺自定义路由回退 `common`、自动调和缓存微变）、`IQS-G14`（历史路由兼容复跑、允许人工覆盖 `distressed` 并留痕、预算不足按优先级截取不崩溃）、`IQS-G15`（放宽无 MIC 市场与临时 ADR/并表标注 `provisional`）、`IQS-G16`（允许临时实体与 0 项证据事实观测）、`IQS-G17`（`iqs_temporal_vendor/assess.py` 仅真主体/截止冲突判阻塞，其余降 `reuse_with_advisory` 省 LLM 费）。
   - **必须保留（配反例测试）**：`IQS-G18`（花费/请求/并发上限）、`IQS-G19`（禁内联密钥/路径穿越/隐藏通道净化）、`IQS-G20`（`leased`/`uncertain` 未知付费防重派与排空锁）、`IQS-G21`（未来时间/包哈希/幂等冲突/观测防覆盖）。

## 三、分步施工检查点与必跑验收命令

> **严格按 4 步推进（详见 [p3-runtime-gate-relaxation.md](../p3-runtime-gate-relaxation.md#七旧门禁测试处置铁律4-阶段分步检查点与-runtime_gate_evidencejson-机检协议)）**：**Step 1** 在 `base_sha` 写 `tests/contract/test_runtime_gate_relaxation.py` 冻结 `red_freeze.json`（覆盖 `IQS-G01..G17` RED + `IQS-G18..G21` KEEP GREEN）→ **Step 2** 按 5.1 链 1 Stage 2 与 6.6 单步准备／永保已付费封存改造并跑零残留 `git grep` → **Step 3** 反转旧门禁测试（附映射表）并产出 `runtime_gate_evidence.json` → **Step 4** 独立审查员冷复跑全部命令。

```powershell
# A. 运行时门禁回归 + 零残留机检（必须 0 命中）
pytest -q tests/contract/test_runtime_gate_relaxation.py
git grep -n -E "seal_permissions_blocked|quick_scan_registered_permissions_cli|--install-delegation-stdin|cell_search_exposure_binding_missing|draft_scan_not_exposable|refresh_preview_expired|cannot accept successful content without search execution receipt" -- src/ scripts/  # 必须 0 命中

# B. 开发态门禁、静态链、脱敏/轮转与覆盖
python -m anti_trick_gate_spec verify-manifest --spec-dir <spec_dir> --expected-version 2.0.0
ruff check src scripts tests
python -m compileall -q src scripts
mypy src scripts
python -m anti_trick_gate_spec scan --root . --pyproject pyproject.toml --source src --source scripts --baseline ratchet_baseline.json --strict --no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14
python -m anti_trick_gate_spec baseline-diff --old <prev_baseline.json> --new ratchet_baseline.json
python -m anti_trick_gate_spec ci-contract --root . --config ci_contract.json
pytest -q tests/contract/test_redaction_compliance.py tests/contract/test_rollover_durability.py tests/contract/test_anti_trick_gates.py
python -m anti_trick_gate_spec coverage --revision <HEAD> --repo-root . --platform linux --platform windows --policy test_policy.json linux_inv.json linux_exec.json win_inv.json win_exec.json
```

**硬指标**：`AT-14 == 0`（5/5 官方脚本 + 全部活跃 CLI 100% 绑定 `cli_bootstrap`）；`baseline_slack == 0`；`AT-11/13 == 0`；`32/32` 脱敏 0 泄露；`R01–R05` 真子进程全绿；`owner_tests/` 105 项与 `owner_assets` 75 项完成回归与受控锁定；运行时门禁 `removed=10, relaxed=7, kept=4, new_unjustified=0` 且零残留 `git grep == 0`；双平台 CI 全绿。

## 四、独立审查与交接

- 独立审查员在冻结 `HEAD` 上冷复跑全部命令并核验 `IR-01` ~ `IR-12`（重点抽查已付费响应在无委托/过 TTL 状态下 100% 可封存、无外部委托 CLI 调用、`iqs-query`/`iqs-temporal-assess`/`open_dashboard` 真实落盘脱敏摘要、`owner_tests/` 回归后 CI 执行数净增长、旧门禁单测反转映射表）。
- 在 `docs/plans/s6-p3-06-iqs/review/p3-r06/` 交付 `handoff.md`、`handoff.json`、`runtime_gate_evidence.json`（含 `red_freeze.json`）与经 `review --gate-evidence` 验证为 `0` 的 `review_receipt.json`。
