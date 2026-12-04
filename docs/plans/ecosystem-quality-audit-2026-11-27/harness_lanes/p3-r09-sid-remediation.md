# P3-R09 · StockInfoDLSimple 第二梯队返工卡（补全静态链、双平台聚合与适配器吞错）

> **优先级**：第二梯队（`P3-09` 已清零 `AT-11` 基线 `40→0`，但审计证实仍存在副本漂移、语法级 `ruff --select E9`、3/85 `mypy`、缺双平台 `coverage` 聚合 Job、2/24 脱敏泄露与 `company_wiki_adapter_cli` 静默吞错）。
> **前置依赖**：必须先完成 [`P3-00`](p3-00-anti-trick-gate-v2.md) 并冻结 `anti_trick_gate_spec` v2.0.0。
> **规范基准**：遵从 [p3-remediation-spec.md](../p3-remediation-spec.md)。

> [12 月 2 日总控排序](../priority-and-dispatch-20261202.md) 将本卡中一个独立的业务门禁切片提前。该切片可先完成公开入口红绿和独审，全集工具同步及整卡 G1–G8 仍以 v2 冻结为前置。 本仓切片为 [SID-G07](g8-sid-report-period.md)。

## 一、工区、基线与写入边界

- **所属仓库**：`StockInfoDLSimple`（`C:/Users/郑曾波/Projects/StockInfoDLSimple/v2-clean-rewrite`，基线 `origin/v2-clean-rewrite@f7b549312`）
- **建议独立工区与分支**：`C:/Temp/s6a/sid-r09`，分支 `codex/s6-p3-r09-sid-remediation`
- **已知 Phase 3 已修（零误报，保持兼容）**：`AT-11` 基线已清零；`logger.py:275` `propagate=False` 仅限于 `machine_logging()` 并在 `finally` 正确恢复；`company_wiki_adapter_cli.py:121` 的 `config_failure` 会在 `:210` 重抛。
- **允许写入范围**：
  - 本仓 `anti_trick_gate_spec/` 同步副本、`ratchet_baseline.json`、`test_policy.json`、`tests/contract/*`
  - `logger.py`、`company_wiki_adapter_cli.py`、`feedback_publish.py`、`mapping.py`
  - `run_offline_ci.py`、`pyproject.toml`、`.github/workflows/*.yml`、`.githooks/pre-push`、B-04 测试
  - `docs/plans/s6-p3-09-sid/review/p3-r09/`
- **禁止触碰（保护路径）**：
  - 严禁破坏 CWP 消费的公开 CLI 参数/返回协议或发起真实巨潮/交易所下载请求。

## 二、逐项治本施工要求

1. **同步 `P1-00 v2` 与收紧全套静态质量链（`RC-02` / `RC-05`）**：
   - 全量同步 v2.0.0 与 `spec_manifest.json`；升级 `ratchet_baseline.json` 为 `s6-static-baseline/2` 并通过 `--no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14`；
   - 废除语法级 `ruff --select E9,...`，启用全规则 `ruff check`；将 `mypy` 从 3/85 文件扩至全包 `src/stockinfo_dl/`（过 `ci-contract`）；
   - 修复 `run_offline_ci.py:71` 单平台 `coverage` 缺陷：在 GitHub Actions 中新增独立的 **Ubuntu + Windows 联合覆盖聚合 Job**（收集双平台 `s6-pytest-evidence/3` 后联合执行 `coverage --repo-root . --platform linux --platform windows`）。
2. **修复 2/24 脱敏泄露与统一包根 Logger（`RC-06` / `RC-07`）**：
   - 补齐 `logger.py:31-33` 缺失的 `wss://` 等非 HTTP userinfo 与 `gho_`（全族 `gh[pousr]_`）等脱敏规则，100% 通过 32 向量合规套件与 `R01–R05`；
   - 将 logger 命名由与包名解耦的 `"stock_downloader"` 统一锚定到真实包根 `"stockinfo_dl"`（保留兼容别名仅做子 logger 转发，避免 `logger.py:190` `propagate=console` 在根 logger 已配置时产生重复输出）。
3. **修复适配器静默吞错、异常遮盖与窄捕获（`RC-03` / `RC-07` / `RC-08`）**：
   - 清除 `company_wiki_adapter_cli.py:102-112` 的静默 `except (OSError, ValueError, TypeError): pass`（改为记录脱敏诊断）；并修复 `:119-123` 逻辑顺序，确保若存在前置 `config_failure`，即使后续载荷解析异常也不得遮盖原始 `config_failure`；
   - 拓宽 `feedback_publish.py:107` 窄异常捕获，显式覆盖 `sqlite3.Error` 与 `KeyError` 并保留错误链；
   - 为 `mapping.py:232` 的异常 `log.debug` 补全 `exc_info=True`；
   - B-04 接入 Windows `assert_no_new_console_windows`（新增可见窗口 `== 0`）与真双 OS 进程并发轮转（R04）。
4. **运行时业务门禁去除与放松（13 条 → `2 REMOVE` / `6 RELAX` / `5 KEEP`，逐行详表见 [p3-runtime-gate-relaxation.md](../p3-runtime-gate-relaxation.md#m04-stockinfodlsimplef7b549312--13-条2-remove--6-relax--5-keep)）**：
   - **彻底去除 2 条 `REMOVE`**：`SID-G01`（在 `CninfoHttpTransport._copy_response` 单遍流式计算 SHA＋魔数，删除 `company_wiki_adapter.py` 重复元数据过滤与第 2/3 次打开文件重读）、`SID-G02`（`_DEFAULT_EXCLUDED_TOKENS=("摘要",)` 改为可覆盖默认，传 `excluded_keywords=()` 或 `include_summaries=True` 即放行年报摘要）。
   - **大幅放松 6 条 `RELAX`**：`SID-G03`（`cninfo_api.py` 翻页总数漂移/页头失准记诊断不中止、单条坏记录跳过、`max_pages` 改可选且停页返回已取有效结果＋`coverage_partial` 绝不丢弃第 1 页最新年报）、`SID-G04`（窗口期可配置且空窗口正常返回 `()` exit 0 不抛 `bounded_discovery_empty`）、`SID-G05`（跨页同 `announcementId` 确定性去重记诊断不抛 `schema_drift`）、`SID-G06`（`resolve_org_id` 补全北交所 `8/43/83/87/92→bj` 并改查全类别/`topSearch` 解除新股阻塞）、`SID-G07`（`report_metadata.py` 放宽年份正则并补 `"中报"`/`"中期报告"` 识别 `"2024一季报"`/`"2024年中报"`）、`SID-G08`（全类别允许 `latest_as_of`、`YYYYMMDD` 归一化、预算载荷改必需子集校验）。
   - **必须保留（配反例测试）**：`SID-G09`（巨潮主机白名单 SSRF 防护）、`SID-G10`（暂存/子路径穿越防护）、`SID-G11`（响应字节与超时预算）、`SID-G12`（单一 Owner 防 WAF HTML 冒充 PDF）、`SID-G13`（`sec_code` 防串公司与必填目标参数）。

## 三、模块回归与发布批次命令

> **严格按 4 步推进（详见 [p3-runtime-gate-relaxation.md](../p3-runtime-gate-relaxation.md#七旧门禁测试处置铁律4-阶段分步检查点与-runtime_gate_evidencejson-机检协议)）**：**Step 1** 在 `base_sha` 写 `tests/contract/test_runtime_gate_relaxation.py` 冻结 `red_freeze.json`（覆盖 `SID-G01..G08` RED + `SID-G09..G13` KEEP GREEN）→ **Step 2** 实施流式单遍 SHA、巨潮宽容分页、北交所/新股 `orgId` 与标题正则扩展并跑零残留 `git grep` → **Step 3** 合并或删除失效的旧测试，验证受影响的公开行为 → **Step 4** 按[施工卡模板](CARD_TEMPLATE.md)交可合并 PR。同版证据直接引用。下列整仓命令供发布批次一次使用。

```powershell
# A. 运行时门禁回归 + 零残留机检（必须 0 命中）
pytest -q tests/contract/test_runtime_gate_relaxation.py
git grep -n -E "bounded_discovery_empty|totalRecordNum.*disagrees with|调用者可增加但不能移除" -- src/stockinfo_dl/  # 必须 0 命中

# B. 开发态门禁、静态链、脱敏/轮转与双平台覆盖聚合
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

**硬指标**：全规则 `ruff` + 全包 `mypy` + 双平台 `coverage` 聚合 Job 全绿；`baseline_slack == 0`；`AT-11/13/14 == 0`；`32/32` 脱敏 0 泄露；运行时门禁 `removed=2, relaxed=6, kept=5, new_unjustified=0` 且零残留 `git grep == 0`（实测单次流式 SHA、6 页总数漂移保第 1 页、北交所/新股解析与一季报/中报标题识别）；`R01–R05` 与 Win 无弹窗全绿。

## 四、独立审查与交接

- 本卡 owner 修复审查及并线发现的本卡问题。独立审查员复用同版证据并核对变化（重点确认单遍流式 SHA 无重开文件、双平台聚合 Job 真实运行、`config_failure` 在载荷畸形时不丢失、已退役行为及回归覆盖）。
- 在 `docs/plans/s6-p3-09-sid/review/p3-r09/` 交付 `handoff.md`、`handoff.json`、`runtime_gate_evidence.json`（含 `red_freeze.json`）与经 `review --gate-evidence` 验证为 `0` 的 `review_receipt.json`。
