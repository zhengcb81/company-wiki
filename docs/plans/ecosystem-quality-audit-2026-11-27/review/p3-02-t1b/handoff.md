# P3-02-T1B company-wiki 剩余 129 处 AT-07 SQL 归仓 — 交接

> 卡号 `P3-02-T1B`（S6 Stage-3 · Wave 2 · Stage-3 最后一张外包卡）
> 仓库 `company-wiki`　工区 `C:/Temp/s6a/p3-02-t1b-cwp`　分支 `codex/p3-02-t1b-cwp-sql-20261207`
> 基线 `a25483133317e5410d860f1d70395b6e69613208`　**冻结源码 `89f3024a482f38624468b5013169548c76b2fc57`**
> 回执提交 `37900a1633beeb8ddc0c8d6185c204f5aa97b5da`　PR <https://github.com/zhengcb81/company-wiki/pull/64>
> 平台 Windows 10.0.26300 x64（CPython 3.13.9）；双平台矩阵由 CI 统一跑。

## 1. 结论

`AT-07` **129 → 0**，全部迁入**已登记的存储属主层**，`--storage` 白名单**未改动一个字节**。

- 12 个文件全部落到施工卡**逐项点名的目标文件**（含第 5 项唯一无 `catalog_storage` 备选的
  `automation/unit_of_work.py`）；
- 其余规则零回退：`AT-01/02/06/08/11/13/14 = 0`、`AT-05 = 1`、`AT-10 = 21`、
  环依赖 `0/0/0`、`slack = 0`；`baseline-diff` 对 `a25483133` 返回 `{"valid": true, "errors": []}`；
- 129 条基线语句的**文本等价性经机械审计**：120 条逐片段命中，9 条生成式语句用录制连接
  **运行时逐字节比对**，漂移 0；
- 三路**独立只读对抗审查**全部 `ACCEPTED`，0 P0 / 0 P1；其 P2 中会削弱证明的 6 条已全部修复。

## 2. 12 文件 → 属主映射（施工卡逐项对照）

| # | 原文件 | 处数 | 施工卡指定 | 实际落地 | 符合 |
|---|---|---:|---|---|---|
| 1 | `automation/narrative_run_store.py` | 38 | `narrative_run_repo.py` / `narrative_run_transactions.py` | `automation/narrative_run_transactions.py` | ✅ |
| 2 | `automation/migrations.py` | 20 | `catalog_storage/`（如 `automation_migrations.py`） | `catalog_storage/automation_migrations.py` | ✅ |
| 3 | `automation/execution_snapshot.py` | 7 | job_repo / attempt_repo / unit_of_work **或 catalog_storage/** | `catalog_storage/automation_execution_rows.py` | ✅ |
| 4 | `automation/dag_persistence.py` | 6 | job_repo / unit_of_work **或 catalog_storage/** | 同上 | ✅ |
| 5 | `automation/store_transactions.py` | 5 | **`automation/unit_of_work.py`**（无备选） | `automation/unit_of_work.py` | ✅ |
| 6 | `source_catalog/scanner.py` | 19 | `catalog_storage/` | `catalog_storage/scanner_writes.py` | ✅ |
| 7 | `source_catalog/financial_statements/repository.py` | 13 | `catalog_storage/`，保留公开入口与 monkeypatch/异常语义 | `catalog_storage/financial_statement_writes.py` | ✅ |
| 8 | `source_catalog/activation.py` | 6 | `catalog_storage/` | `catalog_storage/activation_journal.py` | ✅ |
| 9 | `source_catalog/assertion_records.py` | 6 | `catalog_storage/` | `catalog_storage/assertion_records.py` | ✅ |
| 10 | `source_catalog/narrative_artifact_store.py` | 5 | `catalog_storage/` | `catalog_storage/narrative_artifact_writes.py` | ✅ |
| 11 | `source_catalog/prompt_injection.py` | 3 | `catalog_storage/` | `catalog_storage/prompt_injection_metadata.py` | ✅ |
| 12 | `source_catalog/producer_journal.py` | 1 | `catalog_storage/` | `catalog_storage/producer_attempts.py` | ✅ |

第 5 项是本卡**唯一一次结构偏离并已修正**：最初落在新建的
`catalog_storage/automation_runtime_state.py`（满足"已登记属主"上位要求，但不符合卡片点名文件），
后按卡片迁入 `unit_of_work.py` 并删除该临时模块（因此它不出现在净 diff 中）。
`JOB_COLUMNS` / `ATTEMPT_COLUMNS` 落在 `catalog_storage/automation_execution_rows.py`，
因为 `catalog_storage` 不得反向导入 `automation`。

## 3. Before → After

| 指标 | Before | After |
|---|---:|---:|
| **AT-07** | **129**（12 文件） | **0** |
| AT-01 环依赖 | 0 | 0（`scc/node/edge = 0/0/0`） |
| AT-02 / AT-06 / AT-08 | 0 / 0 / 0 | 0 / 0 / 0 |
| AT-05 / AT-10 | 1 / 21 | 1 / 21 |
| AT-11 / AT-13 / AT-14 | 0 / 0 / 0 | 0 / 0 / 0 |
| slack | 0 | 0 |
| `source_files` | 651 | 661 |
| `internal_import_edges` | 2411 | 2410（删 2 条指向被删模块 + 加 1 条 store_transactions→unit_of_work） |

## 4. SQL 等价性（RT-04）

- 方法：AST 抽取基线 `a25483133` 全部 129 条字面语句的**最大常量片段**，要求在新属主中逐片段
  命中；对 9 条由列元组生成的语句（8×`PRAGMA user_version = N` + 29 列 INSERT）用**录制连接**
  重新发射并逐字节比对。
- 结果：**120 片段命中 + 9 运行时命中 = 129/129，漂移 0**。
- 三路审查独立复核：A 证明自动化侧 93→82 的 11 条差额来自三处合并（8 条 PRAGMA 合 1、
  重复的分配读取合 1、重复的 run-job 绑定读取合 3→1）；B 归一化 53 条源码侧语句，52 条精确一致、
  1 条生成式按 29 列顺序与占位符数校验；C 对迁移到 `unit_of_work.py` 的 5 条逐字符比对。

## 5. 铁红线核对

| 红线 | 证据 |
|---|---|
| 依赖单向、新模块显式 `__all__` | 11 个新模块全部有 `__all__`；`catalog_storage` 无 `automation`/`source_catalog` 反向导入 |
| 表结构/旧库迁移/PRAGMA/事务边界/锁 | `SCHEMA_VERSION=8`、v1→v8 顺序与 `_require_expected_structure(n)` 前置不变；`BEGIN IMMEDIATE` 仍在内层 try 之外；`ROLLBACK`/`COMMIT`/`close` 顺序不变；CAS 仍以 `rowcount` 证明 |
| 付费响应/预算/`uncertain` 封口/冷恢复/readonly 零写 | 冷恢复+契约 125 passed、批处理 84 passed、自动化套件 115 passed；AST 确认 `read_*`/`select_*` 内无写语句 |
| 异常分类等价 | 3 处原 `except sqlite3.*` 改为 `isinstance` 谓词（catch 集、`raise` 原对象、`BaseException` 行为一致） |
| monkeypatch 晚绑定 | `_execute_statement`/`_classify_existing`/`_user_version`/`settle_output`/`NarrativeRunStore._write` 仍为模块属性调用；`JOB_COLUMNS`/`ATTEMPT_COLUMNS` 经 `store_transactions` 继续再导出 |
| B-01 阻断引擎且真跑（不短路） | 12 模块在 `sqlite3`/`_sqlite3` 被 `MetaPathFinder` 拒绝下**重新导入并执行** producer-journal / prompt-injection CAS / activation apply / assertion 可见性；结束断言引擎未回归。**反证**：同一探针在基线树上于 `prompt_injection.py:14` `import sqlite3` 处 `ImportError` |
| B-02 纯内存 Protocol 替身 + 正/负例 | `QueryPort`/`TransactionalStorePort`/`StatementConnectionPort` 三个 Protocol + `runtime_checkable` 结构化一致性断言，替身 MRO 无 driver 类型；无 `<3.11 skipif`、无 `pytest.raises(Exception)`；含篡改/冲突负例 |

## 6. 闸门与测试（真实命令）

| 闸门 | 结果 |
|---|---|
| `config_doctor.py`（主工作区） | `OK`，生产 `config/source_catalog.yaml` 未被触碰 |
| `verify-manifest --expected-version 2.0.0` | `valid`；`spec_manifest.json` LF SHA-256 = `84568690e8b5…0a9cd032e4` |
| `ci-contract` | `valid`（`s6-ci-contract/1`） |
| `baseline-diff` | `{"valid": true, "errors": []}` |
| 反作弊 + 分层契约测试 | 116 passed |
| `ruff check`（CI 同范围） | All checks passed |
| `mypy --platform win32 / linux src` | 0 error / 0 error（642 文件） |
| `compileall` | exit 0 |
| diff 卫生 | 0 CRLF、0 新增 `# type: ignore`、`git diff --check` 干净 |

| 测试域 | 结果 |
|---|---|
| B-01/B-02 隔离套件 | 36 passed |
| 阻断引擎探针 | `imported=12, engine_blocked=true`，4 组逻辑 executed |
| 迁移 | 79 passed |
| narrative run store | 245 passed |
| 财报 | 168 passed, 1 skipped |
| 扫描 | 98 passed |
| 自动化存储 | 115 passed, 1 skipped |
| 冷恢复 + 契约门 | 125 passed |
| 批处理 | 84 passed, 1 skipped |
| service / facade | 27 passed |
| 安装态 wheel + canonical browser + 入口 | 77 passed |
| 11 个 `[project.scripts]` | 11/11 可导入可调用 |

## 7. CI

| 门 | Run | 结果 |
|---|---|---|
| `workflow_dispatch` @ 冻结提交 | <https://github.com/zhengcb81/company-wiki/actions/runs/47932767935> | **success：28 个必需 job 全绿**，2 个 path-gated skipped，0 失败（16 分片 + 8 fixtures + 2 collection + release-plan + Verified release） |
| `PR CI` @ 冻结提交 | <https://github.com/zhengcb81/company-wiki/actions/runs/47932765088> | **交接时 PENDING**：原次运行因回执提交推送触发 `cancel-in-progress` 被取消，已在本交接文档写完后**显式重跑**（`rerun` 返回 201） |
| `PR CI` 同代码线已绿 | <https://github.com/zhengcb81/company-wiki/actions/runs/47890840260>（561c973da）<br><https://github.com/zhengcb81/company-wiki/actions/runs/47904151372>（6e2098e57，ubuntu 45m / windows 65m） | success |
| `PR CI` @ 回执提交 | <https://github.com/zhengcb81/company-wiki/actions/runs/47939896392> | PENDING；其源码树与冻结提交**完全相同**，仅多一份回执 JSON |

> 说明：`workflow_dispatch` 的分片全量套件约 20 分钟跑完；`PR CI` 的 `module-tests` 不分片，
> 本次 diff 被 `module-plan` 选中 **824 个测试文件**，单 job 需 45–65 分钟。这才是长尾来源。

## 8. 独立审查（RT-06）

**结论 `ACCEPTED`，0 P0 / 0 P1，共 14 条 P2。** 三路**互不重叠**的只读上下文：

| 上下文 | 范围 | 审查树 | P2 | 其自跑测试 |
|---|---|---|---:|---|
| A | 自动化 SQL / 事务 / 迁移 / 付费恢复 | `561c973da` | 6 | 410 passed |
| B | 源码侧 SQL / 扫描 / 财报 / 测试 / 架构规则 | `561c973da` | 5 | 159 passed |
| C | 增量 `561c973da..06d5da342`（`unit_of_work` 迁移） | `06d5da342` | 3 | 54 passed |

**已修（会削弱证明的）**：

1. 语句清单原为 `>= 100` 下限，最多可静默丢失 31 条 → 改为**逐文件精确表（134）**；
2. 阻断探针子进程未钉 `PYTHONPATH`，裸跑可能验证**另一个 checkout** → 显式钉住（并在未设
   `PYTHONPATH` 时验证 36 passed）；
3. 归档观测 `lastrowid` 曾把 NULL 强转为 0 → **原样返回**；
4. `scanner.py` 的 `TYPE_CHECKING` 块打断 import 组 → 移出；
5. 第 5 项目标文件不符 → 迁入 `automation/unit_of_work.py`；
6. 清单注释算术误导（129 vs 134）→ 改为陈述实测构成。

**记录不改（附理由）**：`except Exception` + `is_storage_*` 谓词（catch 集等价，且上层不得
运行时 import sqlite3）；`insert_narrative_run` 走调用方 mapping 取列名（与基线逐字节一致、
唯一调用点常量键）；`select_runtime_gate` 与 `select_claimed_gate` 故意重复（各保自身基线文本）；
`_expected_structure` 向私有内存参考连接写 DDL（基线既有）；B-02 的 `runtime_checkable`
只校验属性存在而非签名。

**回执**：`review_receipt.json`（纯 LF，28 个文件摘要），
`python -m tools.anti_trick_gate_spec review <receipt> --revision 89f3024a4… --root .` → `{"errors": [], "valid": true}`。

## 9. 写入范围

- 源码侧：11 个新建 `catalog_storage/` 模块 + `automation/{unit_of_work,store_transactions,migrations,execution_snapshot,dag_persistence,narrative_run_store,narrative_run_transactions}.py`
  + 7 个 `source_catalog/` 模块 + `catalog_storage/__init__.py`；
- 测试侧：`tests/unit/test_p3_02_t1b_storage_isolation.py`、`tests/unit/_p3_02_t1b_blocked_probe.py`、
  `tests/contract/ratchet_baseline.json`（重新生成，AT-07 条目删除）；
- 文档侧：本目录 `handoff.md` / `handoff.json` / `review_receipt.json`；
- **未触碰**：`.github/workflows/`、`ci_contract.json`、`tools/anti_trick_gate_spec/`、
  `config/source_catalog.yaml`、`tests/contract/test_anti_trick_gates.py`（26 条路径逐字节相同）。

## 10. 复现

```bash
cd C:/Temp/s6a/p3-02-t1b-cwp
git checkout codex/p3-02-t1b-cwp-sql-20261207

# 必须：本机另有一份 editable 安装指向其它 checkout，不钉 PYTHONPATH 会静默测错树
export PYTHONPATH=C:/Temp/s6a/p3-02-t1b-cwp/src

python -m pytest tests/unit/test_p3_02_t1b_storage_isolation.py \
  tests/contract/test_anti_trick_gates.py \
  tests/contract/test_layer_public_boundaries.py -q

python tests/unit/_p3_02_t1b_blocked_probe.py

python -m tools.anti_trick_gate_spec review \
  docs/plans/ecosystem-quality-audit-2026-11-27/review/p3-02-t1b/review_receipt.json \
  --revision 89f3024a482f38624468b5013169548c76b2fc57 --root .
```

## 11. 遗留项（交总控）

| ID | 级别 | 归属 | 说明 |
|---|---|---|---|
| OI-1 | 影响本卡收口 | 总控 | 冻结提交的 `PR CI` 被后续回执推送取消，已重跑；RT-05 由该重跑 + 两处同代码线绿证共同满足 |
| OI-2 | P2 | 门禁设计（卡外） | `AT-07` 只检测直传 `execute/executemany/executescript` 的字面 SQL；`scanner.py` 两条经读端口的字面 count 查询、`narrative_artifact_store.py` 的模块级 SQL 常量经 `_fetchone` 传参，均不在其检测面内（先于本卡存在） |
| OI-3 | P2 | CI 设计（卡外） | `module-tests` 未分片（本次 824 文件 / 45–65 分钟），可复用分片矩阵；纯 docs 提交应加 `paths-ignore`（本卡因此白跑三轮） |
| OI-4 | P3 | 记录 | Windows teardown 既有抖动：`conftest.py` 删 `.cwpt-*` 触发 `PermissionError [WinError 32]`，使绿跑 exit 1（已在未改动的基线复现） |
| OI-5 | P3 | 记录 | 冻结 spec 自带 `RolloverDurabilityTests.test_r04` 曾在 Windows runner 因「B-04 多进程 rotation 孤儿 PID」失败一次；本地 7/7 通过，后续同分片均绿 |

## 12. 作者自评（如实记录）

- **卡片符合度**：12 项逐文件目标全部吻合（含第 5 项）；4 条铁红线与 RT-01..RT-07 全流程执行；
- **流程浪费**：多跑了两轮 CI —— 第 5 项迁移与注释修正本应合成一次提交，且注释修正是在
  `06d5da342` **已全绿**之后才做的。不影响产物，只增加实际耗时；
- **漏做（已补）**：仓库既有 `handoff.md` / `handoff.json` 惯例本应主动产出，由你提问后才补；
  冻结提交的 `PR CI` 在签回执时应先重跑而不是留 cancelled。
