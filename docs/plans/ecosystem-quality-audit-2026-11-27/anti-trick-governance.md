# 反偷懒、反伪解耦与架构保真治理规范（Anti-Trick Governance Spec v2.0.0）

> **用途**　下列 AP/AT/B/IR 编号构成全生态不可绕过的开发态机械门禁与独立审查红线；质量判断以真实行为、职责边界和公开协议为准，一切验收指标必须可机械复现。
> **状态**　S6 Phase 3 治本规范 v2.0.0（由 `P3-00` 冻结并经 `spec_manifest.json` SHA-256 强制跨仓零漂移）。G8 门禁清零冲刺期与整仓 `G1–G8` 终审期的分层规则严格遵循 [2026-12-05 总控规则（SSOT）](priority-and-dispatch-20261202.md#模块提交与批次发布) 与 [p3-remediation-spec.md](p3-remediation-spec.md)。

---

## 一、历史实证的十大“模型偷懒 / 伪解耦小技巧”黑名单（AP-01 至 AP-10）

下表来自基线审计。静态匹配提供复查位置；结合实际调用、公开协议和行为用例确认影响。

| 编号 | 反模式（小技巧） | 本项目实证案例（真实教训） | 为何属于伪解耦 / 偷懒 | 唯一合法替代方案 |
|---|---|---|---|---|
| **AP-01** | **私有改名公开（Alias Laundering）** | StockQA `quick_scan_work_store.py:6901-7085` 将 17 个底层 `_validate_schema` / `_reserve_budget_attempt_tx` 等直接写 `api_work_store_* = _*` 挂到公共面，还复制了两份 `MODULE_API_PROTOCOL`。 | 耦合度 0 减少，反而把内部 SQL 事务细节永久固化成公开 API。 | 拆分出独立的领域 Repository，消费方只调用高层领域用例接口，删除底层私有别名。 |
| **AP-02** | **`lambda` / `invoke(*args, **kwargs)` 闭包遮罩** | Dashboard `service.py:132-204` 用 37 个单行 `lambda` 包装 `self.<method>` 塞入 `OperationBindings`。 | 仅擦除 `.__self__` 骗过反射检查，`fn.__closure__` 仍死绑同一个 629 行巨石 `DashboardService`。 | 解散巨石服务为独立构造注入的用例类（如 `ScreenEvaluator`），组合根直接装配。 |
| **AP-03** | **继承写类 + `__getattribute__` 黑名单封写** | StockQA `ReadOnlyWorkView(QuickScanWorkStore)` (`quick_scan_refresh_inspect.py:234-244`) 继承 7,085 行写类再用字符串前缀过滤 SQL。 | 违背里氏替换，底层 schema/连接仍全暴露，一旦漏列写方法即击穿只读保证。 | 组合独立 `ReadOnlySQLiteEngine`（`mode=ro` + `PRAGMA query_only=ON`）注入只读查询仓储。 |
| **AP-04** | **子类化 Store 仅覆写私有 `_connect()`** | StockWiki `security_id_normalization_store.py:79-95` 与 `public_company_assessments.py:233-257` 建 `_ReadStore`/`_ReadOnlyObservationStore` 在外部拼原生 SQL。 | 外部模块仍强耦合底层表名/列名和连接生命周期。 | 在 Store 所在存储包公开显式只读仓储接口（`EntityReadRepository` 等），外部零 SQL。 |
| **AP-05** | **`WeakKeyDictionary` 隐身句柄 + 全局 `ContextVar` 暗度陈仓** | StockQA `_quick_scan_owner_refresh_port.py` 用全局 `WeakKeyDictionary` 藏具体对象；`quick_scan_work_transport.py:521` 用 9 个模块级 `ContextVar` 传权限。 | 用隐式全局状态替代显式依赖图，使调用链与并发生命周期不可推断。 | 用不可变 `DispatchContext` dataclass 通过函数/构造函数参数显式传递。 |
| **AP-06** | **函数体延迟导入 + 回调反转 / `E402` 重导出 / `sys.modules` 垫片** | 全生态 2,960+ 处函数体延迟导入（CWP 1,706、StockQA 384、IQS 280、StockWiki 244、RF 148）；RF `revenue_core.py:481` 靠回调+底部 `E402`；IQS 145 个 `sys.modules[__name__]` 垫片。 | 运行期循环依赖与双向耦合原封不动，仅避免 `ImportError`。 | 抽取底层纯值/契约叶子模块 + 依赖倒置（高层依赖低层 `Protocol`）+ 正式 PEP 621 打包。 |
| **AP-07** | **扫描器只测 `tmp_path` 不测真实生产源码** | CWP `test_layer_public_boundaries.py:379-395` 只在 5 文件 `tmp_path` 测 `runtime_import_cycles()`，从未对 `src/company_wiki` 断言（放行 18 个生产环）。 | 门禁形同虚设，生产源码永远不会变红。 | 门禁测试必须对真实生产根 `rglob("*.py")` 强制断言。 |
| **AP-08** | **白名单膨胀 / 改名续命 / 只扫 4 个文件** | CWP `_LEGACY_EDGES` 改名 `_COMPATIBILITY_PORTS` 还从 6 条涨到 8 条；StockQA `STORE_SQL_ADAPTERS` 豁免 21 文件；FF/IQS 边界测试仅硬编码扫 4–6 个文件。 | 每遇阻碍就扩白名单，架构腐化永不收敛。 | 豁免表实施严格单调递减棘轮（`ratchet` + `--no-slack` + `baseline-diff`），禁止新增条目、禁止改名绕过，扫描器必覆盖 `rglob("*.py")`。 |
| **AP-09** | **樱桃采摘 CI 清单 / 内存 Mock 冒充真实 E2E / 锁死单 OS CI** | 9/12 仓硬编码 CI 测试清单跳过数千用例；MC `test_ci_workflow_config.py:79` 测试禁止加 Windows CI；ET/RF/StockQA/MC 用内存 `Mock()`/`FakeStageRunner`/`load_config` 劫持替代真实子进程与 TCP。 | 本地自测绿、CI 假绿，真实跨进程/TCP/Windows 故障照样上线。 | 冻结发布批次的 CI 由 pytest 自动发现全部非 `live` 用例 + Ubuntu/Windows 双矩阵 + `coverage --repo-root .`；E2E 必须走真实子进程 + `LocalLoopbackStub`。 |
| **AP-10** | **局部试点冒充全仓闭环 / 生产代码混入测试替身与私有测试参数** | S2 仅改 1 个试点入口就宣称闭环（其余 11–44 个入口零日志）；ET 公开 `main()` 挂 5–9 个 `_retrieval_*` 私有参数；RF `rf_job_facade.py` 嵌 `FakeStageRunner`。 | 遗留大片未覆盖死角并污染生产接口。 | 强制 `AT-14` 100% 入口清单清点核销；测试替身严格隔离在 `tests/doubles/`，经组合根依赖注入。 |

---

## 二、架构设计与边界验证

### 边界设计

Phase 3 和其他改变公开协议的卡复用[逐仓蓝图](module-blueprints.md)。新增或改变边界时，把下列与本次有关的内容写入原卡；跨仓接口取舍在该节点评审。止血卡可用已有故障用例开工。

设计时需要回答的事项包括：
1. **目标包结构与单向 DAG 图**：列出每个新/保留文件的单句职责与允许依赖边表（禁止向上依赖、禁止跨子包内部导入）。
2. **端口职责**：列出受影响的操作与 DTO，让调用者能通过窄接口替换实现。
3. **删除与瘦身账单（Deletion & Shrink Ledger）**：明确列出将被**删除**的文件、别名、闭包、`sys.path`/`sys.modules` 垫片、白名单条目与测试替身，以及目标巨石文件的精确行数瘦身目标（如 `quick_scan_work_store.py: 7,085 LOC → ≤ 450 LOC`）。
4. **行为解耦证明设计（B-01 / B-02 对应）**：明确写出哪些低层包将用 `sys.meta_path` 阻断导入验证，哪些上层消费者将用“最小 ≤ 5 方法 `SimpleNamespace` 纯协议替身”验证。
5. **全入口清单（100% Inventory）**：列出该仓全部 CLI / HTTP / Worker / Scheduler / `feedback_owner` 入口，逐项标明日志与错误边界落点（由 `AT-14` 机械核验）。
6. **兼容与回退边界**：明确如何保持既有对外 CLI 参数、wire JSON schema、原始数据与付费台账零破坏。

---

### 第二层：不可造假的机械门禁（`AT-00` ~ `AT-14` 静态/元数据门禁 + 2 套合规套件 + `B-01` ~ `B-04` 运行时证明）

规范源由 `company-wiki/tools/anti_trick_gate_spec/`（版本 `2.0.0`）统一维护，各仓拷贝后必须通过 `spec_manifest.json`（`s6-spec-manifest/1`）LF 归一化 SHA-256 校验（`verify-manifest --expected-version 2.0.0` 退出码 `0`），严禁单仓私改或降级副本。

#### A. 15 项静态 AST 与元数据门禁（`AT-00` 至 `AT-14`）

| 门禁 ID | 名称 | 机械检测逻辑（覆盖真实生产源码 `rglob("*.py")`） | 通过条件 |
|---|---|---|---|
| **AT-00** | **扫描器反失明自检（Zero-Edge Blindness Guard）** | 结合 `--pyproject` 解析 `[tool.setuptools.package-dir]`（含 `"" = "scripts"` 即使存在 `__init__.py`）与 `packages.find.where`；统计 `internal_import_edges`。若 `len(files) >= 3` 且 `internal_import_edges == 0`（未显式传 `--allow-zero-internal-edges`），直接报错 `scanner-blind-zero-internal-edges`。 | 多文件包 `internal_import_edges > 0`。 |
| **AT-01** | **生产源码零运行时环（Real-Source SCC + 单调环度量）** | 对生产代码全树构建完整导入图（含顶层导入 + 函数体延迟导入，仅排除 `if TYPE_CHECKING:`），计算 `cycle_metrics`（`scc_count`, `cycle_node_count`, `cycle_edge_count`）。 | 已解耦模块 SCC = **0**；存量拆环经 `baseline-diff` 强制 `cycle_node_count` 与 `cycle_edge_count` 单调非增且无新增入环节点。 |
| **AT-02** | **禁止私有改名公开（No Alias Laundering）** | AST 检查：（1）顶层/类体赋值 `pub = _priv`；（2）单文件重复定义 `__all__` / `MODULE_API_PROTOCOL`；（3）`from mod import _priv as pub`。 | 全仓违规 = **0**。 |
| **AT-03** | **禁止 `lambda` / 透传闭包伪装窄端口** | AST 检查：（1）单次调用/容器含 `>= 3` 个仅转发 `self.<m>(...)` 的 `lambda`；（2）`def invoke(*args, **kwargs)` 透传遮罩。 | 全仓违规 = **0**。 |
| **AT-04** | **禁止写类继承黑名单与 `_connect` 子类覆写** | AST 检查：（1）定义 `__getattribute__`/`__getattr__` 的类继承 `*Store`/`*Writer`；（2）存储包外继承 `*Store` 并定义 `_connect`/`_read_connect`/`_prepare`。 | 全仓违规 = **0**。 |
| **AT-05** | **禁止 `WeakKeyDictionary` 隐身注册表与业务 `ContextVar`** | AST 检查模块级 `WeakKeyDictionary(...)` 与未登记到 `--log-context` 的 `ContextVar(...)`。 | 业务 `ContextVar` = **0**；`WeakKeyDictionary` = **0**。 |
| **AT-06** | **函数体延迟导入严格递减棘轮** | AST 统计函数/方法体内的仓内模块延迟导入数。 | 已重构模块 = **0**；全仓只减不增。 |
| **AT-07** | **单一存储 Owner 门禁（Zero SQL Bypass）** | 存储包外禁止 `sqlite3.connect`、`.execute("SELECT/INSERT/...")` 及 `._connect()`/`._read_connect()`。 | 存储包外直连 SQLite/裸 SQL = **0**。 |
| **AT-08** | **生产与测试绝对隔离 & 打包纯净** | AST 禁止生产代码导入 `tests`、`spec_from_file_location` 指向 `tests/`、定义 `Fake*`/`Simulated*`/`Stub*` 类、公开 `main()`/`run()` 含 `_` 前缀测试注入形参、`sys.path.insert`、`sys.modules[__name__] =`。 | 全仓违规 = **0**。 |
| **AT-09** | **规模趋势** | 报告文件行数、最大函数行数与 `Protocol` 宽度，作为架构审查线索。 | 信息度量，不单独阻断。 |
| **AT-10** | **白名单零松弛棘轮与反改名 Meta-Gate** | `s6-static-baseline/2` + `scan --strict --no-slack` + `baseline-diff`：强制无松弛槽位（`saved_count == actual_count`）、`source_files` 精确相等、禁止改名绕过、`# intentional-fallback: <reason>` 与 `--legacy-entry-allowlist` 均计入 `AT-10` 棘轮锁定。 | `slack_findings == []`、`unregistered_sources == []`、0 净增。 |
| **AT-11** | **CFG 级静默吞错、硬编码路径与机器 stdout 门禁（v2）** | 检测：（1）个人路径字面量；（2）无前置日志 `raise ... from None` 与缺 `from exc`；（3）多行/全形态宽泛 `except Exception/BaseException` / 裸 `except:` 无 `raise` 且无认可日志/诊断原语（`silent-except-broad`）；（4）日志/存储模块 `except OSError/PermissionError: pass`（`silent-except-io`）；（5）`asyncio.gather(..., return_exceptions=True)` 未判异常且无日志（`unhandled-gather-exceptions`）；（6）`--machine-entry` 全文件未传 `file=sys.stderr` 且无 `# protocol-stdout:` 的 `print()`（`machine-entry-stdout-print`）；（7）`stderr=DEVNULL` 与 `except` 内日志缺 `exc_info=True`。 | Phase 3 出口强制 `--zero-rule AT-11`（违规 = **0**）。 |
| **AT-12** | **全量测试资产盘点与 CI 覆盖完整性（v2）** | `s6-pytest-evidence/3`（含 `runtime_skips`）+ `s6-test-policy/2` + `coverage --repo-root .`：递归扫描全仓 `test_*.py`/`*_test.py` 抓外迁目录（`evacuated-test-dir`）、核验 `excluded_test_dirs.max_files`、AST 核验非白名单 `markexpr` 排除上限 `legacy_marker_caps`（`allowed_exclude_markers` 仅限 `live`/`manual_paid`）、强制 `len(runtime_skips) <= max_runtime_skips` 与双平台联合聚合。 | 0 个外迁目录、0 个未批准排除标记、0 个未执行或超额跳过节点。 |
| **AT-13** | **日志与子进程卫生门禁** | 检测：（a）非还原 `try...finally` 内的 `.propagate = False`（`logger-propagate-false`）与配置命名根 logger 后的裸 `logging.getLogger(__name__)`（`unrooted-logger`）；（b）`StreamHandler(sys.stdout)` / `basicConfig(stream=sys.stdout)`（`stdout-log-handler`）；（c）`subprocess.run(..., capture_output=True\|stderr=PIPE)` 丢弃 `.stderr`（`discarded-subprocess-stderr`）；（d）丢弃 `--log-writer-bool` 布尔返回值或传 `warn_on_stderr=False`/`warn_on_failure=False`（`silenced-log-failure`）。 | Phase 3 出口强制 `--zero-rule AT-13`（违规 = **0**）。 |
| **AT-14** | **100% 生产入口 Bootstrap 绑定门禁** | 解析 `pyproject.toml` 全部 `[project.scripts]` / `[project.gui-scripts]` 与源码树全部 `if __name__ == "__main__":` 块，断言每个入口调用 `--bootstrap-fn`（除非在受 `AT-10` 棘轮锁定的 `--legacy-entry-allowlist` 中）。 | Phase 3 出口强制 `--zero-rule AT-14`（违规 = **0**）。 |

#### B. 2 套全生态统一合规套件 + `ci-contract` 机检

1. **对抗脱敏合规套件（`compliance_redaction.py`）**：32 个合成对抗向量（`V01`–`V32`，覆盖折行/转义 `Authorization`、裸 `Bearer`/`Basic`、`Cookie`/`Set-Cookie`、多协议 URL userinfo、Query/JSON/Env 凭据、`sk-`/`tvly-`/`gh[pousr]_`/`AIza` 与混合 traceback）+ 4 个反误伤正例（`B01`–`B04`）。`assert_redaction_compliance(redact_fn)` 须 32/32 零泄露且 4/4 零误伤。
2. **物理轮转与持久化韧性套件（`compliance_rollover.py`）**：`R01` Windows 共享读锁不丢当前事件 + 解锁后延迟轮转、`R02` 暂态锁错与永久目录故障分离（stderr 去重告警）、`R03` `os.fsync` spy + 断行 JSONL 续写恢复、`R04` 真双 OS 进程 200×2 并发轮转零丢零重零残损、`R05` 真子进程双只读目录故障韧性。
3. **CI / 本地发布契约校验（`ci-contract`）**：校验全规则 `ruff check`（禁 `--select E9`）、`compileall -q`、无 `follow_imports = "skip"`/`silent` 的 `mypy`、独立 `scan --strict --no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14`、两套合规套件、双平台 `pytest_probe` + `coverage --repo-root .` 与零过时邻仓 SHA 钉死。

#### C. 4 项不可作弊的运行时行为解耦与可靠性证明（`B-01` 至 `B-04`）

1. **B-01：低层纯净性 `sys.meta_path` 阻断导入证明**（`fixtures.block_imports`）：在独立新进程导入低层前注入阻断器拦截上层包与 I/O 库。
2. **B-02：极简纯协议替身替换证明**（`fixtures.protocol_double`）：仅传入 ≤ 5 个协议声明公开方法的裸对象，击穿继承/闭包/内部属性偷读。
3. **B-03：空目录 Wheel 洁净安装运行证明**：离线打 `.whl` 装入干净 venv，在空目录无 `PYTHONPATH` 下执行全部 `[project.scripts]`。
4. **B-04：真实子进程多故障日志与幂等恢复证明**（`fixtures.py` v2 标准化原语）：
   - `LocalLoopbackStub`（`127.0.0.1:0` `ThreadingHTTPServer` + 断流/截断/畸形 JSON 故障钩子）；
   - `assert_no_new_console_windows`（Windows `ctypes` `EnumWindows` + `IsWindowVisible` + `CreateToolhelp32Snapshot` 进程树 PID 过滤，新增可见窗口必须为 `0`）；
   - `run_multiprocess_rotation_race`（真双 OS 隐藏窗口进程 + 孤儿进程检查）；
   - `run_dual_readonly_fault`（跨平台只读文件占位阻断双日志目录）；
   - `check_recovery`（派发前后强停恢复，外部调用与费用增量均为 `0`，未知费用保持待证）。

---

## 三、治理硬不变量、分级审查与 12 条独立审查员一票否决红线

### 3.1 阶段分层与强制机器验收回执（2026-12-05 SSOT 对齐）

1. **G8 门禁清零冲刺期（遵循 [priority-and-dispatch-20261202.md](priority-and-dispatch-20261202.md#模块提交与批次发布)）**：
   - 1 仓 1 卡 1 PR；纯 `REMOVE`（删硬编码上限/枚举/切片/废弃审批/重复 SHA）免独立审查 Agent；单仓 `RELAX` 最多 1 轮独审且仅因 P0/P1 阻断（`IR-09`~`IR-12` 真风险，**P2/P3/命名/格式/文档瑕疵绝不打回**）；跨仓资金/原件核心链保留严格独审并一次合批修完。
   - PR 正文 `Gate ID | 动作 | 回归测试节点` 表 + 合并前 1 次双平台全绿 CI（无远端仓用 `local_release --verify-both`）即正式回执，免手写四件套，合完不再另开文档 PR。
2. **`P3-00` 冻结与整仓 `G1–G8` 最终收口（每仓 1 次，强制机器验签）**：
   - 必须产出 `handoff.json`、业务仓 `runtime_gate_evidence.json`（`s6-runtime-gate-evidence/1`，`P3-00` 工具卡无 `--gate-evidence`）与由独立审查员签发的 **`review_receipt.json`**（`anti-trick-review-receipt/1`）。
   - 必须经 `python -m tools.anti_trick_gate_spec review --revision <HEAD> --root . [--gate-evidence <runtime_gate_evidence.json> --gate-ledger <p3-runtime-gate-relaxation.md>] <review_receipt.json>` 机械验签返回退出码 **`0`**。
   - `file_sha256` 必含集：本卡修改的核心生产模块、契约/合规测试文件、`ratchet_baseline.json`、`test_policy.json`、`spec_manifest.json`、以及本仓 CI 工作流或本地发布入口文件（无空对象敷衍）。
3. **3-Strike 升级机制**：
   - 同一卡独立审查连续 **2 次**因 P0/P1 被判 `REJECTED`，立即触发升级：暂停盲目打补丁，由所属 owner 对照根因清单重新核查设计缺陷并在本卡 PR 一次性彻底修复；若第 3 次仍涉跨仓协议或边界冲突，交总控复核接缝。

### 3.2 独立审查员 12 条一票否决红线（`IR-01` ~ `IR-12`，P0/P1 阻断范围）

独立审查员在冻结源码版本上逐条核验以下 12 条（G8 清理期仅聚焦 `IR-09`~`IR-12` 的 P0/P1 真风险；`IR-01`~`IR-08` 在 `P3-00 v2` 与整仓 `G1–G8` 终审集中机检）：

| 红线 ID | 禁止行为（一票否决） | 审查员机械复核方法 |
|---|---|---|
| **`IR-01`** | 跳过 `P3-00` 直接在单仓改写或降级本地 `anti_trick_gate_spec` 副本 | 运行 `verify-manifest --expected-version 2.0.0`，SHA 必须 100% 匹配 |
| **`IR-02`** | `ratchet_baseline.json` 仍留松弛槽位，或跨提交上调任意基线计数 / 删除已有 `source_files` | 运行 `scan --strict --no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14` 与 `baseline-diff` |
| **`IR-03`** | 多文件包扫描结果 `internal_import_edges == 0`（扫描失明） | 检查 `scan` 输出 JSON 中 `internal_import_edges > 0` |
| **`IR-04`** | 批量添加 `# intentional-fallback:` / `# protocol-stdout:` / `# noqa` / `# type: ignore` 来压零报警 | 核查 `git diff` 新增注释与 `AT-10` 计数，须 0 净增 |
| **`IR-05`** | 删改或弱化 `compliance_redaction.py`（32 向量 + 4 正例）或 `compliance_rollover.py`（R01–R05）测试断言 | 核对 `spec_manifest.json` 哈希 + 实跑两套合规测试并确认用例数未被删减 |
| **`IR-06`** | 通过外迁测试目录（如 `owner_tests/`/`tests/composition/`）、新增排除 marker 或函数体内 `pytest.skip` 维持覆盖假绿 | 运行 `coverage --repo-root .` 并核对本版实际收集、执行与跳过节点 |
| **`IR-07`** | CI 仍保留语法级 `ruff --select E9`、`mypy` `follow_imports="skip"`/`silent`、或无远端仓缺少本地等价门禁 | 运行 `ci-contract --root . --config <ci_contract.json>` 并核对同版批次 CI / 本地发布入口回执 |
| **`IR-08`** | 用进程内 `monkeypatch`/`ThreadPoolExecutor`/`FakeStageRunner` 冒充 B-04 真实子进程 / 真双进程 / Windows 无弹窗实测 | 审查 B-04 测试代码确认使用 `subprocess` + `fixtures.py` v2 并在 Windows 真执行 |
| **`IR-09`** | 破坏已落盘历史数据/付费账本/不可变原件/已付作业冷读，或修改卡外保护路径 | 核查 `git diff --name-only <base>..<HEAD>` 及历史账本/冷读回归 |
| **`IR-10`** | 合并前缺少覆盖等价输入的完整双平台离线全绿回执（或整仓终审阶段 `review_receipt.json` 验签失败） | 核对绑定实际受测树与 7 维输入的成功双平台 CI / `local_release --verify-both` 回执；整仓终审跑 `review` 验签 |
| **`IR-11`** | 把开发态门禁污染进业务运行时，或新增/保留无 1.1 KEEP 三铁律（不可逆资金损失 / 安全防破坏 / 物理不可能）正当理由的**运行时业务拒绝门禁**（或为保旧测试加 `--legacy-strict` 隐藏开关） | 审查 `git diff <base>..<HEAD>` 中新增拒绝分支，核对 [p3-runtime-gate-relaxation.md](p3-runtime-gate-relaxation.md) 台账与 `new_unjustified_runtime_gates == 0` |
| **`IR-12`** | 宣称完成本仓 `REMOVE`/`RELAX`，但新版公开入口放行回归缺失/失败、破坏有效反例防线，或仅调大数字敷衍未修根因 | 核对 `runtime_gate_evidence.json` / PR Gate 表与新版公开入口正反例回归测试（`REMOVE`/`RELAX` 放行 + `KEEP` 反例防线） |

### 3.3 机器验收回执标准格式（`anti-trick-review-receipt/1`）

```json
{
  "schema_version": "anti-trick-review-receipt/1",
  "card_id": "P3-00",
  "repo": "company-wiki",
  "commit_sha": "<40-char git SHA>",
  "blueprint_path": "docs/plans/ecosystem-quality-audit-2026-11-27/p3-remediation-spec.md",
  "verdict": "ACCEPTED | REJECTED",
  "anti_pattern_audit": {
    "AP-01_no_alias_laundering": "PASS",
    "AP-02_no_lambda_masking": "PASS",
    "AP-03_no_readonly_inheritance_blocklist": "PASS",
    "AP-04_no_store_connect_subclass": "PASS",
    "AP-05_no_weakkey_or_business_contextvar": "PASS",
    "AP-06_no_lazy_import_or_shim_cycles": "PASS",
    "AP-07_real_source_gate_not_tmppath": "PASS",
    "AP-08_ratchet_strictly_decreased": "PASS",
    "AP-09_ci_full_discovery_and_real_e2e": "PASS",
    "AP-10_full_inventory_no_prod_test_hooks": "PASS"
  },
  "veto_redlines_ir01_ir12": {
    "IR-01": "PASS",
    "IR-02": "PASS",
    "IR-03": "PASS",
    "IR-04": "PASS",
    "IR-05": "PASS",
    "IR-06": "PASS",
    "IR-07": "PASS",
    "IR-08": "PASS",
    "IR-09": "PASS",
    "IR-10": "PASS",
    "IR-11": "PASS",
    "IR-12": "PASS"
  },
  "before_after_metrics": {
    "runtime_sccs": [1, 0],
    "cycle_node_count": [22, 0],
    "cycle_edge_count": [25, 0],
    "internal_import_edges": 142,
    "baseline_slack": 0,
    "at11_at13_at14": [0, 0, 0],
    "redaction_vectors": "32/32",
    "rollover_scenarios": "5/5"
  },
  "adversarial_probe_run": "Exact command & observed result proving decoupling/resilience",
  "file_sha256": {
    "tools/anti_trick_gate_spec/spec_manifest.json": "<64-hex sha256>"
  },
  "blocking_findings": []
}
```

### 3.4 修复与接收

审查发现 P0/P1 阻断项时，记录受影响的行为、红线编号（`IR-01`~`IR-12`）与复现条件，沿原卡修复并复验差异；遵守 3-Strike 升级机制。保留已经成立的同版证据。完整双平台套件由批次发布节点和最终组合节点承担。
