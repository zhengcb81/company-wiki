# S6 · 12 个模块的架构、日志和端到端测试整改

**2026-12-05 执行口径升级（SSOT 单源 + 整仓一卡 + 分级独审）**：三批 16 张外包卡（含 12/04 五张 G8 卡）与 `GR-01` 服务端（`StockQA PR #25` `master@e74c8890` + `StockWiki` 本地 `17f7b6b7`）均已验收并线；`IQS`/`Dashboard` 候选已推送。即日起全面启用[2026-12-05 极速清理规则（SSOT）](priority-and-dispatch-20261202.md#模块提交与批次发布)：**主线 A 立刻合流 `GR-01` 与 `FF→ET`、主线 B 按“1 仓 1 卡 1 PR”全仓并行清零剩余单仓门禁**，纯 `REMOVE` 免独审、`RELAX` 最多 1 轮 P0/P1 独审、PR 即回执不再另开文档 PR，死守资金/安全/落盘历史数据与合并前 1 次完整双平台全绿四条底线。[总进度](progress.md) · [施工卡模板](harness_lanes/CARD_TEMPLATE.md)

> **主线位置：`S6`（已接入 PWF 主线，作为 `feedback-loop-2026-11-17` S5-10 / F4 收尾线的直接后续，排在 W12 业务摘要恢复之前）**
> **当前状态（2026-12-09 — S6 全面收官 ✅）**　**S6 Phase 0 – Phase 5 全生态 12 仓整改与七维离线真实 E2E 矩阵（12/12）+ `P5-CROSS` 跨仓总验收（`source-system.yml` [Run 48333669780](https://github.com/zhengcb81/company-wiki/actions/runs/48333669780) Ubuntu + Windows `Verified release` 双绿、`CWP↔StockWiki` 61/61、`StockWiki↔IQS` 19/19）已 100% 完成并合入各自官方主线**，`config_doctor.py` 健康。现已就绪，待用户指令即可恢复 **W12 药明康德**业务循环（继续保留原 `/8` 未知费用与作业号）。12 仓主线 HEAD 与审查/CI 总账见 [progress.md](progress.md)。
> [前序 F4 正式回执](../feedback-loop-2026-11-17/f4-closeout-20261126.md) · [后续 W12 业务检查点](../du11-source-closure-2026-10-18/CURRENT_STATUS.md)
> **配套核心文档**：
> - **审查发现与逐仓 `file:line` 证据**：[findings.md](findings.md)
> - **防偷懒/反伪解耦四层治理机制**：[anti-trick-governance.md](anti-trick-governance.md)（含反模式、静态规则、行为验证和独审记录示例）
> - **逐仓目标架构与实施蓝图（M01–M12）**：[module-blueprints.md](module-blueprints.md)
> - **审查与验证日志**：[progress.md](progress.md)
> - **父级总控**：[CURRENT_STATUS.md](../du11-source-closure-2026-10-18/CURRENT_STATUS.md) · [模块边界计划](../module-boundaries-2026-11-11/task_plan.md) · [反馈工程计划](../feedback-loop-2026-11-17/task_plan.md)

## Goal

工程交付以 [2026-12-05 总控规则（SSOT）](priority-and-dispatch-20261202.md#模块提交与批次发布) 为唯一规范源；11 个子仓 PWF 仅保留指向该 SSOT 的链接及本仓特有命令，不再重复维护全局条文。

12 个模块各自维护代码和状态，经公开接口协作。按真实故障、上下层替换、完整溯源和原作业恢复验收。兼容既有线协议，保护原件及费用账本，所有工程验证使用隔离数据和本地替身。

## Current Phase

2026-12-03 先整组清理业务误拒，再修 Phase 1/2 的八类漏项，最后验收原 Phase 3 的五仓。CWP 历史 SEC、来源归属事务和定向扫描，RF 草稿、FF 指定电话会视图与 IQS 筛选池分页均已并线。MC 的发现、解码和段落三项已在两个平台验收并线。IQS 设置读写已在正式主线通过冷启动实测。CWP 的 ET 原件与正文、空队列，以及 FF 两种公开输出均已发布。CWP 把只在 HTTP 头声明的原件编码留到冷读复用，G12 已按整项验收。StockQA 与 StockWiki 进入服务端的整组设计。完整版本、开放范围与五仓独立工作目录见[进度台账](progress.md#正式发布与在验收版本)及[分工表](priority-and-dispatch-20261202.md)。

GR-01 研究执行链的服务端已完成本轮基线核对，StockWiki 已独审并合入本地 master。StockQA 账本及发布已过关键试验，正在收口高级执行入口并做两仓组合。StockQA 核对单笔费用在模型、外部搜索和 MCP 入口的归属，StockWiki 同期核对其整组旧委托和非交互入口；之后 IQS、Dashboard 依次切换。整组出口及并行采集线见[当前切换顺序](priority-and-dispatch-20261202.md#当前整组验收和切换顺序)。

首批止血与参考工具均已发布。Phase 1 的原验收使用了实际收集清单、执行回执和独审。12 月 2 日复审核实清单仍有资产漏收，十二仓的新标准复验仍开放。Phase 2 先冻结作用域和失败证据，再按仓落实真实入口、诊断韧性与原作业冷读。只有实际依赖未发布 owner 资产的组合测试单列本机验收，公开套件与本机套件的合计覆盖仍需对齐。P0-12 按 owner 保留有在途工作或独有内容的工区。

---

## 全局执行编排与关键依赖图

```mermaid
flowchart TD
  Start["S6 首批止血与参考工具已交付"] --> P0["P0-01…11 · 各仓止血"]
  Start --> P10["P1-00 · 独立开发检查工具"]
  P0 --> A["每仓各自复现、定向回归、独审并接入发布线"]
  P10 --> B["工具正反例、自测与独审"]
  A --> P1["已完成 · Phase 1 逐仓实际执行与独审"]
  B --> P1
  B --> QA["StockQA 无首批止血卡，工具就绪后按 owner 队列接入 Phase 1"]
  P1 --> P2["已完成 · Phase 2: 全 12 仓双层可追溯日志闭合<br/>(100% 入口 + 跨进程锁轮转 + stderr 兜底 + L1-L4 活性门)"]
  QA --> P2
  P2 --> P3A["Phase 3A (核心重灾区): StockQA + CWP<br/>拆上帝类、清 9 类技巧、SCC 归零"]
  P2 --> P3B["Phase 3B (知识库/模型/UI): StockWiki + RF + Dashboard + IQS<br/>去 Store 绕过/lambda/145 垫片"]
  P2 --> P3C["Phase 3C (采集/工具/打包): FF + ET + SID + Audit + IR + MC<br/>标准 PEP 621 打包 + 去测试污染"]
  P3A --> P4["Phase 4: 全 12 仓硬编码清零 + Typed Settings<br/>+ 原子 I/O 统一 + 全仓 mypy/ruff + 4 套技能同步"]
  P3B --> P4
  P3C --> P4
  P4 --> P5["Phase 5: 全 12 仓七维离线真实 E2E 体系<br/>+ 跨仓 source-system.yml 实跑闭环"]
```

## 实施分工和验收

| 工作 | 写入范围 | 验收时点及证据 |
|---|---|---|
| P0-01 至 P0-11 | 原派发者各写本仓止血实现和回归。CWP P0-06 使用 `C:/Temp/s6/cwp-p0`。 | 用当前发布目标验证失败，再在候选上通过同一用例，覆盖本卡其他故障。交出候选 SHA、命令和结果。独立审查员核对差异和关键反例；已有同版测试或 CI 可直接引用。有一仓通过即可并入该仓发布线。 |
| P1-00 | `C:/Temp/s6/cwp`，仅 `tools/anti_trick_gate_spec/` 内的参考工具、夹具、示例和说明。 | 在隔离夹具上证明已定义规则能发现违规并放行合法写法；抽一个真实目录确认工具能工作。独审聚焦漏报、误报及零运行期依赖。通过即可供 Phase 1 各仓采用。 |
| 总控与后续 Phase 1 | 总控只维护主仓 PWF 和接收记录；owner 负责本仓集成。 | 两条线分别验收。有止血卡的仓在两侧都就绪时汇合。StockQA 没有首批止血卡，工具验收后由既有 owner 排期。同仓变更重叠时由原 owner 在当前发布头合并，重跑受差异影响的用例。全仓离线套件及双平台覆盖集中在 Phase 1 的发布节点。 |

首批卡使用当下可执行的本仓测试。未建立的 AT/B 规则、工具安装、新双平台矩阵、另签蓝图或逐文件哈希都不属于它们的前置条件。已有精确版本的独审与测试只记录一次。原报告若在实际发布目标已修，提供原失败和现版回归，由独审确认结案。涉及 Windows 的行为用原生 Windows 取证。后续跨仓协议只在接口或组合发生变化时复验。

## Next Step

**S6（Phase 0 – Phase 5，全生态 12/12 仓 + `P5-CROSS` 跨仓总验收）已 100% 正式收官！** 待用户确认后从原检查点恢复 **W12 药明康德**业务循环（继续保留原 `/8` 未知费用与作业号）。最新 12 仓主线与验证总账见 [progress.md](progress.md)。

---

## 分阶段详细施工卡（Phase 0 – Phase 5）

### Phase 0 — P0 线上实时缺陷止血与分支/工作区对齐
- **Status:** 11 张止血卡均已发布。正式 T3 绑定、私有 CI 回执和工区归属保留独立待办。
- 11 张各有发布目标上的修复或已修证据时，结束首批止血。P0-12 清理按工作区单独核销，只处理已有归属且可安全回收的目录。无须等待所有工作区一致才能交付止血修复。

| 卡号 | 责任仓 | 精确落点与详细施工动作 | 关键行为与验证用例 |
|---|---|---|---|
| **P0-01** | `revenue-forecast-audit` | 修复 `skills/revenue-forecast-audit/scripts/feedback_owner.py:187` 实时 `NameError`（`_capture_events` → `select_capture_events(run, metadata, role, native_id, audit.canonical_role_events)`）。 | 真实子进程 `feedback_owner.py replay` 覆盖 `audit-capture`/`audit-finding`/`audit-operation` 三家族，验证冷读与幂等重放。 |
| **P0-02** | `earnings-transcripts` | 修复 `reader.py:21,36` `__TEMPLATE_FILE`/`_TEMPLATE_FILE` 实时 `NameError`；为 `retrieval_runtime.py:317-323,386-409` 补齐 Windows `CREATE_NO_WINDOW` 与 Job Object / POSIX 进程组回收。 | 真实 `reader.py` HTTP `GET /` 返 200；Windows 真实子进程强杀探针证实孙进程 0 残留且本次进程树新增可见控制台窗口数为 0。 |
| **P0-03** | `industry-research` | 抽取共享 JSON 键常量修复 `deepseek_client.py:603` (`evaluation_basis`) vs `report_generator.py:596` (`recommendation_basis`) 静默丢数据（兼容旧键）；接通死参数 `--model:660`；抽取统一 `_write_json_atomic` 修复 6 处 bare filename 崩溃。 | `evaluate_company → report_generator` 端到端测试断言推荐依据非空；`--model` 透传到请求体；`--output out.json` 在临时空目录成功原子落盘。 |
| **P0-04** | `StockWiki` | 建立唯一 `stockwiki/core/sqlite_uri.py`（`.resolve().as_uri() + "?mode=ro"`）修复 `dashboard_onboarding.py:145`、`quick_scan_identity.py:151`、`security_id_normalization_store.py:71`、`quick_scan_observations.py:212`；删 `dashboard_onboarding.py:502` 死三元与 `quick_scan_store.py:404-415` 3 块重复 `if`；修 `_save_prepared():402` 越权 `commit()`；给 `ui.py:255` POST 加 `MAX_POST_BYTES` 上限。 | Windows 使用含 `#`/`%` 的合法目录，POSIX 补测含 `?` 的目录，真实 SQLite 读准原库且未新建错库；超限 POST 返 HTTP 413；事务回滚探针证明 `_save_prepared` 不越权提交。 |
| **P0-05** | `invest-quick-scan` | 抽统一 `foundation/file_lock.py` 修复 `dashboard_jobs.py:156-168` 80ms 魔数重试静默 `break`（可配置等待超时 + 超时后强制落盘可冷读终态，绝不困在 `'preparing'`）；为 `open_dashboard.py:168` 与 `tools/run_tests.py:134` 补 `CREATE_NO_WINDOW`。 | 注入 200ms 锁占用并发测试，断言失败作业准确迁移至终态且冷读可见。 |
| **P0-06** | `company-wiki` | 重构 `dayu_cli_adapter.py:220-260` 改走公开 `bounded_process.run_bounded`（显式环境白名单剔除 `RESEARCH_FEEDBACK_*` 与无关密钥、流式排空管道防 >64KiB 死锁、Job Object 回收孙进程、stderr 脱敏）；核对既有输入预算。依据 `3d822c41e` 已取消的表示限制，删旧死常量，保留有效请求预算及独立的业务边界。 | 子进程吐出 512KiB stdout+stderr 不死锁且子环境零密钥泄漏；验证合法的大 JSON 继续被接收，并复验已有实际限额的结构化错误。 |
| **P0-07** | `filing-fetch` | 为 `ff_scheduled_windows.py:208-212` 补显式可配置 `timeout=`；将 T3 探针逻辑从 `tests/test_e2e_download.py` 抽至正式模块，移除 `ff_t3_receipt.py:350-379` 对 `tests/` 的 `exec_module`；保留原输入协议和 `622a6a4` 已验收的本地配置读取；继续执行既有采集限额。 | 阻塞子进程在超时边界稳定退出并写轮转日志；在只含正式模块的隔离目录执行 T3 探针；确认运行时无需 `tests/`。 |
| **P0-08** | `StockInfoDLSimple` | 统一 `cninfo_api.py:422-424` 无预算与有预算 `fetch_pdf` 为同一流式路径，强制校验 `Content-Length` 防截断 PDF；移除 `:487-489` 先 `unlink` 再 `replace` 窗口并在 `feedback_files.py:40` 补 Windows `WinError 5/32` 重试。 | 本地 `127.0.0.1:0` HTTP 替身发 `Content-Length: 10000` 实际只发 500B `%PDF-` 后断连，断言稳定拒收；替换失败时原文件完好。 |
| **P0-09** | `revenue-forecast` | 修复 `scripts/contracts/document.py:1210,1258,1316-1325`：收窄 `except` 仅捕获显式领域校验异常，内部编程错落盘完整堆栈并显式失败不伪装为输入校验错。 | 注入模拟引擎 `KeyError`/`AttributeError` 回归测试，断言不进入用户校验错误列表而是显式抛出并落日志。 |
| **P0-10** | `MeetingConverter` | 修复 `audio_utils.py:30-45` `ffprobe` 校验 `returncode != 0` + 可配置 `timeout=` 抛 `AudioProcessError`；修复 `transcribe.py:173-188` 遇到非法 `config.json` 时 fail-closed（不再无校验回退或静默关闭翻译）。 | 坏音频/超时 `ffprobe` 子进程回归 + 非法 `config.json` 真实 CLI 回归全绿。 |
| **P0-11** | `investment-dashboard` | 按[交接台账](progress.md#首批交接台账)在当时的 owner 发布头整合本卡差异，保留 RF verified-scope 配置、owner 作业分页和已发布资产。统一构建校验 `apps/web/dist`；`http.py:469-483` 缺失 `dist/index.html` 启动期 fail-fast（除非 `--api-only`）；`main.py:52-55` 禁止吞 `adapters.factory` `ImportError`；`main.py:67` `--data-dir` 为文件时立即报错禁止退回 `Path.home()`。 | 缺 `dist` / 坏 `--data-dir` / 损坏 adapter 导入均非零退出并写诊断，真实 `Path.home()` 零写入。 |
| **P0-12** | **全生态分支与工作区卫生** | 总控只读列出工作区、归属、独有提交与运行用途。由所属 owner 核实并处理确已弃用且无独有内容的目录。存在分叉、活动修改或运行进程时保留原工区，单列记录。 | 记录各 owner 的发布分支、实际运行版本及工作区归属；在途、含独有内容和运行中的目录保留。 |

---

### Phase 1 — 防偷懒机械安全网落地、CI 假绿清零、Windows 矩阵与历史缺陷 100% 锁定
- **Status:** P1-00 独审完成并发布。P1-03 ET、P1-04 SID 发布版双平台 CI 通过。P1-02 FF 精确主线双平台通过。P1-07 StockWiki 的双平台、独审、本地并线记录见下文。CWP 的精确双平台 27 项和公开组合均通过，已快进 `master`。IQS 同版正式 CI、覆盖聚合和历史组合已验，已推远端 `master`。RF 独审及修正版双平台通过并推远端 `main`，发布跑次已通过。Audit 隔离分片后 Windows、Ubuntu 各 869 项和独审通过，快进本地主线。MC 已独审及快进发布，精确发布版双平台通过。IR 首轮 Windows 的 8.3 别名差异已复验，精确候选双平台通过和独审完成，已推 `main`。Dashboard 已通过独审及 Windows、Ubuntu 同版验收，已推远端 `main`。StockQA 检查点及附件冷恢复同版双平台和独审通过，已推实际 `master`，历史委托测试集成也已双平台通过并推送。StockWiki 无远端，已通过最终原生 Windows 本地全量 2,390 项、Ubuntu 全量 2,385 项及最终修改测试的 Ubuntu 8 项复验，独审后快进本地 `master`。Phase 1 完成。
- P1-00 与止血并行。后续各仓将适用规则接入本仓现有 CI；见上表的汇合条件。

| 卡号 | 范围 | 具体施工细节 | 退出硬指标 |
|---|---|---|---|
| **P1-00** | **全生态标准门禁规范** | 在 `company-wiki/tools/anti_trick_gate_spec/` 沉淀零外部依赖参考实现（支持 `AT-01..AT-12` + `ratchet_baseline.json` 格式 + `B-01..B-04` 通用测试夹具模板 + `review_receipt.json` 校验脚本），各仓按单仓独立拷贝/定制使用（零跨仓运行期导入依赖）。 | 门禁自身通过正反例自测（能 100% 抓获 AP-01..AP-10 全部 10 种合成作弊代码，且零误报合法 `Protocol` 组合代码）。 |
| **P1-01 ~ P1-12** | **逐仓 CI、Windows 矩阵与历史缺陷锁定（每仓 1 卡）** | 按 [module-blueprints.md](module-blueprints.md) 逐仓实施：<br>1. 废除全部硬编码樱桃采摘测试列表（CWP `CI_CONTRACT_CASES`、FF `CI_TESTS`、ET 4 文件清单、SID 7 文件清单、RF 75 项 `CI_TESTS`、StockWiki `SHORT_TESTS`、IQS 7 文件清单、Dashboard 3 文件清单与坏 `testpaths`、StockQA `DAILY_TEST_TARGETS`、IR 7/15 清单），统一改为 pytest 目录发现 + `@pytest.mark.{unit,contract,e2e_offline,regression,live}`；<br>2. 补齐 `windows-latest` CI 矩阵（含更新 MC `test_ci_workflow_config.py:79-89` 解除单 OS 限制）；Audit 建 `.github/workflows/ci.yml` + 本地 `.githooks/pre-push` 门禁；CWP `source-system.yml` 增加 `src/**` 触发；<br>3. 每仓落地 `tests/contract/test_anti_trick_gates.py` + `ratchet_baseline.json`（先锁定存量上限防新增，Phase 2–4 逐阶段归零）；<br>4. 补齐 `findings.md` 中所有尚未在 CI 执行的 35+ 类历史缺陷回归用例（如 StockQA Bearer 脱敏与坏 checkpoint、ET 启动失败/stderr/reader、SID `cninfo_api`/`downloader`、IQS `IncompleteRead`/多题去重、Audit `audit-capture` replay、FF Windows 定时 tick 与 schema 2.0、StockWiki 跨库提交与 `#`/`%` URI、Dashboard 幽灵 `correlation_id`、MC `ffprobe` 与 CLI 优先级）。 | `AT-12`（CI 收集覆盖非 `live` 测试 **100%**）在全部 12 仓通过；10/10 有远端仓在精确 SHA 通过 **Ubuntu + Windows** 双平台 CI（私有仓附完整本机双验+待登录核验记录；无远端仓通过本地预推门禁）。 |

---

### Phase 2 — 全 12 仓统一双层可追溯日志与错误传播体系闭合
- **Status:** 12 仓的测试和独审已通过并并线。StockWiki 双平台及 C06 完成，本地 `master` 已快进至同一版本。最新分仓状态、真实组合和复验见 [progress.md](progress.md#phase-2-后续候选和组合证据)。发布后继续核对实际漏记场景。验证、根因和修复以各仓直接证据为准，Phase 3–5 保留原验收范围。
- **前置**：每仓开工前须提交 100% 入口盘点表（Step 0），严禁“只改 1 个试点入口就宣称完成”（AP-10）。

首批独审固定了两条共用行为，放进每仓已有关键验收。原作业号经过脱敏映射后仍能由原调用坐标查回，兼容历史已保存记录，重复调用不能因此生成新作业或新费用。坏可选诊断、无法读取的实现指纹，以及日志目的地失效都属于诊断状态。已提交的业务结果和原机器协议应保持一致，提示只走已有可读通道。独立审查核对真实结果与冷读，应用入口无需新增许可或检查。

采用独立后台进程的 owner 要用原 RPC 或提交入口验证控制请求能先回告，并用同一作业释放业务子进程。后台日志由 owner 的通道收集。验证真正的启动故障和全部日志落点失效，同时验证 stdout 协议和异步恢复。

各仓的大节点 B-04 复用本次已证实的历史场景。用上一发布版的公开入口构造原工单和失效记录，在新候选查回原工单，核对原账簿和派发计数。拥有投递队列的仓同时覆盖写入前中断、写入成功回执未确认、损坏可选明细。拥有 JSONL 的仓加一次未结束末行后追加，确认旧字节保留且新记录可冷读。按模块实际支持的入口共用这一组验收。

| 卡号 | 范围 | 具体施工细节 | 退出硬指标 |
|---|---|---|---|
| **P2-01 ~ P2-12** | **12 仓全入口轮转日志与错误链闭合（每仓 1 卡，可按仓并行）** | 按 [module-blueprints.md](module-blueprints.md) 逐仓落地统一双层日志规范：<br>1. **100% 入口覆盖**：所有 CLI、HTTP、Worker、Scheduler、`feedback_owner`（补齐 CWP 3 console scripts+`scheduled_reading`、FF `JobStore.append_log`、ET 4/6 入口、SID `feedback_owner`/`main` 早期启动、RF 16+ CLI、Audit 11+ CLI、StockWiki 5 入口、IQS `open_dashboard`、Dashboard `main`/uvicorn/adapters、StockQA 11 二级 CLI+`feedback_owner`、IR 10 业务文件+`feedback_owner`、MC `feedback_owner`/库模式）；<br>2. **并发轮转 + 写入点强脱敏**：跨进程文件锁（`msvcrt`/`fcntl`）+ Windows `PermissionError` rollover 保护（重点修复 Dashboard `_RuntimeLog`、IR `native_feedback`、Audit `doRollover`、FF `JobStore`）；统一覆盖 `Authorization: Bearer/Basic`、多行折行凭据、URL userinfo、`sk-`/`tvly-`/`ghp_`/`AIza`；<br>3. **绝不静默丢日志、绝不污染 `stdout`**：撤销 CWP `warn_on_stderr=False`、ET `warn_on_failure=False` 与 FF/RF/StockWiki/IR 静默吞错；将 StockQA `logger.py:588`、MC `transcribe.py:127`/`core/feedback.py`、IR `deepseek_client.py` 日志与告警写入所属诊断通道；已用 stderr 承载整份 JSON 回执的入口按原协议保留机器输出；<br>4. **根治堆栈自毁**：StockQA `logger.py:407` 改为**尾段截断**保留异常类与最后栈帧；CWP `triage_diagnostic.py` 与 ET `retrieval_diagnostics.py` 保留自定义异常类；IQS `runtime_feedback` 开放脱敏诊断摘要；Dashboard 消除 `http.py:317`/`main.py:89` 幽灵 `correlation_id`、给 `adapters/common.py:fail()` 补 `cause`、给 `cwp_stream.py` 补 `child_result()`、前端 `OriginalPreview.tsx`/`<Load>`/`api.ts`/`capabilities.ts` 全透传展示 `correlationId`；清零全生态 **256 处无日志 `from None`**、**146 处缺 `exc_info=True`** 与静默 `except Exception`；<br>5. **日志活性门禁（L1–L4 / B-04）**：每仓固化“坏输入带合成凭据落盘脱敏尾栈”与“双只读目录保原退出码+stderr 告警”真实子进程回归。 | 12 仓入口轮转日志覆盖率 **100%**；`AT-11` 日志项清零；`B-04(a)(b)` 全部真实子进程通过；Dashboard 前后端真实浏览验证失败页可见可查 `correlationId`。 |

---

增量复验要校验可直接重现的原因。原调用方收到失败但原号查不到证据、或只有模糊的结束状态，都要从正常入口复现。进程来不及写日志时，验收恢复入口按原作业保留已观察的终止状态、最后实际阶段与不确定的副作用。可选日志损坏不能遮住另一份有效的原始证据。

### Phase 3 — 架构级真正解耦、封装收口与 PEP 621 标准化打包（清零 AP-01..AP-10）
- **当前状态（2026-12-08 — COMPLETED ✅）**　**12/12 仓全部完成**：前 7 仓（ET / IR / MC / SID / Audit / RF / Dashboard）早已验收并线；Stage 1（12/12 G8）与 Stage 2（12/12 `P3-00 v2` + `G1–G7`）已全部并线；Stage 3（Option A）剩余 5 仓（`invest-quick-scan` PR #40、`filing-fetch` PR #33、`StockWiki` WP1–3 + G2b `3466b90`、`StockQAbyLLM` PR #33–#38、`company-wiki` PR #61–#64）及跨仓接缝（`source-system.yml` [Run 48014348246](https://github.com/zhengcb81/company-wiki/actions/runs/48014348246) 双绿、`CWP↔StockWiki` 61/61、`StockWiki↔IQS` 19/19）均已正式收口。[最新总账](progress.md) · [外包卡结案台账](stage3-outsource-workcards-20261206.md)。
- **核心纪律**：以逐仓蓝图约束职责、公开协议和允许的依赖。涉及边界取舍时由相关 owner 在动工前评审接口；在模块交付时做独立审查，按实际变化选择阻断导入、纯端口替身或洁净安装测试。

| 批次与卡号 | 目标模块 | 核心架构重构摘要（详图见 [module-blueprints.md](module-blueprints.md)） | 不可伪造的退出硬指标 |
|---|---|---|---|
| **Wave 3A-1 (`P3-01`)** | `StockQAbyLLM` | 拆 7,085L `quick_scan_work_store.py` 为 `sqlite_engine` + 7 领域 Repo；拆 3,687L `llm_runner.py`；删 17 个 `api_*` 别名与重复 `MODULE_API_PROTOCOL`；`ReadOnlySQLiteEngine` 组合替继承+`__getattribute__`；显式 `DispatchContext` 替 9 全局 `ContextVar` 与 `WeakKeyDictionary`；消 `sys.path.insert`。 | SCC `23→0`；`STORE_SQL_ADAPTERS` `21→0`；延迟导入 `384→0`；私有属性 `46→0`；最大文件 `7,085→≤600L`；B-01/B-02/B-03 全绿。 |
| **Wave 3A-2 (`P3-02`)** | `company-wiki` | 267 文件 `source_catalog/` 拆为 7 层显式子包 DAG；清零 8 条 `_COMPATIBILITY_PORTS`；拆 `automation/store.py` 为 Repo + `UnitOfWork` + 监听器；在生产树启用 `runtime_import_cycles() == ()` 强制断言；统一 `catalog_storage` 单 SQLite Owner；隔离历史 `scripts/`。 | SCC `18→0`；`_COMPATIBILITY_PORTS` `8→0`；延迟导入 `1,706→0`（除 `# optional-sdk:`）；存储包外 `sqlite3.connect` `54→0`；B-01/B-02/B-03 全绿。 |
| **Wave 3B-1 (`P3-03`)** | `StockWiki` | 删除 `_ReadStore`/`_ReadReceipts`/`_ReadOnlyObservationStore` 子类与全部外部 SQL，建公开只读仓储；拆 2,565L `public_company_assessments.py`；破 3 环并撤 `test_f05` 循环豁免、扩扫描至全包；根 CLI 入 `pyproject.toml`；跨库 Saga 状态机显式化。 | SCC `3→0`；存储包外 `sqlite3.connect` `66→0`；跨域私有导入 `290→0`；`sys.path.insert` `10→0`；B-01/B-02/B-03 全绿。 |
| **Wave 3B-2 (`P3-04`)** | `revenue-forecast` | 建 `pyproject.toml` (`src/revenue_forecast/`)；拆 1,512L `rf_job_facade.py` 并将 `FakeStageRunner`/`SimulatedProcessDeath` 移出至 `tests/doubles/`；建 `CatalogRepository(Protocol)` 消 `catalog._*` 与环；依赖倒置解除 `revenue_core` 回调/`E402`；拆 995L `_validate_forecast_output`。 | SCC `1→0`；私有导入/属性 `22/19→0`；延迟导入 `148→0`；`sys.path.insert` `18→0`；生产零测试替身；B-01/B-02/B-03 全绿。 |
| **Wave 3B-3 (`P3-05`)** | `investment-dashboard` | 解散 629L `DashboardService` 与 37 个 `lambda` 闭包为独立构造注入用例服务；注入 `IdentityPort` 入 `ResearchAdapter`；`ChainedIdentityAdapter` 替 `self._fallback._read()`；拆 1,082L `iqs/quickscan.py`；清除 `f2_dash_feedback_sample.py` 导 `tests` 与 `feedback_owner.py` 直连 SQLite；修前端 `Documents.tsx` 跨 feature 导入与 `handoffs/` 旧脚本。 | 37 `lambda` 伪端口 → `0`；adapters SCC `21→0`；跨文件私有导入 `35→0`；生产零 `tests` 导入；B-01/B-02/B-03 全绿。 |
| **Wave 3B-4 (`P3-06`)** | `invest-quick-scan` | 建 `pyproject.toml` (`src/iqs_scan/` + `[project.scripts]`)，清退 **145 个 `sys.modules[__name__]` 垫片**；删 `legacy_oracle.py` 跨仓导 `stockwiki` 与测试跨仓导 StockQA `tests.*`；拆 5 个 >950L workbench 巨石，不可变 `RequestContext` 替 `copy.copy(self)`；边界扫描扩全包。 | `sys.modules` 垫片 `145→0`；跨仓导入 `2→0`；延迟导入 `280→0`；最大文件 `1,529→≤600L`；B-01/B-02/B-03 全绿。 |
| **Wave 3C (`P3-07` ~ `P3-12`)** | `FF` / `ET` / `SID` / `Audit` / `IR` / `MC` | 6 仓统一建立/修正 PEP 621 `pyproject.toml` (`setuptools.build_meta`, `src/`, `[project.scripts]`) 清零 `sys.path.insert` 与 `spec_from_file_location`；拆分各仓巨石（FF `fetch_filing.py` 2,095L、ET 3 巨石并清 `main()` 私有参数、SID `feedback_publish.py` 退 `orgid.py`/`StockDownloader`、Audit `audit_run`/`pool_progress` 破 6 文件环、IR `quick_scan_client.py` 2,240L 让离线命令脱 `--config`、MC `core/feedback.py` 1,487L 去全局 `_RECORDERS` 并合 3 份异常链提取器）。 | 6 仓均达成：SCC = `0`、私有导入/属性 = `0`、`sys.path.insert` = `0`、生产零测试导入、空目录 Wheel 安装（B-03）全绿。 |

### Phase 3 可独立派发项

12 月 1 日新增 [P3-07C filing-fetch 回馈投递与原诊断](harness_lanes/p3-07c-ff-feedback-publication-owner.md)。工区 C:/Temp/s6a/ff-fb3，负责 FF 回馈投递步骤，已由用户派发。[P3-01E StockQA 洁净安装验收](harness_lanes/p3-01e-stockqa-wheel-owner-acceptance.md) 已由用户派发，在 C:/Temp/s6a/qa-b3，独立于终态、检查点和模型编排。两张原外派卡范围继续独立。

用户已并行派发 [P3-03C StockWiki 安装版 Wiki 重生成](harness_lanes/p3-03c-stockwiki-wiki-regeneration.md)，工区 C:/Temp/s6a/sw-wr。只负责重生成与健康修复中对应 handler，独立于总控当前的 StockWiki C06 组合。交付本地提交。

本轮可单独派发的两个入口见 [P3-01D StockQA 单公司模型编排](harness_lanes/p3-01d-stockqa-company-model-orchestration.md) 和 [P3-06D IQS 底层身份与分析主体合同](harness_lanes/p3-06d-iqs-contract-validation-owners.md)。总控仍负责现有 FF、CWP、StockWiki，以及 StockQA 与 IQS 已在验收的候选。两张卡已由用户派发。


以下四个工区已从发布基线建立并确认干净。工作目录在 `C:/Temp/s6a/` 下。施工者只拥有卡上写入范围，总控负责状态、与其它线的接口及整卡验收。适合先把独立部分交出去，同时避开在途业务。签收后逐一释放整卡剩余范围，不能把 A 切片记成所属 P3 卡完成。

| 切片 | 仓库 | 工区 | 入口 |
|---|---|---|---|
| P3-03A | StockWiki | `sw34` | [完整施工卡](harness_lanes/p3-03-stockwiki-assessment-registry.md) |
| P3-05A | investment-dashboard | `dash35` | [完整施工卡](harness_lanes/p3-05-dashboard-feedback-storage.md) |
| P3-06A | invest-quick-scan | `iqs36` | [完整施工卡](harness_lanes/p3-06-iqs-offline-temporal.md) |
| P3-07A | filing-fetch | `ff37` | [完整施工卡](harness_lanes/p3-07-ff-filing-usecase.md) |

新增两条可独立施工的切片。各自写入范围分离，源码与测试按最终候选绑定，关键节点由独立 agent 审查后交总控整合。

| 切片 | 仓库 | 独立工区 | 施工卡 |
| --- | --- | --- | --- |
| P3-02B | company-wiki | C:/Temp/s6a/cw-wl | [洁净安装与 11 个公开入口](harness_lanes/p3-02b-cwp-install-verification.md) |
| P3-03B | StockWiki | C:/Temp/s6a/sw-bk | [备份与清单存储](harness_lanes/p3-03b-stockwiki-backup-storage.md) |

- StockWiki 身份、挂牌和指标 scope；Dashboard 的 M0–M9 业务与现用端口；IQS 的正式扫描、名单和恢复；filing-fetch 的各市场三表路径，继续沿原线处理。详见卡内具体保护路径。
- P3-03A 已验收并快进 StockWiki 本地 master。P3-05A 和 P3-06A 已验收并入各自远端主线。P3-07A 已通过真实接口复验、独审和七项正式 CI，远端 main 已到 7d70f63。四张独立 A 卡均已并线。P3-07 的其余入口、T3 和打包隔离继续。P3-05 已完成。P3-03 和 P3-06 的整卡继续按上表验收。

---

### Phase 3 增补：Phase 1 & Phase 2 全 12 模块深度审计发现与治本整改方案（2026-12-01）

> **审计基线与零误报声明**：本节基于对全部 12 仓 `phase_1_released` / `phase_2_published` / `failure_replay_released` / `latest`（含 Phase 3 在途工区 `rf-p304-pkg@f7bf8b62`、`qa-pq@174fa7c`、`qa-mp@97adda5`、`iq-si@c27da34`）及 `P1-00`（`company-wiki/tools/anti_trick_gate_spec/`）的只读取证（全仓 AST 扫描、基线松弛实测、CI/hooks 契约审计、测试目录/标记演变对比、19–24 组对抗凭据向量内存实测）。客观认可 Phase 1–2 确实废除了硬编码樱桃采摘测试清单、补齐了双平台 CI 与多数主入口日志，且 Phase 3 已修复若干历史问题（如 CWP `runtime_import_cycles()==()`、StockQA `qa-pq`/`qa-mp` 破 `AT-01` 并修尾栈/stderr、Dashboard 修幽灵 `correlation_id`/轮转/前端 4 文件透传、SID/IR/MC/RF-P304 收紧 `AT-11` 基线）；以下清单已严格剔除所有误报并区分 **Phase 3 已修** 与 **当前仍开放（STILL OPEN）** 缺陷。

#### 一、全 12 仓审计定量总表

| 模块 | 审计 SHA（`P1` / `P2` / `FR` / `Latest`） | `P1-00` 副本状态 | `AT-11` 基线松弛（`FR` → `Latest`） | 实测凭据泄露（向量） | CI 静态链缺口 | 测试外迁 / 排除风险 | 当前最高优先级开放缺陷 |
|---|---|---|---|---|---|---|---|
| **M01 `company-wiki`** | `f334cf33e` / `26c392edf` / `c070ea8f1` / `e9c3cb84d` | 最新（基线源） | `126 → 126`（P1 冻结未收紧） | `5 / 24` | `mypy` `follow_imports="skip"`；`source-system.yml` 单 Ubuntu 且漏 RF `src/` 与 `feedback_loop` | 排除 8 个非 `live` 标记（118 引用 / 43 文件）+ 157 行 `pytest.skip` | `triage_diagnostic` 吞自定义异常类/栈帧；多处丢日志 `bool`+`warn_on_stderr=False`；`scripts/`(112)与 3 console scripts 漏保 |
| **M02 `filing-fetch`** | `c72c3a129` / `19a031b35` / `7159e6806` / `3fd1dbd19` | **漂移**（旧 `static_scan`） | `15 → 15`（无 `AT-11==0` 断言） | **`9 / 24`**（最严重） | `mypy` 仅 2 文件（含 65L shim，40+ 新模块 0%）；`quality.yml` 钉旧 CWP SHA | 覆盖聚合正常；`offline_contract_matrix` 脱离静态扫描 | **`doRollover` 未捕 `PermissionError` 致 Win 读锁丢当前事件（P0）**；9 类凭据泄露；4 处多行静默吞错 |
| **M03 `earnings-transcripts`** | `b0d8394ea` / `8001a4152` / `f97108732` / `f4edcb854` | **严重漂移**（3 文件全旧，缺 Win8.3 修复） | `17 → 17`（**P3-08 已标完成仍未收紧！**） | `4 / 24` | `mypy` 仅 5/63 且 `--follow-imports=silent` | 函数体内动态 `pytest.skip` 逃避 `AT-12` | P3-08 关单仍留 17 槽松弛；`WorkerStderr._drain` 丢自定义异常类；`reader_cli` 静默 HTTP 日志；2 处入口漏日志 |
| **M04 `StockInfoDLSimple`** | `33377928b` / `65f587086` / `6c12c1cc6` / `f7b549312` | **漂移**（旧 `static_scan`） | `40 → 0`（P3-09 已清零） | `2 / 24` | `ruff` 仅语法级 `E9,...`；`mypy` 仅 3/85 | 单平台 `coverage`，无双平台聚合 Job | `company_wiki_adapter_cli:102-112` 静默吞错且会遮盖 `config_failure`；`feedback_publish:107` 漏 `sqlite3.Error`/`KeyError` |
| **M05 `revenue-forecast`** | `d147758bf` / `ac3b9a45c` / `7e0305696` / `732e871d2`（`f7bf8b62`） | **漂移**（旧 `static_scan`） | `3 → 0`（但 **`AT-01`/`AT-06` 100% 失明！**） | `4 / 19` | `mypy` 仅 4/184；`pre-push` 漏 `mypy`/`compileall`/门禁 | `not composition` 排除 31 项；`tools/`(67)+`e2e/`(10) 豁免含 8 处真 `AT-11` | **P1/P2/P3-04 全程 `AT-01`/`AT-06` 命名空间失明（漏 52 处延迟导入与真环）**；`tools/` 20+ CLI 无日志；3 处丢日志 `bool` |
| **M06 `revenue-forecast-audit`** | `e0e2b0feb` / `242de2777` / `0f2eaa761` / `7c37e5f0f` | **漂移**（旧 `static_scan`） | `4 → 4`（**P3-10 已标完成仍未收紧！**） | **`3 / 19`（P0 折行明文）** | 无远端幽灵 CI；`ruff` 仅 `E9`；`skills/` 0/159 `mypy`；`pre-push` 仅跑 `tests/contract` | `tools/`(15) 未纳扫描 | **`Authorization: Bearer/Basic\r\n\t<tok>` 第二行明文泄露（P0）**；`feedback_owner:85-93` 仍 stdout 打错误 JSON；`audit_adoption_replay` 零日志 |
| **M07 `StockWiki`** | `ec6297b09` / `c8ff3bc51` / `615dcc511` / `3e0c0f37f` | **漂移**（旧 `static_scan`） | `98 → 98`（无 `AT-11==0` 断言） | `2 / 19` | 无远端幽灵 CI + **零 `pre-push`**；零 `mypy`、零 `compileall`；`ruff` 漏 11 根 CLI | **28 个 `interop/test_c06_*.py`** 游离于 `roots:["tests"]` 外 | 4 处 `return ""/0` + 18 处多行静默吞错；`observe_cli` 默认 `machine_error=True` 压制 25/28 CLI 双失败告警；`remediation.py` 漏原 `{exc}` |
| **M08 `invest-quick-scan`** | `188113639` / `325c02d7e` / `788f8d0ec` / `7b44c3fcf`（`c27da34`） | 最新（仅 `static_scan` 同步） | `69 → 69`（无 `AT-11==0` 断言） | `3 / 19` | **零 `ruff`、零 `mypy`、零 `compileall`、零 `pre-push`** | **`owner_tests/`(13 文件 105 defs) + `owner_assets`(75–76) = 180 项测试脱离 CI！** | **55+/77 CLI 无日志（含 2/5 官方脚本）**；`runtime_feedback` 仍拒存任何脱敏摘要；40 处多行静默吞错；`feedback_owner` 打未脱敏 `ValueError` |
| **M09 `investment-dashboard`** | `d0f5f1331` / `69678ed3a` / `73c068796` / `c7a4fafe5` | **漂移**（旧 `static_scan`） | `8 → 8`（**P3-05 已标完成仍未收紧！**） | 漏裸 `Basic` + 单 token URL | **零 `ruff`、零 `mypy`、零 `compileall`** | 14 处标 `@pytest.mark.live` 且删 2 个回归文件 | **33/38 处 `adapters fail()` 仍缺 `cause=`（AP-10）**；`metrics_publish` 入口无日志；`uvicorn`/2 模块无轮转文件 Handler |
| **M10 `StockQAbyLLM`** | `75da35905` / `522969880` / `639b2446b` / `df1a38148`（`174fa7c`/`97adda5`） | **漂移**（旧 `static_scan`） | `106 → 106`（且 `AT-01` 基线曾上调 `1→2`） | 漏非 HTTP URL userinfo | **零 `ruff`、零 `compileall`**；`mypy` 漏 `main*.py`/`scripts/` | **24 个集成/单元测试文件迁至 `tests/composition/` 并从 `testpaths` 与策略剔除！** | **`logger.py:609` `propagate=False` + 4 模块裸 logger 黑洞**；**3 处 `subprocess.run` 丢弃 `stderr`**；19 处多行静默吞错；`async_llm_provider` 吞异常；`security-scan` 无日志 |
| **M11 `industry-research`** | `208d6a1b1` / `244bf4009` / `55071cd84` / `8a4fa7955` | **漂移**（旧 `static_scan`） | `14 → 0`（P3-11 已清零） | 漏裸 `Basic` + 短 `AIza` | `ruff` 仅 `E9`；`mypy` 仅 2/54（含 1 shim） | 正常，但 `native_feedback` 与业务层无 `logging` 桥 | **0/54 生产文件导入 `logging`**；`deepseek_client:115` 仍打印错误至 `stdout`；技能同步器仍缺 `config.yaml`/4 套路径/孤儿清理 |
| **M12 `MeetingConverter`** | `6955b49ad` / `f1d90c4f7` / `72a5feda7` / `0cb9861f3` | **漂移**（旧 `static_scan`） | `17 → 0`（P3-12 已清零） | **`5 大类全漏`（含全部 `api_key=/secret=`）** | **零 `ruff`（已配未跑）、零 `mypy`、零 `compileall`** | `test_ci_workflow_config.py` 重写丢弃 4 条护栏 | `transcribe_command` 无轮转文件且 `logger.info` 记致命错；`company_manager` 7 处打 `stdout` 返 `0`；5 大类凭据泄露；`feedback_runtime` 剥尽异常消息与非本仓栈帧 |

---

#### 二、八大系统性根因与治本方案（`RC-01` ~ `RC-08`）

本轮审计确认：上述 12 仓的几十处表面漏洞并非零散失误，而是由 **8 个共享基础设施与治理层的系统性根因** 驱动。严禁逐点打补丁（“头痛医头脚痛医脚”），必须先通过公共前置硬化卡 **`P3-00`** 从根子上修复门禁规范、合规套件与治理契约，再同步下发至全 12 仓收口：

| 根因编号 | 根因诊断（证据） | 治本架构方案（从根子上彻底阻断复发） |
|---|---|---|
| **`RC-01`<br>治理契约降级与验收回执缺失** | 提交 `848108154` 静默重写 `anti-trick-governance.md`，删除强制 `anti-trick-review-receipt/1` JSON 回执、8 条一票否决红线、3-strike 升级与 Step 0 蓝图硬门禁；全生态 **0/12 仓** 存在任何 `review_receipt.json`，P1-00 建设的 `anti_trick_gate_spec review` CLI 从未执行过一次。 | 1. 在 `anti-trick-governance.md` 恢复硬不变量（8 条一票否决 + Step 0 入口/蓝图签收 + 机器可验 `review_receipt.json`）；<br>2. 每次 Phase/卡验收必须由独立审查员产出绑定精确 `HEAD` SHA 的 `review_receipt.json`，由总控/CI 机械执行 `anti_trick_gate_spec review --revision <HEAD> --root .` 验证，缺回执或 SHA 不一致直接阻断合入。 |
| **`RC-02`<br>`P1-00` 10 仓副本漂移 + 单向不收紧棘轮（517 松弛槽位）** | 10/12 仓停留在旧版 `static_scan.py`（`75e1d0442b42`，依赖 Python 版本的 `ast.dump()`，仅 CWP/IQS 同步 `_shape_digest` `48d13179f082`）；ET 另漏同步 `evidence.py`（`d4cc7306`）与 `pytest_probe.py`（`58508f8f`）Win8.3 路径修复。12/12 仓在 P2/FR 从未收紧 `ratchet_baseline.json`，留 **517 个未锁 `AT-11` 槽位（总松弛 587）**，仅 3/12 仓代码内手写 `AT-11==[]`，截至 Phase 3 Latest 仍有 **8/12 仓** 留存 P1 陈旧基线（含已标完成的 ET/Dashboard/Audit）。`changed_inventory()` 只查删文件不查增文件，Phase 3 新增数百文件脱离保护。`AT-01` 按 SCC 串计数导致拆大环反增计数（StockQA `df1a3814` 22→13+6 被迫上调基线 `1→2` 仍绿灯）。 | 1. 在 `company-wiki/tools/anti_trick_gate_spec/` 引入带各文件 SHA-256 的 `spec_manifest.json` 与同步校核命令；12 仓 `test_anti_trick_gates.py` 必验 `spec_manifest.json` 版本一致，禁止静默漂移；<br>2. 升级 `scan` 增加 **`--no-slack`**（强制 `saved_count == actual_count` 且 `saved_files == actual_files`，消除任何松弛槽位与漏盘新增文件）、**`--zero-rule AT-11`**（Phase 2+ 强制清零）与 **跨提交 `base..HEAD` 基线单调非增门禁**（禁止静默抬高任何基线值）；<br>3. `AT-01` 度量由“SCC 个数”改为 **`(cycle_node_count, cycle_edge_count)`**（环内节点数与边数之和严格单调递减，拆分大环必降不升）。 |
| **`RC-03`<br>`static_scan.py` 五大 AST 盲区（Goodhart 指标博弈）** | ① **命名空间盲区**（`static_scan.py:64,75-81,156`）：目录含 `__init__.py` 但代码无前缀导入或 `package-dir={"": "scripts"}` 时 `candidates & self.modules == set()`，导致 **RF 在 P1/P2/P3-04 `f7bf8b62` 全程 `AT-01`/`AT-06` 100% 失明**（漏 52 延迟导入与真环）；<br>② **1 行吞错盲区**（`:310,379-389`）：漏 `return ""/0`、赋值 `x=None`、非空 dict/tuple 返回、**多行静默 `except Exception`（IQS 40 / StockQA 19 / StockWiki 18 / FF 4）**、窄异常 `except OSError: pass` 与 `asyncio.gather(..., return_exceptions=True)`；<br>③ **机器 stdout 盲区**（`:272-275`）：仅查 `ExceptHandler` 内部且只扫 `--machine-entry`（CWP 传 0、StockQA 1/15、RF 3/20、Audit `feedback_owner:92` 移出 `except` 块即逃逸）；<br>④ **日志反模式盲区**：不检 `propagate=False` 黑洞、`StreamHandler(sys.stdout)`、丢弃 `subprocess.run(capture_output=True).stderr`、缺 `exc_info` 的 `log.debug`、丢弃写日志 `bool` 返回值；<br>⑤ **窄范围豁免**：排除了活跃 `scripts/`/`tools/`/`e2e/`（实扫 RF `tools/`+`e2e/` 即抓 8 处真实 `AT-11`）。 | 升级 `static_scan.py` v2：<br>1. 解析 `pyproject.toml` `[tool.setuptools.package-dir]` 正确还原模块名，并在多文件包上强制 **`internal_import_edges > 0`** 自检（扫描器失明即报错，绝不静默报 0）；<br>2. CFG 级吞错检测：任何 `except (Exception|BaseException)` 若既未 `raise` 又未调用声明的日志/诊断原语（不限行数、不限返回值），或 `asyncio.gather(..., return_exceptions=True)` 未显式检查 `isinstance(..., BaseException)`，全部命中 `AT-11`；<br>3. 扩展 stdout 检查至所有机器入口模块级函数（不限 `ExceptHandler` 内）；<br>4. 新增 **`AT-13`**（检测 `propagate=False` + 裸 `getLogger(__name__)`、`StreamHandler(sys.stdout)`、丢弃 `completed.stderr`、丢弃已声明日志写入器返回值）与 **`AT-14`**（全仓 `__main__` 与 `[project.scripts]` 100% 入口盘点与统一 bootstrap 绑定）；<br>5. 默认覆盖全部非测试/非归档 `.py`（`src/` + 活跃 `scripts/` + `tools/` + `skills/`），豁免须逐文件登记与锁定上限。 |
| **`RC-04`<br>`AT-12` 自申报策略漏洞（测试外迁与标记膨胀）** | `s6-test-policy/1` 无条件信任各仓自报 `roots` 与 `markexpr`，被用来在保持“100% 覆盖”假象下剔除大量测试：StockQA 移出 **24 个核心测试文件** 至 `tests/composition/` 并剔除出 `testpaths`；IQS 迁出 **13 个文件（105 defs）** 至 `owner_tests/` + 排除 `owner_assets`（75–76）= **180 项脱离 CI**；CWP 排除 8 个非 `live` 标记（118 引用/43 文件）+ 157 行运行期 `pytest.skip`；StockWiki **28 个 `interop/test_c06_*.py`** 游离于 `roots:["tests"]` 外；RF 排除 31 项 `composition`；Dashboard 14 处标 `live` 并删 2 回归文件；SID 仅单平台 `coverage`；动态 `pytest.skip` 无告警。 | 升级 `AT-12 v2`：<br>1. 扫描全仓所有 `test_*.py`（含 `tests/composition`、`owner_tests`、`interop` 等），任何未被默认 CI 收集的目录/文件须在 `test_policy.json` 逐项登记明确理由与**不可膨胀上限**；<br>2. 严格限定允许排除的标记词表（标准仅 `live`/`manual_paid`，任何额外排除标记须登记上限并计入排除配额）；<br>3. 在批次全量中逐项对照该版应运行与实际运行的测试，退役或合并的旧用例按行为说明；<br>4. 全部双平台仓 CI 强制配置 Ubuntu + Windows 覆盖聚合 Job；运行期非白名单 `pytest.skip` 触发失败。 |
| **`RC-05`<br>CI 静态检查断链、“幽灵 CI”与弱 `pre-push`** | 4/12 仓（IQS/Dashboard/StockQA/MC）CI **零 `ruff`、零 `compileall`**（前 3 仓+MC 亦零 `mypy`，MC 配了 `[tool.ruff]` 却不跑）；StockWiki 零 `mypy`/零 `compileall` 且 `ruff` 漏 11 根 CLI；5/12 仓仅做语法级 `ruff --select E9` 或极少数文件 `mypy`（FF 2、IR 2、SID 3/85、RF 4/184、ET 5/63+silent、Audit `skills/` 0/159、CWP `skip`）；无远端仓（Audit/StockWiki）workflow 永不自动跑且 `pre-push` 缺失或仅跑 `tests/contract`；RF `pre-push` 漏 `mypy`/`compileall`/门禁；CWP `source-system.yml` 单 Ubuntu 且漏 RF `src/` 与 `feedback_loop`、钉旧 SHA。 | 1. 在 `P1-00 v2` 新增 **`ci_contract` 静态契约检查**（校验批次发布的 workflow 或无远端仓的本地发布入口）：必含全规则 `ruff` + `python -m compileall -q` + 全源码分层收紧 `mypy`（消除 `follow_imports="skip"`/`silent`）+ 独立 `anti_trick_gate_spec scan --strict --no-slack` + 双平台 `pytest_probe` 聚合；<br>2. 无远端仓（`Audit`、`StockWiki`）以本地批次质量脚本 + 发布回执作为硬门槛（不得再存在“幽灵 CI”）；<br>3. 立即修复 CWP `source-system.yml`（补 `windows-latest`、RF `src/`+`pyproject.toml`、`tools/feedback_loop/**`）并移除 CWP/FF workflow 钉死的旧 P0/P1 SHA。 |
| **`RC-06`<br>12 套手写脱敏与轮转器各自为政（12/12 泄露 + 轮转丢事件）** | 19–24 组对抗向量实测 **12/12 仓均发生凭据泄露**（FF 9/24、CWP 5/24、MC 5 大类、ET 4/24、RF 4/19、Audit 3/19 含 P0 折行 Bearer/Basic 第二行明文、IQS 3/19、SID 2/24、StockWiki 2/19、Dashboard/IR/StockQA 各 1–2 类）。轮转持久化各异：FF `ff_runtime_log.py:211` `doRollover()` 遇 Win 读锁直接**丢弃当前事件（P0）**；CWP 无差别吞全量 `OSError` 致永久错误下无限膨胀；StockQA/MC/IQS 缺 `os.fsync()`；Audit 锁超时仅 0.25s。 | 在 `P1-00 v2` 内置两套**零运行期依赖、纯测试态合规套件**，供 12 仓 `tests/contract/` 直接绑定本仓脱敏器与轮转器：<br>1. **`redaction_compliance_suite`（30+ 向量）**：强制覆盖 `Authorization: Bearer/Basic/Token/<raw>`、物理换行与 repr 转义折行、裸 `Bearer`/`Basic`、全协议 URL userinfo（`http/https/ws/wss/postgresql/redis/ftp/socks5` 与单 token `https://tok@host`）、`Cookie:`/`Set-Cookie:`、短/长前缀 `sk-`/`tvly-`/`gh[pousr]_`/`AIza`、键值 `api_key=/token=/secret=/password=`，要求 **0 泄露**；<br>2. **`rollover_durability_suite`**：强制实测 Windows 共享读锁下轮转不丢当前事件、仅对暂态锁错（WinError 5/32/33）重试/延迟轮转而对永久错报诊断、锁超时合理（≥2s）、写后 `os.fsync()` 落盘。 |
| **`RC-07`<br>双层日志割裂、入口漏保与错误链/stderr 断链（AP-10）** | 大量生产入口仍无日志（IQS 55+/77 含 2/5 官方脚本、RF `tools/` 20+、CWP 3 console scripts+`_paragraph_worker`+`codex_cli`、Dashboard `metrics_publish`、StockQA `security-scan`、ET 2 CLI+`reader_cli`、Audit `audit_adoption_replay`、FF `offline_contract_matrix`+`config_doctor`）；标准 `logging` 与 JSONL 割裂（StockQA `propagate=False`+4 模块黑洞、IR 0/54 导入 `logging`+`stdout` 打印、MC `transcribe_command` 无文件 Handler/`logger.info` 记致命错/`company_manager` 打 `stdout` 返 0、Dashboard `uvicorn` 无文件 Handler）；错误链/诊断大量丢弃（StockQA 3 处 `subprocess.run` 丢 `stderr`、`async_llm_provider` 吞异常；Dashboard **33/38 `fail()` 缺 `cause=`**；IQS 拒存脱敏摘要；CWP `triage_diagnostic` 扁平化第三方异常并丢 `__context__`/栈帧、多处丢日志 `bool`；ET `_BUILTIN_ERRORS` 丢自定义异常；RF/StockWiki `machine_stderr=True` 默认值压制普通入口双失败告警；Audit `feedback_owner` 打 stdout；MC 剥除全部非本仓栈帧与异常消息）。 | 建立全生态统一日志与错误传播架构规范（由 `AT-13`/`AT-14` 机械强制）：<br>1. **单一预导入 `cli_bootstrap`**：所有 `[project.scripts]` 与 `if __name__ == "__main__"` 统一经同一包装器捕获未处理异常、落轮转日志并保原退出码/协议；<br>2. **统一根包 `logging` ↔ 轮转 JSONL 桥**：以真实包名为根 logger 绑定轮转文件 Handler，禁止 `propagate=False` 黑洞与裸 `lastResort`；禁止以 `logger.info` 记录失败或向 `stdout` 打印业务/系统错误；<br>3. **日志器自负双失败告警**：写入器内部在所有目的地失败时自行决定 stderr 告警，绝不依赖调用方检查 `bool` 返回值；`machine_stderr=True` 仅在确实成功输出合法机器 JSON 载荷时才抑制人类告警；<br>4. **无损脱敏错误链 + 统一子进程传输**：异常记录保留真实异常类名、脱敏摘要、`__cause__`/`__context__` 关系与含第三方边界的尾栈；所有 `subprocess.run` 经统一有界辅助器记录脱敏 `stderr`；Dashboard 强制用 `fail_from(..., cause=exc)` 替换无因 `fail()`。 |
| **`RC-08`<br>B-04 真实子进程与 Win 原生语义验证缺口** | 10+/12 仓缺 Windows 原生“进程树新增可见控制台窗口数 == 0”自动断言；CWP 缺双 OS 进程并发轮转且 B-04(a) 用临时脚本代替真实 CLI+HTTP；StockWiki 用线程替代双进程；ET 缺 `#`/`%`/260+ 长路径；RF/Audit B-04 缺 `ThreadingHTTPServer`；IQS 双只读靠进程内 `monkeypatch`；MC 重写丢失 4 条 CI 护栏测试。 | 在 `P1-00 v2` `fixtures.py` 沉淀标准化物理夹具：`assert_no_new_console_windows`（Win32 `EnumWindows` / 子系统探测）、`run_multiprocess_rotation_race`（真实双 OS 进程并发轮转）、`run_dual_readonly_fault`（真实子进程双只读目录退出码+告警校验）、`LocalLoopbackStub`（`127.0.0.1:0`），作为 Phase 3/5 硬验收夹具。 |

---

#### 三、逐模块审计问题清单与对应根治动作（M01 ~ M12）

- **M01 `company-wiki`（`P3-02` 在途 → 并入 `P3-R02` 整卡收口）**
  - **Phase 3 已修**：`src/company_wiki` 已达成 `runtime_import_cycles() == ()`。
  - **STILL OPEN 缺陷**：
    1. `ratchet_baseline.json` 仍锁死 P1 时的 `AT-11=126` 松弛槽位（虽 `test_anti_trick_gates.py` 另断言 `AT-11==[]`，但基线未收紧且未覆盖 Phase 3 新增 107 文件；`scripts/` 112 文件未纳边界扫描，`tools/feedback_loop` 豁免 `AT-01..10`；`--machine-entry` 传 `0` 个）（`RC-02`/`RC-03`）。
    2. CI 排除 **8 个非 `live` 标记**（118 引用 / 43 文件，`real_data` 35→72、`owner_local_checkout` 0→33，掩盖 28 个浏览器与 4 个 F4 运行时测试）+ 157 行 `pytest.skip`；`mypy` 保留 `follow_imports="skip"`；`source-system.yml` 仅 Ubuntu、sparse-checkout 漏 RF `src/`/`pyproject.toml`、`paths:` 漏 `tools/feedback_loop/**`；`ci.yml` 钉死旧 `filing-fetch@82c74946`（`RC-04`/`RC-05`）。
    3. `diagnostic_redaction.py:161-170` 实测 **5/24 向量泄露**（裸 `Basic`、折行裸 `Basic`、10 字符 `sk-`、`gho_`、`Cookie:`）；`diagnostic_logging.py:35-44` 无差别 `except OSError: pass` 吞永久 I/O 错误（`RC-06`）。
    4. `triage_diagnostic.py:43-49,66-81` 将第三方异常一律扁平为 `"OwnerException"` 并丢失 `__context__` 关系与栈帧；`narrative_read_command.py:102`、`runtime_feedback.py:307`、`supervisor.py:265,304,325`、`worker_process.py:150,177` 丢弃日志写函数 `bool` 返回值且 `warn_on_stderr=False`（静默丢日志）；`_paragraph_worker.py:84`（含 `sys.path.insert`）、`tools/feedback_loop/codex_cli.py:67-79` 及 3 个 console scripts（`source_contract.cli`/`announcement_cli`/`identity_cli`）未走 `app/cli.py` 预导入日志包装（`RC-07`）。
    5. B-04 缺真实双 OS 进程并发轮转与 Win32 无弹窗测试，B-04(a) 用临时脚本代替真实 CLI+HTTP（`RC-08`）。
  - **根治动作**：作为 `P3-00` 源头先发布 `P1-00 v2` 与新治理规范；收紧基线至 `--no-slack` & `AT-11=0`；补齐 5 类漏脱敏并区分暂态/永久轮转错；修复 `triage_diagnostic` 保留真实异常类/链/尾栈、由写入器自负双失败告警并把全部入口纳入 `cli_bootstrap`；按层收紧 `mypy` 并修复 `source-system.yml` 与排除标记上限。

- **M02 `filing-fetch`（`P3-07` 在途 → 并入 `P3-R07` 整卡收口）**
  - **STILL OPEN 缺陷**：
    1. `anti_trick_gate_spec/static_scan.py` 漂移为旧版；`ratchet_baseline.json` 留 `AT-11=15` 松弛且无 `AT-11==0` 断言；`mypy` 仅查 2 文件（含 65L shim，40+ 新 `scripts/filing_fetch/` 模块 0% 覆盖）；`quality.yml` 钉死旧 CWP SHA `1a62edf1d0`（`RC-02`/`RC-05`）。
    2. **P0 轮转丢事件**：`ff_runtime_log.py:211` `doRollover()` 直接调 `os.replace()` 未捕获 `PermissionError`，Windows 读锁下**直接丢弃当前日志事件**；`ff_runtime_log.py:23-32` 实测 **9/24 向量泄露**（裸 `Bearer`/`Basic` 及折行、`Authorization: Token`/`<raw>`、`token=`、`secret=`、`Cookie:`）（`RC-06`）。
    3. 4 处多行/变体静默吞错逃过旧扫描（`short_filing.py:129` `observation = None`、`complete.py:51`、`transcript_companion.py:143,165`）；`--machine-entry` 漏 `ff_job_feedback.py`/`ff_scheduled_windows.py`/`short_filing.py`；`tools/offline_contract_matrix/`（24 文件，含未脱敏 `{exc}` 与裸 `except Exception: pass`）及 `tools/config_doctor.py` 游离于扫描与日志之外（`RC-03`/`RC-07`）。
  - **根治动作**：同步 `P1-00 v2` + `--no-slack`；立即修复 `ff_runtime_log.py` 轮转 `PermissionError` 保护并过 30+ 脱敏合规套件；清零 4 处静默吞错与 `tools/` 未保护入口；扩满 `mypy` 至 `scripts/filing_fetch/` 全包并移除钉死旧 CWP SHA。

- **M03 `earnings-transcripts`（`P3-08` 曾标完成 → 必补返工卡 `P3-R08`）**
  - **STILL OPEN 缺陷**：
    1. `quality/anti_trick_gate_spec/` **3 个文件全部漂移**（`static_scan.py`、`evidence.py`、`pytest_probe.py` 均漏同步，含 Win8.3 路径修复）；`P3-08` 关单后 `ratchet_baseline.json` 仍留 `AT-11=17` 松弛（无 `AT-11==0` 断言，未纳入 Phase 3 新增 40 文件）（`RC-02`）。
    2. `mypy` 仅扫 5/63 文件且加 `--follow-imports=silent`；`test_transcript_audit.py:263` 函数体内动态 `pytest.skip` 逃逸 `AT-12`（`RC-04`/`RC-05`）。
    3. `runtime_scope.py:21-41` 实测 **4/24 向量泄露**（raw/Token `Authorization:`、`wss://` userinfo、`gho_`）（`RC-06`）。
    4. `retrieval_diagnostics.py:138-156` `WorkerStderr._drain` 仍用 `_BUILTIN_ERRORS.get` 丢弃自定义/第三方异常类；`reader_cli.py:82-83` 仍用 `pass` 静默全部 HTTP 访问日志；`tools/feedback_issue_cards.py:263-283` 与 `eval_translation.py:main()` 缺轮转日志；B-04 缺 `#`/`%`/260+ 长路径与 Win 无弹窗测试（`RC-07`/`RC-08`）。
  - **根治动作**：全量同步 `P1-00 v2` 并跑 `--no-slack` 清零 17 槽松弛；通过 30+ 脱敏合规套件；移除 `_BUILTIN_ERRORS` 限制保留完整异常类与链；补齐 3 个入口日志与 HTTP 访问日志；扩 `mypy`（删 `--follow-imports=silent`）并补 B-04 长路径/特殊字符/无弹窗测试。

- **M04 `StockInfoDLSimple`（`P3-09` 曾标完成 → 必补返工卡 `P3-R09`）**
  - **Phase 3 已修**：`AT-11` 基线已清零（`40→0`）；经核实 `logger.py:275` `propagate=False` 仅限于 `machine_logging()` 并在 `finally` 恢复（非活跃黑洞），`company_wiki_adapter_cli.py:121` 的 `config_failure` 会在 `:210` 重抛。
  - **STILL OPEN 缺陷**：
    1. `static_scan.py` 副本漂移；`ruff` 仅跑语法级 `E9,...`、`mypy` 仅扫 3/85 文件；`run_offline_ci.py:71` 仅跑单平台 `coverage`，缺 Ubuntu+Windows 覆盖聚合 Job（`RC-02`/`RC-04`/`RC-05`）。
    2. `logger.py:31-33` 实测 **2/24 向量泄露**（`wss://` userinfo、`gho_`）；logger 名称 `"stock_downloader"` 与包名 `"stockinfo_dl"` 解耦且 `logger.py:190` `propagate=console` 存在根 logger 重复输出风险（`RC-06`/`RC-07`）。
    3. `company_wiki_adapter_cli.py:102-112` 存在静默 `except (OSError, ValueError, TypeError): pass` 且 `:119-123` 若载荷先解析失败会遮盖 `config_failure`；`feedback_publish.py:107` 窄异常捕获漏 `sqlite3.Error`/`KeyError`；`mapping.py:232` `log.debug` 缺 `exc_info`（`RC-03`/`RC-07`）。
  - **根治动作**：同步 `P1-00 v2`；升级全规则 `ruff` + 全包 `mypy` + 双平台覆盖聚合 Job；过 30+ 脱敏套件并统一包名根 logger；清零 `company_wiki_adapter_cli` 静默吞错与异常遮盖、拓宽 `feedback_publish` 错误捕获并补全 `exc_info`。

- **M05 `revenue-forecast`（`P3-04` 曾标完成 → 必补高优返工卡 `P3-R04`）**
  - **Phase 3 已修**：`AT-11` 基线在 `P3-04` 清零（`3→0`）。
  - **STILL OPEN 缺陷（含 P0 扫描盲区）**：
    1. **P0 门禁全盲**：因 `scripts/__init__.py` 存在而代码采用无前缀导入（P3-04 `f7bf8b62` 用 `package-dir={"": "scripts"}` 后 `from rf_forecast...` 同样无法匹配 `scripts.rf_forecast...`），导致 **`AT-01` 与 `AT-06` 在 P1、P2 及 P3-04 全程 100% 失明（0 内部边）**，漏报 **52 处真实延迟导入与运行期环**（`RC-02`/`RC-03`）。
    2. `static_scan.py` 副本漂移；`tools/`(67) 与 `e2e/`(10) 豁免扫描（实扫即抓 **8 处真实 `AT-11`**）；`--machine-entry` 仅传 3/20；`not composition` 排除 31 项测试；`mypy` 仅扫 4/184 文件；`.githooks/pre-push` 漏 `mypy`、`compileall` 与 `test_anti_trick_gates.py`（`RC-02`~`RC-05`）。
    3. `rf_local_diagnostics.py:72-83` 实测 **4/19 向量泄露**（repr 转义 `\r\n\t` 折行、`postgresql://`/`ftp://` userinfo、7 字符 `sk-`）（`RC-06`）。
    4. `tools/` 20+ 生产 CLI（含 `sync_installations.py`/`monthly_broker_runner.py`/`drift_patrol.py`/`mutation_patrol.py`）无日志；`filing_fetch_client.py:302`、`rf_cli_feedback.py:151`、`rf_feedback_outbox.py:236` 丢弃 `record_local_error` `bool` 返回值且缺 `code_version`/`input_ref`；`observe_startup:218` 硬编码 `machine_stderr=True` 静默普通文本入口双失败告警；B-04 缺 `ThreadingHTTPServer` 与 Win 无弹窗断言（`RC-07`/`RC-08`）。
  - **根治动作**：先升级 `P1-00 v2` 修复 `package-dir` 导入图解析并强制 `internal_edges > 0`，立即重新扫描 `f7bf8b62` 真实暴露并架构清零全部环与 52 处延迟导入；把 `tools/` 纳入扫描与统一 `cli_bootstrap`；过 30+ 脱敏套件；补齐 `mypy`/批次发布 CI 及 B-04 HTTP/无弹窗验证。

- **M06 `revenue-forecast-audit`（`P3-10` 曾标完成 → 必补高优返工卡 `P3-R10`）**
  - **STILL OPEN 缺陷（含 P0 明文凭据泄露）**：
    1. **P0 凭据泄露**：`rf_audit/core/redaction.py:15-16` 实测 **3/19 向量严重泄露**——`Authorization: Bearer\r\n\t<tok>` 与 `Authorization: Basic\r\n  <tok>` **在第二行明文泄露完整 token**（裸折行 `Bearer` 同漏）；`diagnostics.py:37` 锁超时仅 0.25s（`RC-06`）。
    2. `static_scan.py` 副本漂移；`P3-10` 标完成后 `ratchet_baseline.json` 仍留 `AT-11=4` 松弛且未覆盖新增 120 文件、`tools/`(15) 未纳扫描；**无远端仓幽灵 CI**（`.github/workflows/ci.yml` 永不触发），而 `.githooks/pre-push` 仅跑 `pytest -q tests/contract -m "not e2e_offline"`（跳过 ruff/mypy/compileall/unit/E2E）；CI `ruff` 仅 `E9`、`skills/` 0/159 跑 `mypy`（`RC-02`/`RC-05`）。
    3. `feedback_owner.py:85-93` 仍向 `stdout` 打印错误 JSON 且无脱敏原因（把 `print()` 放在 `except` 块外规避旧 `AT-11`）；`audit_run.py:206,215` 压制 5 个动作告警；已列在 `MACHINE_ENTRIES` 中的 `tools/audit_adoption_replay.py` 零日志；B-04 缺 `ThreadingHTTPServer` 与 Win 无弹窗断言（`RC-03`/`RC-07`/`RC-08`）。
  - **根治动作**：立刻修复 `redaction.py` 折行正则并通过 30+ 脱敏合规套件、提升锁超时；同步 `P1-00 v2` + `--no-slack` 收紧基线；建本地批次发布入口 并扩全规则 `ruff` + `skills/` `mypy`；修复 `feedback_owner` 退出 stdout 错误输出与 `audit_run`/`audit_adoption_replay` 日志断链。

- **M07 `StockWiki`（`P3-03` 在途 → 并入 `P3-R03` 整卡收口）**
  - **STILL OPEN 缺陷**：
    1. `static_scan.py` 副本漂移；`ratchet_baseline.json` 留 `AT-11=98` 松弛且无 `AT-11==0` 断言，未覆盖 Phase 3 新增 58 文件（`RC-02`）。
    2. **28 个 `interop/test_c06_*.py`** 位于 `test_policy.json` `roots:["tests"]` 外；无远端仓幽灵 CI + **零 `.githooks/pre-push`** + **零 `mypy`、零 `compileall`**、`ruff` 仅 `F/I/W` 且漏 11 个根 `dashboard_*_cli.py`（`RC-04`/`RC-05`）。
    3. `research_feedback.py:116` 实测 **2/19 向量泄露**（非 HTTP URL userinfo）（`RC-06`）。
    4. 4 处 `return ""`/`return 0` + **18 处多行静默吞错**逃过旧扫描；`observe_cli` 默认 `machine_error=True` 静默 25/28 CLI 的双失败告警；`remediation.py:98,103,197` 泄露未脱敏 `{exc}`；`ui.py:54` 跨模块导 4 个私有 helper；B-04 轮转测试用进程内 `ThreadPoolExecutor(2)` 代替真实双 OS 进程（`RC-03`/`RC-07`/`RC-08`）。
  - **根治动作**：同步 `P1-00 v2` + `--no-slack` 清零 98 槽与 22 处静默吞错；将 28 个 C06 测试纳入 `AT-12 v2` 资产盘点；补齐本地批次发布检查（全规则 `ruff` + `compileall` + `mypy`）；过 30+ 脱敏套件；修正 `observe_cli` 默认行为、`remediation.py` 脱敏与真双进程 B-04。

- **M08 `invest-quick-scan`（`P3-06` 在途 → 并入 `P3-R06` 整卡收口）**
  - **STILL OPEN 缺陷（全生态测试排除与入口漏记最严重）**：
    1. **180 项测试脱离 CI**：提交 `ec4bb0a` 将 **13 个原生 E2E/引擎测试文件（105 defs）** 移出 `tests/` 至不被收集的 `owner_tests/`，另将 **75–76 项** 标 `@pytest.mark.owner_assets` 由 `ci_test_policy.json` 排除（`RC-04`）。
    2. **55+/77 生产 CLI 无日志**：P2 仅改 18/77（其中 10 个只换 `RuntimeArgumentParser`），连 **2/5 官方 `[project.scripts]`（`iqs-query`、`iqs-temporal-assess`）** 均无日志；`open_dashboard.py:165-186,232-238` 仍在日志包装之外；`feedback_owner.py:405-418` 运行错零本地日志且将**未脱敏 `str(error)`**（`ValueError`）直接输出到 stdout；`runtime_feedback.py:170-196` **仍拒绝记录任何脱敏诊断消息**（直接违反 Phase 2 蓝图）（`RC-07`）。
    3. `ratchet_baseline.json` 留 `AT-11=69` 松弛无归零断言；**40 处多行静默 `except Exception`** 逃过旧扫描；CI **零 `ruff`、零 `mypy`、零 `compileall`、零 `.githooks/pre-push`**（`RC-02`/`RC-03`/`RC-05`）。
    4. `process_logs.py:67-109` 实测 **3/19 向量泄露**（裸折行 `Bearer`、非 HTTP userinfo）；`runtime_log.py:62` 缺 `os.fsync()`；双只读告警仅靠进程内 `monkeypatch`（`RC-06`/`RC-08`）。
  - **根治动作**：结合 `P3-06` 打包重构把全部 77 入口统一收敛至单一 `cli_bootstrap`（由 `AT-14` 验证 100% 绑定）；开放 `runtime_feedback` 脱敏摘要并修复 `feedback_owner` stdout 泄露；收回或显式受控纳管 `owner_tests/` 与 `owner_assets`；补齐 CI `ruff`+`compileall`+`mypy`+`pre-push`；清零 40 处静默吞错与 69 槽松弛；补 `os.fsync`、30+ 脱敏套件与真子进程双只读 B-04。

- **M09 `investment-dashboard`（`P3-05` 曾标完成 → 必补返工卡 `P3-R05`）**
  - **Phase 3 已修**：幽灵 `correlation_id`、`_RuntimeLog` 锁与轮转、`cwp_stream.py` `child_result()`、前端 4 文件 `correlationId` 透传均已落地。经核实 `request_feedback.py:536-539` 已调 `_warn_delivery`（非静默吞错）。
  - **STILL OPEN 缺陷**：
    1. **典型 AP-10 试点残留**：仅 `cwp_stream.py` 给 `fail()` 补了 `cause=`，其余 **13 个 adapter 文件共 33/38 处 `fail()` 仍缺失 `cause=`**；`request_feedback.py:383-384` `_log_outcome` 丢弃 `bool` 返回值；`feedback_owner.py:265-266` 静默吞 `(ValueError, RecursionError)`；`backend/dashboard/metrics_publish.py:80-107` 与 `scripts/generate_contract.py` 无轮转日志；`uvicorn` 及 `cwp_stream.py:39`/`job_references.py:21` 标准 logger 无轮转文件 Handler（`RC-07`）。
    2. `static_scan.py` 副本漂移；`P3-05` 关单后 `ratchet_baseline.json` 仍留 `AT-11=8` 松弛；CI **零 `ruff`、零 `mypy`、零 `compileall`**；P1/P2 将 **14 处测试标 `@pytest.mark.live`** 并删除 2 个回归文件（`test_quickscan_history_links.py`、`test_combined_bounds.py` in `f429a849`）（`RC-02`/`RC-04`/`RC-05`）。
    3. 脱敏漏裸 `Basic <b64>` 与单 token URL userinfo（`RC-06`）。
  - **根治动作**：同步 `P1-00 v2` + `--no-slack` 收紧基线；用强制参数 `fail_from(..., cause=exc)` 一次性替换全部 33 处无因 `fail()`；补齐 `metrics_publish`/`uvicorn` 轮转日志桥；补齐 CI `ruff`+`compileall`+`mypy`；过 30+ 脱敏套件；核查恢复被删 2 回归测试并受控登记 `live` 配额。

- **M10 `StockQAbyLLM`（`P3-01` 在途 → 并入 `P3-R01` 整卡收口）**
  - **Phase 3 已修**：`qa-pq@174fa7c` 与 `qa-mp@97adda5` 已破 `AT-01` 归零，修复 `logger.py` 尾段截断、stderr 控制台流及坏 checkpoint 恢复。
  - **STILL OPEN 缺陷（多处 P0/P1 日志断链与测试外迁）**：
    1. **标准 `logging` 黑洞**：`logger.py:609` 仍设 `propagate = False`，而 **4 个生产模块**（`quick_scan_owner_research.py:40`、`quick_scan_work_decision_authority.py:28`、`quick_scan_owner_budget_permissions.py:34`、`config_provider.py:75`）仍使用裸 `logging.getLogger(__name__)` 掉入黑洞或未脱敏 `lastResort`；`execution_feedback.py:19` 使用相对 CWD 的 `Path("logs")`；`logger.py:561` 缺 `os.fsync()`（`RC-06`/`RC-07`）。
    2. **3 处 `subprocess.run` 全部丢弃 `completed.stderr`**（`quick_scan_owner_refresh.py:175-198`、`quick_scan_refresh_consent.py:136-149`、`quick_scan_subject_owner.py:53-76`）；`async_llm_provider.py:520-535` `asyncio.gather(..., return_exceptions=True)` 吞异常返 `[]`；`llm_runner.py:2666-2682`（→ `qa-mp:company_recovery_evidence.py:130-143`）省略 `logger`/`references`/`run_id`/`attempt_id`；**19 处多行静默 `except Exception`**；已注册 `[project.scripts]` `security-scan`（`scripts/security_scan.py`）无日志（`RC-03`/`RC-07`）。
    3. **24 个核心集成/单元测试文件被迁出 CI**：移入 `tests/composition/`（含 `test_owner_continuation_v15.py`、`test_owner_exposure_real_migration.py`、`test_saved_research_publication.py`、`test_ready_checkpoint_freshness.py` 等）并从 `testpaths` 与 `test_policy.json` 剔除（`RC-04`）。
    4. `static_scan.py` 副本漂移；`ratchet_baseline.json` 仍留 `AT-11=106` 松弛（无 `AT-11==0` 断言），`df1a3814` 曾手动将 `AT-01` 基线从 `1→2` 仍绿灯；`--machine-entry` 仅传 1/15；CI **零 `ruff`、零 `compileall`**、`mypy` 漏 `main.py`/`main_with_llm.py`/`scripts/`；`execution_feedback.py:56` 漏非 HTTP URL userinfo（`RC-02`/`RC-05`/`RC-06`）。
  - **根治动作**：同步 `P1-00 v2` + `--no-slack` 清零 106 槽与 19 处静默吞错；撤销 `propagate=False` 建统一根包 logger 桥、改绝对路径+`os.fsync`、统一有界 subprocess 传输记录脱敏 `stderr`、修 `async_llm_provider` 与 `company_recovery_evidence` 上下文、纳管 `security-scan`；将 24 个 `tests/composition/` 文件重新纳回 CI（或受控拆分注册并记录应执行的范围）；补全 CI `ruff`+`compileall`+全包 `mypy` 及 30+ 脱敏套件。

- **M11 `industry-research`（`P3-11` 曾标完成 → 必补返工卡 `P3-R11`）**
  - **Phase 3 已修**：`AT-11` 基线已清零（`14→0`）；经核实 `native_feedback.py:489/296` 已有 `_warn_delivery`（非静默吞错）。
  - **STILL OPEN 缺陷**：
    1. **0/54 生产文件导入 `logging`**（完全缺失标准库日志层）；`deepseek_client.py:115` 仍打印错误至 `stdout`（另 `operations.py` 有 12 处 stdout 打印）；技能安装器 `installer/sync.py` 仍缺 `config.yaml`/`checklist.md`/`templates/`、4 套目标目录同步与孤儿检测（`RC-07`）。
    2. `static_scan.py` 副本漂移；CI `ruff` 仅语法级 `E9`、`mypy` 仅扫 2/54 文件（含 1 个 shim）；脱敏漏裸 `Basic <b64>` 与短于 12 字符后缀的 `AIza`（`RC-02`/`RC-05`/`RC-06`）。
  - **根治动作**：同步 `P1-00 v2`；建立全包 `logging` ↔ 轮转 JSONL 桥，清除 `deepseek_client`/`operations` 错误写 `stdout`；过 30+ 脱敏套件；补全全规则 `ruff` + 全包 `mypy`（并把技能安装器 4 套路径+孤儿检测并入 `P3-R11`/`P4` 前移验证）。

- **M12 `MeetingConverter`（`P3-12` 曾标完成 → 必补高优返工卡 `P3-R12`）**
  - **Phase 3 已修**：`AT-11` 基线已清零（`17→0`）。
  - **STILL OPEN 缺陷（脱敏与日志重灾区）**：
    1. **5 大类凭据全漏**：`feedback_runtime.py:26-35` 漏裸 `Bearer`/`Basic`、**全部 `api_key=`/`password=`/`secret=`/`access_token=`**、6–11 字符短 key、`gho_/ghu_/ghs_/ghr_`、单 token `https://tok@host`；`diagnostic_storage.py:73` 缺 `os.fsync()`（`RC-06`）。
    2. **日志断链与 stdout/exit-0 污染**：`transcribe_command.py:114-116` 标准 `logging` 无轮转文件 Handler（仅 stderr），`:167,183,190,210` 用 `logger.info` 记致命错误，`:123` 及 `compare_engines.py:36,54,103` 与 `company_manager.py`（7 处！）将错误打印至 `stdout` 且 `company_manager` 返回退出码 `0`；`feedback_runtime.py:116-130` 剥除全部第三方/stdlib 栈帧及全部异常消息；库模式每次调用新建 `_Journal` 引发 stderr 刷屏且共享全局 `_PROCESS_RUN_ID`（`RC-07`）。
    3. `static_scan.py` 副本漂移；CI **零 `ruff`（`pyproject.toml` 已配 `[tool.ruff]` 却未执行）、零 `mypy`、零 `compileall`**；P1 重写 `test_ci_workflow_config.py` 时丢弃 4 条原有 CI 护栏（含全分支 push 触发检查）（`RC-02`/`RC-05`/`RC-08`）。
  - **根治动作**：同步 `P1-00 v2`；重写脱敏规则通过 30+ 向量套件并补 `os.fsync()`；给 `transcribe_command` 接通轮转文件日志桥、改 `logger.error(..., exc_info=True)`、清除 `company_manager`/`compare_engines` 的 stdout 错误与误返 `0`、修复 `feedback_runtime` 保留脱敏异常消息与边界尾栈、隔离库模式 per-call context；在 CI 启用全规则 `ruff`+`compileall`+`mypy` 并恢复 4 条 CI 护栏测试。

---

#### 四、Phase 3 公共前置硬化与返工收口编排及退出补充硬门禁

> **直接派发给实施与独立审查模型的权威规格与施工卡**：
> - **开发态门禁与审计权威规格书**（含 `P1-00 v2` 全部 JSON schema、AST/CFG 规则、`AT-12 v2`、`ci-contract`、32 条对抗脱敏向量 + 4 反误伤正例、R01–R05 轮转韧性场景、Win32 零弹窗夹具及 12 条独立审查一票否决红线 `IR-01..IR-12`）：[p3-remediation-spec.md](p3-remediation-spec.md)
> - **全 12 仓运行时业务门禁审计与去除／放松权威方案**（100% 源码只读核实 **187 条活跃运行时门禁 → 71 彻底去除 `REMOVE` / 70 大幅放松 `RELAX` / 46 强理由保留 `KEEP`** + 52 处已核实良性免误报，已全部拆解合入下表 `P3-R01..P3-R12`）：[p3-runtime-gate-relaxation.md](p3-runtime-gate-relaxation.md)

| 执行波次 | 卡号 | 目标仓库 | 派发定位 | 直接派发施工与验收卡 |
|---|---|---|---|---|
| **Step A（公共前置，必先完成）** | **`P3-00`** | `company-wiki` | 升级 `anti_trick_gate_spec` v2.0.0、32 向量脱敏套件、R01–R05 轮转套件、Win32 夹具与恢复治理红线 | [p3-00-anti-trick-gate-v2.md](harness_lanes/p3-00-anti-trick-gate-v2.md) |
| **Step B（在途 5 仓合并收口）** | **`P3-R01`** | `StockQAbyLLM` | 并入 `P3-01` 整卡：清 `propagate=False` 黑洞、3 处丢 stderr、19 处吞错、24 测试回归 CI | [p3-r01-stockqa-remediation.md](harness_lanes/p3-r01-stockqa-remediation.md) |
| **Step B（在途 5 仓合并收口）** | **`P3-R02`** | `company-wiki` | 并入 `P3-02` 整卡：清 126 松弛、修 `triage_diagnostic`/静默丢日志、去 `mypy skip` 与修 `source-system.yml` | [p3-r02-cwp-remediation.md](harness_lanes/p3-r02-cwp-remediation.md) |
| **Step B（在途 5 仓合并收口）** | **`P3-R03`** | `StockWiki` | 并入 `P3-03` 整卡：清 98 松弛/22 吞错、纳管 28 C06 测试、建无远端本地等价门禁与真双进程 B-04 | [p3-r03-stockwiki-remediation.md](harness_lanes/p3-r03-stockwiki-remediation.md) |
| **Step B（在途 5 仓合并收口）** | **`P3-R06`** | `invest-quick-scan` | 并入 `P3-06` 整卡：统一 `cli_bootstrap` 收口 55+ CLI、开放脱敏摘要、收回/纳管 180 脱离测试 | [p3-r06-iqs-remediation.md](harness_lanes/p3-r06-iqs-remediation.md) |
| **Step B（在途 5 仓合并收口）** | **`P3-R07`** | `filing-fetch` | 并入 `P3-07` 整卡：修 P0 `doRollover` 读锁丢事件 + 9/24 凭据泄露、清 15 松弛与扩全包 `mypy` | [p3-r07-ff-remediation.md](harness_lanes/p3-r07-ff-remediation.md) |
| **Step C-1（第一梯队 P0 返工）** | **`P3-R04`** | `revenue-forecast` | 解除 `AT-01`/`AT-06` 100% 失明并真拆环/清 52 延迟导入、纳管 `tools/` 20+ CLI 与补全 `pre-push` | [p3-r04-rf-remediation.md](harness_lanes/p3-r04-rf-remediation.md) |
| **Step C-1（第一梯队 P0 返工）** | **`P3-R10`** | `revenue-forecast-audit` | 根治 P0 折行 Bearer/Basic 第二行明文泄露、修 `feedback_owner` stdout 污染、建无远端本地等价门禁 | [p3-r10-audit-remediation.md](harness_lanes/p3-r10-audit-remediation.md) |
| **Step C-1（第一梯队 P0 返工）** | **`P3-R12`** | `MeetingConverter` | 根治 5 大类凭据泄露、`company_manager` stdout/exit-0、启用 `ruff`/`mypy`/`compileall` 与恢复 4 护栏 | [p3-r12-mc-remediation.md](harness_lanes/p3-r12-mc-remediation.md) |
| **Step C-2（第二梯队返工）** | **`P3-R05`** | `investment-dashboard` | `fail_from(..., cause=exc)` 一次性补齐 33/38 处 adapter、清 8 松弛、补全 CI 静态链 | [p3-r05-dashboard-remediation.md](harness_lanes/p3-r05-dashboard-remediation.md) |
| **Step C-2（第二梯队返工）** | **`P3-R08`** | `earnings-transcripts` | 终结 3 文件全漂移与 17 槽松弛、去 `_BUILTIN_ERRORS` 限制、消动态 `pytest.skip` 与补长路径 B-04 | [p3-r08-et-remediation.md](harness_lanes/p3-r08-et-remediation.md) |
| **Step C-2（第二梯队返工）** | **`P3-R11`** | `industry-research` | 建全包 `logging` 轮转桥、清 `deepseek_client` stdout 错误、补全 `ruff`/54 模块 `mypy` 与 4 套技能同步 | [p3-r11-ir-remediation.md](harness_lanes/p3-r11-ir-remediation.md) |
| **Step C-2（第二梯队返工）** | **`P3-R09`** | `StockInfoDLSimple` | 升级全规则 `ruff`/全包 `mypy`/双平台 `coverage` 聚合、修 `company_wiki_adapter_cli` 静默吞错与遮盖 | [p3-r09-sid-remediation.md](harness_lanes/p3-r09-sid-remediation.md) |

1. **执行顺序（先治共性根子，绝不分散打补丁）**：
   - **Step A — 公共前置卡 [`P3-00`](harness_lanes/p3-00-anti-trick-gate-v2.md)（Owner：`company-wiki`）**：在 `tools/anti_trick_gate_spec/` 一次性交付 `P1-00 v2`（`spec_manifest.json`、`static_scan.py` v2 含 `package-dir`+`internal_edges>0`+CFG 吞错+`AT-13`/`AT-14`、`--no-slack`/`--zero-rule`/跨提交单调性、`AT-01` 节点+边度量、`AT-12 v2` 全目录资产盘点与实际执行对照、`ci_contract`、`redaction_compliance_suite` 32 向量、`rollover_durability_suite`、B-04 标准化原生夹具），同步恢复 `anti-trick-governance.md` 强制机器验收回执规范。
   - **Step B — 5 个在途整卡合并收口（无需额外拆单）**：`P3-01`（StockQA + [`P3-R01`](harness_lanes/p3-r01-stockqa-remediation.md)）、`P3-02`（CWP + [`P3-R02`](harness_lanes/p3-r02-cwp-remediation.md)）、`P3-03`（StockWiki + [`P3-R03`](harness_lanes/p3-r03-stockwiki-remediation.md)）、`P3-06`（IQS + [`P3-R06`](harness_lanes/p3-r06-iqs-remediation.md)）、`P3-07`（FF + [`P3-R07`](harness_lanes/p3-r07-ff-remediation.md)）在各自整卡收口前直接消费 `P3-00` 并清空上表全部开放项。
   - **Step C — 7 个已标完成仓补跑合规返工卡（按风险降序并行）**：
     - 第一梯队（P0 门禁盲区/明文泄露）：**[`P3-R04`](harness_lanes/p3-r04-rf-remediation.md)（RF）**、**[`P3-R10`](harness_lanes/p3-r10-audit-remediation.md)（Audit）**、**[`P3-R12`](harness_lanes/p3-r12-mc-remediation.md)（MC）**；
     - 第二梯队（AP-10/漂移/基线松弛）：**[`P3-R05`](harness_lanes/p3-r05-dashboard-remediation.md)（Dashboard）**、**[`P3-R08`](harness_lanes/p3-r08-et-remediation.md)（ET）**、**[`P3-R11`](harness_lanes/p3-r11-ir-remediation.md)（IR）**、**[`P3-R09`](harness_lanes/p3-r09-sid-remediation.md)（SID）**。
2. **Phase 3 退出补充硬门禁（12/12 仓 Stage 1–2 机检已全部通过；剩余原 Phase 3 五仓架构收尾完成后转入 Phase 4；详细机检算法与 `IR-01..IR-12` 红线见 [p3-remediation-spec.md](p3-remediation-spec.md) 与 [p3-runtime-gate-relaxation.md](p3-runtime-gate-relaxation.md)）**：
   - [x] **门禁 G1（零漂移 + 零松弛）**：12/12 仓 `spec_manifest.json` LF SHA-256（`84568690...`）与 `P3-00 v2.0.0` 完全一致；`scan --strict --no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14` 全通过且多文件包 `internal_edges > 0`；跨提交 `baseline-diff` 零回退。
   - [x] **门禁 G2（真验收回执）**：12/12 仓均有 `review_receipt.json`（`ACCEPTED`）绑定冻结源码 SHA，与 Git/LF 字节 100% 匹配，12 条红线 `IR-01..IR-12` 零触发。
   - [x] **门禁 G3（真零泄露 + 轮转不丢事件）**：12/12 仓通过 `redaction_compliance_suite`（32 向量 **0 泄露** + 4 正例零误伤 + 对抗 ReDoS `<50 ms`）与 `rollover_durability_suite`（R01–R05：Win 共享读锁下不丢当前事件、`os.fsync` 落盘、真双 OS 进程并发）。
   - [x] **门禁 G4（全入口 + 全错误链）**：12/12 仓 `AT-13` 与 `AT-14` 全绿（100% `__main__`/`[project.scripts]` 绑定统一 bootstrap，0 处 `propagate=False` 黑洞，0 处丢弃 `subprocess.stderr`，0 处无 `cause=` 的 adapter `fail()`）。
   - [x] **门禁 G5（真全量测试覆盖）**：12/12 仓 `AT-12 v2`（`s6-test-policy/2`）全绿，10 远端仓双平台联合覆盖聚合 Job + 2 本地单仓 Win+WSL 联合核账全绿。
   - [x] **门禁 G6（全静态链与无远端等价门禁）**：12/12 仓通过 `ci-contract`（全规则 `ruff` + `compileall` + 双平台 `mypy` + 独立门禁扫描）。
   - [x] **门禁 G7（B-04 物理真进程闭环）**：12/12 仓全部通过真实子进程 + `127.0.0.1:0` HTTP 替身 + 真实双 OS 进程并发轮转 + Windows 原生新增可见控制台窗口数 `== 0`。
   - [x] **门禁 G8（运行时业务门禁精简与 `IR-11`/`IR-12`）**：12/12 仓全部完成 [p3-runtime-gate-relaxation.md](p3-runtime-gate-relaxation.md) 所列 **71 条 `REMOVE` + 70 条 `RELAX`** 并保留 **46 条 `KEEP`** 铁律防线。

#### 五、全 12 仓运行时业务门禁审计与精简总览（已并入 `P3-R01` ~ `P3-R12`）

> 详表（含全 187 条精确 `file:line`、触发条件、被误拒业务、改造架构与成对回归测试）见 [p3-runtime-gate-relaxation.md](p3-runtime-gate-relaxation.md)。原则：**能去除就去除，去不掉就尽量放松；仅保留不可逆资金损失、安全防破坏与物理不可能三类铁律门禁。**

- **总定量结论**：全生态 12 仓共核实 **187 条活跃运行时门禁** → **71 条彻底去除（38.0%）**、**70 条大幅放松（37.4%）**、仅 **46 条强理由保留（24.6%）**（另核实 52 处良性／已放松路径，0 误报）。
- **六大跨仓门禁病灶同步根治**：
  1. **`GR-01` 跨仓审批／TTY／委托／Canary 帝国（28 条 `REMOVE`，违反 2026-10-09）**：同步拆 `StockQA`（先松 `SQA-G11` 解除单条未计价导致的全局预算锁死，随即整套删除 `rc1_`/`rc2_`/`wdg1_`、`spend_authorization.json` exit 2、每 POST 双子进程重检、19 字段手工续跑与硬编码 MiMo、`c06_authority` 与手工法律/定价勾选）↔ `StockWiki`（删 **3 处活跃 `isatty()` 终端门禁**、`saved_research_publication_default_disabled` 及多层委托/能力/资质 JSON）↔ `IQS`（删 4 跳委托仪式、阻断已付费恢复的 `_registered_permissions`、`search_exposure` JSON、G0–G6 门、透镜过期审批）↔ `Dashboard`（删仅限 `formal` 隐藏草稿与拒 `aggregate_score`）；同步拆 `ET`（删 `download_authorized` 与写死无法开启的 `motley_fool_enabled=False`）→ `FF`（删旧 `authorization` 与强覆 `"provider":"fmp"`）→ `CWP`（删手工 cohort/epoch/stale `policy_hash`）与 `RF`（删强制手工 `publication-review.json` 及 `downloads==0 & llm==0` 禁令）。
  2. **`GR-02` R7 固定字节／条数／深度表示门与静默截断（34 条，违反 2026-11-02 R7）**：全面取消 `RFA`（1 MiB 证据上限禁上调、256 KiB 池状态、4096 CAS 文件、1 MiB stdout 连锁拒收）、`RF`（8/32 MiB/512 事件/8192 字）、`SW`（512 记录瘫痪/depth 6/5000 行/512 题）、`IQS`（9 文件 64K–16M/1000 线索）、`Dashboard`（**16 MiB PDF 预览与拒 HTTP Range** 改 `206 Range` 流式分页、**2000 股筛选上限**支持 5300+ A 股、AST 深度 12 扩至多叉 64）、`CWP`（`MAX_PAGES=16`/`max_candidates=16`/16M DOCX）、`IR`（20 处静默 `[:N]` 切片含 `company_dirs[:50]` 丢 183/233 公司、`commercial_stages max_items=6` bug）、`SQA`（500 字/30k 静默裁证据）。
  3. **`GR-03` 上游语义与词典许可门（违反 2026-11-02 来源语义）**：清退 `CWP-G01/G02` 靠硬编码 `产能/门店/订单` 词典丢弃分部收入表及靠 `financial_only`/`non_operating_purpose` 丢弃定性战略与收入确认会计政策，改为非阻塞标注。
  4. **`GR-04` 闭集合（`set(x)==EXPECTED`）与跨层重复 SHA／NFC 验真**：全生态改必需子集宽容读取（`REQUIRED <= set(x)`），单一 Owner 流式算 SHA 一次，删除 `FF` 额外 `open` 子进程、`SID` 三次开文件、`RF`/`SW`/`IQS` 及 `Dashboard` 后端＋浏览器端重复 SHA/NFC 拦截。
  5. **`GR-05` 坏可选缓存／历史坏行／全局单锁／自注 503 连锁瘫痪**：`CWP` 坏 SEC `meta.json` / frozen recipe / OneDrive 占位符、`FF` 单份坏旧作业与 `$0` 免费源禁重试、`SW` 崩溃死锁 `O_CREAT|O_EXCL`、`SQA` 启动 15 表全库重哈希、`Dashboard` `Company.tsx` 自动注 `analysis_subject_id` 触发自家 503、`MC` 单段翻译失败丢弃前 86 段已付费译文，一律改为单条隔离＋诊断告警＋OS 内核细粒度锁＋断点续跑。
  6. **`GR-06` 现实世界市场／时区／财年／媒体格式误拒**：打通 `RF` `mode="draft"`、单年 IPO、`covers_until < forecast_year` 告警化；统一修复 `RF`/`IR`/`Dashboard` 三仓 **UTC vs 北京 `UTC+8` 早间 00:00–08:00 误拒**；开放全球市场/语言/非日历财年（苹果/英伟达/阿里）/北交所与新股 `orgId`/中文简称正则；放开 `MC` Whisper 模型 choices、`.mp4`/`.m4a` 转码与 `SQA` `<think>`/无 `x-request-id` 已付费答案保全。

---

### Phase 4 — 全 12 仓硬编码清零、强类型配置化、原子 I/O 统一与静态质量硬化
- **Status:** COMPLETED ✅（2026-12-08 全生态 12/12 仓独立对抗审查 `ACCEPTED` + 双平台 CI 全绿 + `source-system.yml` [Run 48073060883](https://github.com/zhengcb81/company-wiki/actions/runs/48073060883) 双绿，详账见 [progress.md](progress.md)）
- **施工内容（`P4-01` ~ `P4-12`）**：
  1. **零个人路径与邻仓猜测**：清零 StockWiki/IR/CWP/IQS/RF/Dashboard 全部硬编码 `C:\Users\郑曾波\...`、`C:/Miniconda`、`../StockWiki`、`.venv/Scripts/python.exe`，统一由 env / 部署配置注入，缺配即报错。
  2. **单一强校验 `Settings` 对象**：集中 URL、模型、端口（统一 IQS 8766 / Dashboard 48766）、超时/重试/退避、字节上限、锁超时、轮转参数、提示词与行业/市场资源表；剔除全部死配置与死代码（FF 3 个 `pause_worker`、SID 5 个死 config 键、IR 死 `--model`/死 `categories`、MC 死 `translate_batch_size`、ET 微软产品词与过时 v3 URL、RF W09/Q3-2026 与 `slo_probe` 假 bundle、CWP `narrative_business_meaning` 词典正则）。
     - CWP 路径展开按实际使用的占位符解析用户根。使用显式有效路径的无用户目录进程也应能启动，避免在展开无关路径时先计算 `Path.home()`。加入原生 Windows 无用户目录正例，以及确实需要用户根时的结构化错误反例。
  3. **重复原语统一与原子 I/O 硬化**：全生态消除重复原子写（补齐 `os.fsync` + Win32 `WinError 5/32` 重试）、重复严格 JSON 解析、重复 CLI 解析模板、非确定性 `hash()`（MC）、过时 `asyncio.get_event_loop()`（StockQA）与手写 YAML 解析器（IR）。
  4. **全局技能同步器清单化**：升级 IR/Audit/FF/RF 技能安装器覆盖全部 4 套入口（`.agents`/`.claude`/`.codex`/`.gemini/config`），新增孤儿文件漂移检测与洁净目录自动化测试。
  5. **全仓 `ruff` + `mypy` 拉齐**：移除 CWP `follow_imports = "skip"`（按层收紧），扩满 FF/RF `mypy`，全 12 仓 CI 必跑 `ruff` + `compileall` + `mypy`。

---

### Phase 5 — 全 12 仓七维真实端到端（E2E）测试重构与跨仓闭环验收
- **Status:** COMPLETED ✅（2026-12-09 全生态 12/12 仓独立对抗审查 `ACCEPTED` + 双平台 CI 全绿 + `P5-CROSS` `source-system.yml` [Run 48333669780](https://github.com/zhengcb81/company-wiki/actions/runs/48333669780) 双绿 + `CWP↔StockWiki` 61/61 + `StockWiki↔IQS` 19/19，详账见 [progress.md](progress.md) 与 [phase5-outsource-workcards-20261208.md](phase5-outsource-workcards-20261208.md)）
- **施工内容（`P5-01` ~ `P5-12` + `P5-CROSS`）**：
  1. **每仓落地统一“七维离线真实 E2E 矩阵”**（真实安装 CLI/HTTP 子进程 + `127.0.0.1:0` `ThreadingHTTPServer` 替身 + 隔离 `tmp_path`，严禁用进程内 `monkeypatch`/`FakeStageRunner`/`runpy` 替代真实传输与配置加载）：
     - ① **主链正向与精确线协议**（含 FF **schema 2.0** + companion、IR `deepseek→report_generator→render/audit`、Audit 全 7 步链、Dashboard 真实编译 `apps/web/dist`）；
     - ② **启动期/坏配置前移失败**（首次外部/写库前 fail-fast、落轮转日志、零污染 `Path.home()`）；
     - ③ **运行中强杀（`TerminateProcess`/SIGKILL）+ 冷恢复 + 幂等零重复**（孙进程 0 残留、按原作业冷读，恢复前后外部请求计数增量为 0；派发前强停可为 0，已派发为 1，未知费用保留原态、迟到旧子进程写隔离）；
     - ④ **上游截断/损坏/畸形响应**（HTTP 200 头后真实断流、`Content-Length` 截断、超限 stdin、坏 SQLite/坏 checkpoint/断行 JSONL）；
     - ⑤ **日志/旁路/磁盘双失败韧性**（业务结果与退出码不变、使用入口约定的诊断通道，结构化 stderr 保持可解析、`stdout` 协议纯净、`correlation_id` 端到端一致）；
     - ⑥ **Windows 原生语义专项**（在 Windows 实测本次进程树新增可见控制台窗口数为 0、`#`/`%`/260+ 路径、并发轮转、`WinError 5/32` 原子替换、`os.link` 回退）；
     - ⑦ **洁净安装态与 4 套技能同步复验**（无源码空目录运行全部入口、二次同步零写入、孤儿残留检测）。
  2. **跨仓集成总验收（`P5-CROSS`）**：在 `company-wiki` 经 `source-system.yml`（含 `src/**` 触发）实跑跨仓 CWP↔FF↔ET↔SID↔RF↔StockWiki↔Audit↔IQS↔Dashboard 公开协议组合回归，绑定全部 12 仓精确发布 SHA，汇总最终独立验收报告。

---

## 生产安全与回退保障

- **零生产污染**：一切测试/验证使用 `tmp_path` 或独立隔离根；绝不写入生产 `config/source_catalog.yaml`、原件目录、生产 SQLite、F4 正式动作库或用户主目录。
- **零未授权外部/付费请求**：全部 Phase 0–Phase 5 离线验证使用本地 `127.0.0.1:0` HTTP/CLI 替身，外部供应商调用与费用严格 = 0。
- **集成与回退**：记录 owner 的发布目标与候选 SHA，保留前一发布版本。并线冲突由 owner 处理，保留在途工区和原始证据。

---

## 尚待处理的事项

P0-12 在确认目录归属后逐项处理。无远端的仓保留本地发布 SHA 和可复现测试。历史 `scripts/` 的迁移属于 Phase 3，先清点真实入口和调用者，再由 owner 决定保留兼容入口或归档。
