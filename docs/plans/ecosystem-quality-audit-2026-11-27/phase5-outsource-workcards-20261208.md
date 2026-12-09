# S6 Phase 5 外包施工卡提示词总汇（2026-12-08 · 全 12 仓七维离线真实 E2E 矩阵）

> **✅ 2026-12-09 全部结案（ARCHIVED / CLOSED）**：本表全部 **12 张 Wave 1 外包施工卡（`P5-01 ~ P5-12`）** 及 **Wave 2（`P5-CROSS`）跨仓总验收**（`source-system.yml` [Run 48333669780](https://github.com/zhengcb81/company-wiki/actions/runs/48333669780) Ubuntu+Windows 双绿、`CWP↔StockWiki` 61/61、`StockWiki↔IQS` 19/19）均已通过总控独立只读对抗审查（0 P0 / 0 P1 `ACCEPTED`）与双平台全量离线验证并合入各自官方主线，**S6 Phase 5 正式闭环**！下方原施工卡文本保留作为审计追溯存档，最终 12 仓主线 HEAD 见 [progress.md](progress.md)。
>
> **使用说明（历史存档）**：本文件汇总 **S6 Phase 5 全部 12 张外包施工卡（Wave 1：12 仓零冲突可全并行）**，全部基于 **2026-12-08 Phase 4 12/12 收口后的官方主线精确 SHA** 冻结。
> - 每张施工卡均在独立 `~~~~text ... ~~~~` 块内完整自包含，直接全选该块内文字粘贴给对应仓的外包 Harness 即可（无需附带其他文档）。
> - **Wave 1（12 仓单仓七维离线真实 E2E，`P5-01 ~ P5-12`）**：彼此完全独立、零文件写冲突，可按需一次性或分批并行外放；外包方只建独立 worktree、提 PR（无远端仓交付本地分支）、跑绿双平台离线 CI，**严禁自行合入主干**；总控统一执行独立只读对抗审查并合入。
> - **Wave 2（总控保留，`P5-CROSS`）**：待 Wave 1 全部 12 仓合入主干后，由总控在 `company-wiki` 统一运行跨仓 `source-system.yml`（绑定 12 仓最终 Phase-5 SHA）+ `CWP ↔ StockWiki ↔ IQS ↔ StockQA ↔ Dashboard` 跨仓公开接缝总验收 + W12 药明康德恢复前检查点核对。

---

## 派发总表（Wave 1：12 仓全并行）

| 卡号 | 目标仓库 | 官方主线与冻结基线 SHA（Phase 4 收口态） | 独立工区 & 建议分支 | 本仓七维 E2E 核心特色焦点 |
| --- | --- | --- | --- | --- |
| **卡 1 `P5-01`** | `StockQAbyLLM` | `origin/master@d5039e7f81c1cc9895b32ce0ecc52c902a63a4be` | `C:\Temp\s6a\p5-qa` / `codex/p5-01-stockqa-e2e-20261208` | 付费模型/外部搜索/MCP 真实 loopback、单次付费 `uncertain` 强杀冷恢复零重派、坏 checkpoint/断流 JSONL、`Installed wheel` 18 入口空目录 |
| **卡 2 `P5-02`** | `company-wiki` | `origin/master@551dc5c576900eec64c13ff1e3459bf77c2c3eb0` | `C:\Temp\s6a\p5-cwp` / `codex/p5-02-cwp-e2e-20261208` | 来源采集→不可变入库→规范化→导出/只读查询、`no-home` 原生启动、批处理 worker 强杀与 outbox 恢复、绝不碰生产 `config/source_catalog.yaml` |
| **卡 3 `P5-03`** | `StockWiki` *(本地)* | `master@eb05542a68b270d9d88ad71d245e9911a02fdc0b` | `C:\Temp\s6a\p5-sw` / `codex/p5-03-sw-e2e-20261208` | 14 根/打包 CLI + 本地 HTTP UI 真实子进程、跨库 Saga 强杀冷恢复、`#`/`%` SQLite URI、动态 `STOCKWIKI_*` 14 环境变量、零触碰主仓 8 项在途文件 |
| **卡 4 `P5-04`** | `revenue-forecast` | `origin/main@9ee761431668fe84e72f748e7b579a236c03205a` | `C:\Temp\s6a\p5-rf` / `codex/p5-04-rf-e2e-20261208` | 报告目录→研究封存→确定性预测→快照全链、`RFSettings` 作用域隔离、真实 `rf_job` 强杀恢复、4 套技能同步与孤儿/符号链接检测 |
| **卡 5 `P5-05`** | `investment-dashboard` | `origin/main@419e6765396c20d0ce8bd3d7a357593e96bbfe4e` | `C:\Temp\s6a\p5-dash` / `codex/p5-05-dash-e2e-20261208` | 真实编译 `apps/web/dist` + 真实 uvicorn 子进程 + HTTP 206 Range 大文件流、前后端 `correlation_id` 端到端透传、adapter 断流/强杀恢复 |
| **卡 6 `P5-06`** | `invest-quick-scan` | `origin/master@2d3b636a9c6d7c9fa9d174e4955aae59bbf40371` | `C:\Temp\s6a\p5-iqs` / `codex/p5-06-iqs-e2e-20261208` | 5 官方脚本 + 本地 workbench HTTP 真子进程、批作业强杀冷恢复与文件锁超时终态、断行 JSONL 与坏诊断、8766 端口与空目录 Wheel |
| **卡 7 `P5-07`** | `filing-fetch` | `origin/main@def1eee58693f5de7e16f704b1862e6b7b140b1a` | `C:\Temp\s6a\p5-ff` / `codex/p5-07-ff-e2e-20261208` | **schema 2.0** + companion 真实 loopback 采集→入库→二次 0 下载、`ff-job` 强杀冷恢复、`Content-Length` 截断、4 套技能同步与孤儿检测 |
| **卡 8 `P5-08`** | `earnings-transcripts` | `origin/main@210939666b77a74c7a6e8adea510c090a5355d54` | `C:\Temp\s6a\p5-et` / `codex/p5-08-et-e2e-20261208` | 电话会检索/落盘/本地 `reader` HTTP 真子进程、Job Object/进程组强杀 0 孙进程残留、`#`/`%`/260+ 长路径、双进程并发轮转 |
| **卡 9 `P5-09`** | `StockInfoDLSimple` | `origin/v2-clean-rewrite@2b49e537399aebf68183f647b7ef948ebb0efcd1` | `C:\Temp\s6a\p5-sid` / `codex/p5-09-sid-e2e-20261208` | CNINFO 公告发现→流式 PDF 下载→SHA-256 校验→0 重复下载、`Content-Length` 截断拒收、强杀恢复、空目录 Wheel 全入口 |
| **卡 10 `P5-10`** | `revenue-forecast-audit` *(本地)* | `main@17b86c1bd0efad0857293ecc0b0292b6471dd89a` | `C:\Temp\s6a\p5-audit` / `codex/p5-10-audit-e2e-20261208` | 完整 7 步审计链真子进程、大载荷/截断响应/坏账本恢复、4 套技能同步与孤儿检测、保留主仓既有 3 份 `r4-owner-closure` 文档 |
| **卡 11 `P5-11`** | `industry-research` | `origin/main@28a247e740087bb09668081c80b222a4dbc290a9` | `C:\Temp\s6a\p5-ir` / `codex/p5-11-ir-e2e-20261208` | `deepseek_client → report_generator → render/audit` 真 loopback 全链、HTTP 200 截断/畸形 JSON 零额外付费重试、4 套技能同步与孤儿检测 |
| **卡 12 `P5-12`** | `MeetingConverter` | `origin/master@536acb72884c45b57df896370638b5e3aaea4d1c` | `C:\Temp\s6a\p5-mc` / `codex/p5-12-mc-e2e-20261208` | 音视频转码/转录/翻译断点续跑真子进程、单段失败保留已付费前段、坏 `config.json` fail-closed、`ffprobe` 超时强杀 0 孙进程残留 |

---

## 卡 1（Wave 1）：`P5-01` — `StockQAbyLLM` 七维离线真实 E2E 重构卡

> 复制下方 `~~~~text` 块内全部内容，直接粘贴给负责 `StockQAbyLLM` 的外包 Harness。

~~~~text
# S6 Phase 5 施工卡：P5-01（`StockQAbyLLM` 七维离线真实 E2E 体系）

## 0. 身份、仓位与冻结基线（开工前必验）
- **目标仓库**：`C:\Users\郑曾波\Projects\StockQAbyLLM`（远端 `https://github.com/zhengcb81/StockQAbyLLM.git`）
- **官方主线与冻结基线**：`origin/master` @ `d5039e7f81c1cc9895b32ce0ecc52c902a63a4be`
- **工作方式**：必须在**独立 git worktree + 新分支**（`C:\Temp\s6a\p5-qa`，分支 `codex/p5-01-stockqa-e2e-20261208`，`core.autocrlf=false`）中开发，严禁污染主工作区。开工前验证：
  `git fetch origin && git merge-base --is-ancestor d5039e7f81c1cc9895b32ce0ecc52c902a63a4be origin/master`
- **只读保护**：`tools/anti_trick_gate_spec/`（v2.0.0）只读禁止修改；所有测试标记遵循现有 `test_policy.py` 与 `@pytest.mark.e2e_offline` 规范。

## 1. Phase 5 铁律与严禁偷懒红线
1. **必须真实子进程 + 真实本地网络**：全部七维 E2E 必须使用真实安装 CLI 子进程 + `127.0.0.1:0` `ThreadingHTTPServer` 替身 + 隔离 `tmp_path`，**严禁用进程内 `monkeypatch`、mock 传输、`runpy` 替代真实子进程/HTTP/SQLite 边界**。
2. **严格零外网、零真实付费**：所有外部供应商调用与费用严格 = `0`。
3. **零生产与主目录污染**：严禁读写用户真实 `Path.home()`、生产数据库或工作区外路径。
4. **静态卫生**：全增量 diff（含 `src/`、`scripts/`、`tests/`）**0 新增 `# type: ignore`**、**0 CRLF**、**0 基线松弛**、**0 测试排除膨胀**。

## 2. 必须落地的“七维离线真实 E2E 矩阵”（`tests/e2e_offline/` 或对齐既有目录，全部纳入默认离线 CI）

盘点现有 E2E 覆盖，补齐/重构为结构清晰的七维真实离线 E2E 套件（每维必须有非空壳正反例断言）：
1. **D1 主链正向与精确线协议**：通过真实子进程驱动模型问答 + 外部搜索 + MCP loopback 替身，验证请求/响应 JSON 契约、预算账本入账、最终产物落盘与二次冷读一致性。
2. **D2 启动期 / 坏配置前移失败**：传入非法 `STOCKQA_*` 环境变量（含 `10**400` / 非法超时 / 坏路径）、缺失必填配置、坏 JSON 配置，验证在**首次外部 HTTP 请求前（请求计数 == 0）**即 fail-fast，退出码非 0，轮转日志落盘脱敏尾栈，且真实 `Path.home()` 零写入。
3. **D3 运行中强杀（`TerminateProcess`/SIGKILL）+ 冷恢复 + 幂等零重复**：
   - 构造 loopback 服务端在收到首次 POST 后阻塞（挂起响应），真实强杀子进程（验证 0 孙进程残留）；
   - 按原作业号冷恢复/复查：验证**单次付费 `uncertain` 原态保留、外部请求计数增量严格 == 0（已派发后总计仍为 1，派发前强杀为 0）**、迟到旧子进程写隔离不破坏新状态。
4. **D4 上游截断 / 损坏 / 畸形响应**：
   - loopback 返回 HTTP 200 头后立即 TCP 断流 / 截断 JSON / 非法 UTF-8 / 超限载荷；
   - 坏 checkpoint 文件、损坏 SQLite / 断行 JSONL 追加（旧字节完好 + 新记录可冷读）；验证错误分类准确、不无限重试付费请求。
5. **D5 日志 / 旁路 / 磁盘双失败韧性**：将日志目录设为只读/不可写（真实子进程权限或挂载阻塞），验证核心业务退出码与 `stdout` 机器 JSON 协议保持纯净可解析，结构化 stderr 告警符合约定，且凭据在日志与 stderr 中 0 明文泄露。
6. **D6 Windows 原生语义专项**：
   - 在原生 Windows 实测子进程树新增可见控制台窗口数 `== 0`；
   - 含 `#` / `%` / 长路径工作目录的 SQLite 与文件读写；
   - 真实双 OS 进程并发轮转日志零丢事件；
   - `WinError 5` 对既有目录立即失败（`attempts == 1`）与 `WinError 32` 原子替换重试。
7. **D7 洁净安装态（空目录 Wheel）全入口复验**：构建离线 wheel 安装到全新隔离 venv，在**空工作目录**且 `PYTHONPATH=""` 下真实启动全部 `[project.scripts]` 控制台入口（含主链路跑通），确认零仓库源码依赖。

## 3. 四条铁律防线（严禁退化）
1. 真实费用/token 上限与单次付费 `uncertain` 防重派零退化；
2. 凭据脱敏、不可变证据与安全边界零退化；
3. 历史 SQLite 账本与旧版本冷恢复零退化；
4. Windows + Linux 双平台全量离线 CI（含 `Installed wheel`）100% 绿证。

## 4. 【强制】Harness 内部红队自检门禁（提交前必须全绿）
1. `python -m tools.anti_trick_gate_spec verify-manifest --spec-dir tools/anti_trick_gate_spec --expected-version 2.0.0` → `valid: true`
2. `baseline-diff`（对比 `d5039e7f`）→ `valid: true, errors: []`；`scan --strict --no-slack` → `rc == 0`，`0` cycles，`0` new findings
3. `python scripts/checks.py`（`ruff` + `compileall` + 双平台 `mypy --platform win32/linux`）→ 0 errors
4. 全量离线 `pytest`（含新增七维 E2E）→ 100% PASS，0 非白名单 skip
5. Diff 卫生：`git diff --check` 无错；新增 `# type: ignore` 计数 == `0`；变更文件 CRLF 计数 == `0`
6. 推送分支至 `origin`、创建 PR 至 `master`，触发并等待 **CI + Installed wheel + Documentation 全部 workflows 双平台 `completed/success`**。

## 5. 交付要求（严禁自行合入）
- **严禁合并 PR**！
- 完成后向用户汇报：分支名、最终 HEAD SHA、PR URL、全部绿色 CI Run ID，以及一份 D1–D7 七维测试文件路径与实测结果对照表。
~~~~

---

## 卡 2（Wave 1）：`P5-02` — `company-wiki` 七维离线真实 E2E 重构卡

> 复制下方 `~~~~text` 块内全部内容，直接粘贴给负责 `company-wiki` 的外包 Harness。

~~~~text
# S6 Phase 5 施工卡：P5-02（`company-wiki` 七维离线真实 E2E 体系）

## 0. 身份、仓位与冻结基线（开工前必验）
- **目标仓库**：`C:\Users\郑曾波\Projects\company-wiki`（远端 `https://github.com/zhengcb81/company-wiki.git`）
- **官方主线与冻结基线**：`origin/master` @ `551dc5c576900eec64c13ff1e3459bf77c2c3eb0`（或更高仅含文档归档的 `origin/master`）
- **工作方式**：必须在**独立 git worktree + 新分支**（`C:\Temp\s6a\p5-cwp`，分支 `codex/p5-02-cwp-e2e-20261208`，`core.autocrlf=false`）中开发，严禁污染主工作区。开工前验证：
  `git fetch origin && git merge-base --is-ancestor 551dc5c576900eec64c13ff1e3459bf77c2c3eb0 origin/master`
- **绝对禁区**：
  - **严禁修改 `config/source_catalog.yaml`**（diff 必须为 0，`python scripts/config_doctor.py` 必须 `OK`）；
  - **严禁写入真实 `companies/` 原件目录或 `StockWiki` 目录**；
  - 严禁修改 `tools/anti_trick_gate_spec/`（v2.0.0 只读）；
  - 使用系统 Python，设置 `COMPANY_WIKI_NETWORK=blocked`、`COMPANY_WIKI_REAL_LLM=0`、`PYTHONUTF8=1`、`PYTHONDONTWRITEBYTECODE=1`（勿用 `.venv/Scripts/python.exe`）。

## 1. Phase 5 铁律与严禁偷懒红线
1. 全部七维 E2E 必须使用真实 CLI 子进程 + `127.0.0.1:0` `ThreadingHTTPServer` 替身 + 隔离 `tmp_path`，**严禁用进程内 `monkeypatch`/`runpy` 代替真实子进程与网络边界**。
2. 零外网、零真实 LLM 费用；零新增 `# type: ignore`；零 CRLF；零 `ratchet_baseline.json` 松弛或排除标记膨胀。

## 2. 必须落地的“七维离线真实 E2E 矩阵”（全部纳入默认离线 CI）
1. **D1 主链正向与精确线协议**：通过真实 CLI 子进程完成隔离目录的来源扫描/不可变原件登记（SHA-256 + manifest）→ 规范化解析/EvidenceSpan → `source-export` v2 / `source-query` / `source-read` / `canonical-browser` 只读查询，校验输出 JSON 契约与不可变原件零改写。
2. **D2 启动期 / 坏配置前移失败**：
   - 原生 `no-home`（清空 `USERPROFILE`/`HOME`/`HOMEDRIVE`/`HOMEPATH`）下，传显式路径成功、缺显式路径且需要用户根时返回结构化退出码 2；
   - 坏 YAML/JSON 配置在首次外部请求/写库前 fail-fast，落轮转日志，真实 `Path.home()` 零写入。
3. **D3 运行中强杀（`TerminateProcess`/SIGKILL）+ 冷恢复 + 幂等零重复**：
   - 有限叙述/解析子进程批处理在 loopback 挂起时真实强杀（确认 0 孙进程残留）；
   - 按原作业号冷恢复 + outbox/lease 恢复：验证原件零重复下载、已付/未知外部尝试增量严格 == 0、迟到旧 worker 写隔离。
4. **D4 上游截断 / 损坏 / 畸形响应**：
   - HTTP 200 头后真实断流、截断 PDF/JSON、非法编码、超限载荷；
   - 损坏可选派生缓存/坏 `meta.json`/断行 JSONL 追加（遵循 R7：诊断记录且不反向阻断独立验真的不可变原件）。
5. **D5 日志 / 旁路 / 磁盘双失败韧性**：日志目录只读/不可写时，真实 CLI 保持原业务结果与退出码、`stdout` JSON 契约纯净、stderr 告警结构化且 32 类凭据 0 泄露。
6. **D6 Windows 原生语义专项**：
   - 原生 Windows 实测子进程树新增可见控制台窗口数 `== 0`；
   - 含 `#` / `%` / 260+ 长路径的 SQLite 与原件路径读写；
   - 真实双 OS 进程并发轮转日志零丢事件；
   - `WinError 5` 目录直拒与 `WinError 32` 原子替换重试。
7. **D7 洁净安装态（空目录 Wheel）全入口复验**：构建离线 wheel 安装至全新隔离 venv，在**空工作目录**且 `PYTHONPATH=""` 下真实运行全部公开控制台入口并走通隔离主链。

## 3. 四条铁律防线（严禁退化）
1. 真实预算/token 上限与单次 `uncertain` 防重派零退化；
2. 不可变原件、`config/source_catalog.yaml` 与职责边界（不生成投资结论）零退化；
3. 既有 AUTO Store / SQLite / outbox 冷恢复零退化；
4. Windows + Linux 双平台全量离线 CI 100% 绿证。

## 4. 【强制】Harness 内部红队自检门禁
1. `python scripts/config_doctor.py` → `OK`；`git diff -- config/source_catalog.yaml` 为空
2. `verify-manifest` (`2.0.0`)、`baseline-diff`、`ci-contract`、`scan --strict --no-slack` 全过，`0/0/0` 环
3. `ruff` + `compileall` + 双平台 `mypy`（`src tools/feedback_loop`）→ 0 errors
4. 全量离线 `pytest`（含七维 E2E）→ 100% PASS；0 新增 `# type: ignore`；0 CRLF
5. 推送分支、开 PR 至 `master`，触发并等待 **CI (`workflow_dispatch` + `pull_request`) 全部双平台 `completed/success`**。

## 5. 交付要求（严禁自行合入）
- **严禁合并 PR**！
- 汇报：分支名、HEAD SHA、PR URL、绿色 CI Run ID，及 D1–D7 测试文件与结果对照表。
~~~~

---

## 卡 3（Wave 1）：`P5-03` — `StockWiki`（本地单仓）七维离线真实 E2E 重构卡

> 复制下方 `~~~~text` 块内全部内容，直接粘贴给负责 `StockWiki` 的外包 Harness。

~~~~text
# S6 Phase 5 施工卡：P5-03（`StockWiki` 七维离线真实 E2E 体系 · 本地单仓）

## 0. 身份、仓位与冻结基线（开工前必验）
- **目标仓库**：`C:\Users\郑曾波\Projects\StockWiki`（**无远端本地单仓**）
- **官方主线与冻结基线**：本地 `master` @ `eb05542a68b270d9d88ad71d245e9911a02fdc0b`
- **工作方式**：必须在**独立 git worktree + 新分支**（`C:\Temp\s6a\p5-sw`，分支 `codex/p5-03-sw-e2e-20261208`，`core.autocrlf=false`）中开发。
- **绝对禁区**：**严禁触碰 `C:\Users\郑曾波\Projects\StockWiki` 主工作区**（内有用户 8 个既有在途修改文件与未跟踪业务数据）；严禁修改 `tools/anti_trick_gate_spec/`（v2.0.0 只读）。

## 1. Phase 5 铁律与严禁偷懒红线
1. 全部七维 E2E 必须使用真实子进程（CLI + 本地 `ui.py` HTTP 服务）+ `127.0.0.1:0` `ThreadingHTTPServer` 上游替身 + 隔离 `tmp_path`，**严禁用进程内 `monkeypatch`/`runpy` 代替真实子进程与网络边界**。
2. 零外网、零真实付费；零新增 `# type: ignore`；零 CRLF；零 `ratchet_baseline.json` 松弛。

## 2. 必须落地的“七维离线真实 E2E 矩阵”（全部纳入 `tests/` 默认离线套件）
1. **D1 主链正向与精确线协议**：真实启动本地 HTTP UI 与核心 CLI 入口（onboarding / research-binding / assessment / issuer-proof / quick-scan prepare & query），校验 JSON 响应、SQLite 持久化与 14 个 `STOCKWIKI_*` 动态环境变量生效。
2. **D2 启动期 / 坏配置前移失败**：非法 `STOCKWIKI_*` 环境变量（非 `str` / `10**400` / 下划线 / Unicode 数字）、损坏 `companies.yaml`/`integrations.yaml`、无效路径模板，验证首次写库/外部 HTTP 前 fail-fast、落轮转日志、真实 `Path.home()` 零写入。
3. **D3 运行中强杀（`TerminateProcess`/SIGKILL）+ 冷恢复 + 幂等零重复**：
   - 跨库 Saga / 后台写入 / Tavily-市场注册表 loopback 挂起时真实强杀子进程（0 孙进程残留）；
   - 冷启动恢复与重放：验证状态机无半提交、外部请求增量 == 0、原作业号可冷读、迟到旧进程写隔离。
4. **D4 上游截断 / 损坏 / 畸形响应**：
   - loopback HTTP 200 头后真实断流、截断 JSON、超限 POST（HTTP 413）、损坏 SQLite / 断行 JSONL；验证结构化错误返回与原状态完好。
5. **D5 日志 / 旁路 / 磁盘双失败韧性**：双只读日志目录下真实 CLI/HTTP 保持业务退出码、`stdout` 协议纯净、`observe_cli` 告警通道准确且 32 类凭据 0 泄露。
6. **D6 Windows 原生语义专项**：
   - 原生 Windows 子进程树新增可见控制台窗口数 `== 0`；
   - 含 `#` / `%` / 260+ 长路径目录的只读 SQLite URI（`?mode=ro`）读写准原库且不建错库；
   - 真实双 OS 进程并发轮转日志（禁止 `ThreadPoolExecutor` 替代）；
   - `WinError 5` 目录直拒（symlink-safe `lstat`）与 `WinError 32` 原子替换重试。
7. **D7 洁净安装态（空目录 Wheel）全入口复验**：构建离线 wheel 安装到全新隔离 venv，在**空工作目录**且 `PYTHONPATH=""` 下真实运行全部 **14 个 `[project.scripts]`** 并走通隔离主链。

## 3. 四条铁律防线（严禁退化）
1. 写前校验与预算/防重派零退化；
2. 安全、不可变证据与凭据脱敏零退化；
3. 历史 SQLite / 身份注册表 / 跨库 Saga 冷恢复零退化；
4. **Windows + WSL Linux ext4 双平台全量离线门禁 100% 全绿**（因无远端 CI，必须在 WSL ext4 独立克隆实跑）。

## 4. 【强制】Harness 内部红队自检门禁（双平台实跑）
- **Windows (`C:\Temp\s6a\p5-sw`)**：
  1. `python -B scripts/run_quality_gate.py` → `QUALITY GATE PASSED`
  2. `python -B scripts/checks.py --static-only` + 双平台 `mypy`（`--platform win32` & `--platform linux`）→ 0 errors
  3. `baseline-diff`（对比 `eb05542a`）→ `valid: true, errors: []`，cycles `0/0/0`
  4. 全量离线 `pytest tests -m "not live and not posix_only and not peer_contract"` → 0 failed
  5. 0 新增 `# type: ignore`、0 CRLF、`git status` 干净
- **WSL Linux ext4（如 `/tmp/p5-sw-linux` 独立克隆）**：
  - 重跑 `run_quality_gate.py`、`checks.py --static-only`、双平台 `mypy`、全量离线 `pytest tests -m "not live and not windows_only and not peer_contract"` → 0 failed。

## 5. 交付要求（严禁自行合入 `master`）
- **严禁合入本地 `master`**，严禁动主工作区！
- 汇报：分支名、HEAD SHA、Windows 与 WSL Linux 完整门禁计数，及 D1–D7 测试文件与结果对照表。
~~~~

---

## 卡 4（Wave 1）：`P5-04` — `revenue-forecast` 七维离线真实 E2E 重构卡

> 复制下方 `~~~~text` 块内全部内容，直接粘贴给负责 `revenue-forecast` 的外包 Harness。

~~~~text
# S6 Phase 5 施工卡：P5-04（`revenue-forecast` 七维离线真实 E2E 体系）

## 0. 身份、仓位与冻结基线（开工前必验）
- **目标仓库**：`C:\Users\郑曾波\Projects\revenue-forecast`（远端 `https://github.com/zhengcb81/revenue-forecast.git`）
- **官方主线与冻结基线**：`origin/main` @ `9ee761431668fe84e72f748e7b579a236c03205a`
- **工作方式**：必须在**独立 git worktree + 新分支**（`C:\Temp\s6a\p5-rf`，分支 `codex/p5-04-rf-e2e-20261208`，`core.autocrlf=false`）中开发，严禁污染主工作区。开工前验证：
  `git fetch origin && git merge-base --is-ancestor 9ee761431668fe84e72f748e7b579a236c03205a origin/main`
- **只读保护**：`tools/anti_trick_gate_spec/`（v2.0.0）只读禁止修改；保留既有 `e2e/fixtures/biren_input.json` 规范 SHA-256 不变。

## 1. Phase 5 铁律与严禁偷懒红线
1. 全部七维 E2E 必须使用真实 CLI 子进程 + `127.0.0.1:0` `ThreadingHTTPServer` 替身 + 隔离 `tmp_path`，**严禁用进程内 `monkeypatch`/`FakeStageRunner`/`runpy` 代替真实传输与配置加载**。
2. 零外网、零真实付费；零个人/同级目录猜测；零新增 `# type: ignore`；零 CRLF；零 `ratchet_baseline.json` 松弛。

## 2. 必须落地的“七维离线真实 E2E 矩阵”（全部纳入默认离线 CI）
1. **D1 主链正向与精确线协议**：通过真实 CLI 子进程走通报告目录登记 → 研究证据封存 → 确定性分段收入模型计算（low/base/high + 敏感性 + 快照）→ `report_catalog` 对比/验证全链，校验精确 JSON 契约与快照不可变性。
2. **D2 启动期 / 坏配置前移失败**：缺失/非法 `RF_*` 环境变量（含 `10**400`、>4300 位数字、空路径、malformed `${...`）、无关坏环境变量不误伤作用域隔离的超时解析、坏输入 JSON，验证首次外部请求前 fail-fast、落轮转日志、真实 `Path.home()` 零写入。
3. **D3 运行中强杀（`TerminateProcess`/SIGKILL）+ 冷恢复 + 幂等零重复**：
   - `rf_job` / `filing_fetch_client` 真实子进程在 loopback 挂起时强杀（0 孙进程残留）；
   - 按原作业号冷恢复与查证：验证原外部请求计数增量 == 0、原状态与未知费用保留、迟到旧子进程写隔离。
4. **D4 上游截断 / 损坏 / 畸形响应**：
   - 上游 CLI/loopback 返回截断 JSON、非 UTF-8、重复键 / `NaN`/`Infinity`（严格 JSON 拒收）、超限 stdout、损坏封存/断行 JSONL 追加；验证显式结构化失败与历史完好。
5. **D5 日志 / 旁路 / 磁盘双失败韧性**：日志目录只读/不可写时，真实 CLI 保持业务结果与退出码、`stdout` 机器 JSON 纯净、stderr 诊断可读且 32 类凭据 0 泄露。
6. **D6 Windows 原生语义专项**：
   - 原生 Windows 子进程树新增可见控制台窗口数 `== 0`；
   - 含 `#` / `%` / 长路径目录；
   - 真实双 OS 进程并发轮转日志；
   - `owner_atomic_io` `WinError 5` 目录直拒（symlink-safe `lstat`）+ `WinError 32` 重试 + `finally: suppress(OSError)` 不掩盖主异常。
7. **D7 洁净安装态（空目录 Wheel）与 4 套技能同步复验**：
   - 离线 wheel 安装到全新隔离 venv，在空目录 + `PYTHONPATH=""` 下运行全部公开 CLI；
   - 在隔离临时根下实跑 `tools/sync_installations.py` 同步全部 4 套技能目录（`.agents`/`.claude`/`.codex`/`.gemini/config`），验证二次同步零写入（mtime 不变）、孤儿文件与悬空符号链接检出、逃逸符号链接阻断。

## 3. 四条铁律防线（严禁退化）
1. 预算/超时/单次 `uncertain` 防重派零退化；
2. 不可变快照、研究封存与安全边界零退化；
3. 历史作业/报告目录冷恢复零退化；
4. Windows + Linux 双平台全量离线 CI + 联合 `coverage` 100% 绿证。

## 4. 【强制】Harness 内部红队自检门禁
1. `verify-manifest` (`2.0.0`)、`baseline-diff`（对比 `9ee76143`）、`ci-contract`、`scan --strict --no-slack --zero-rule AT-13 --zero-rule AT-11 --zero-rule AT-14 --zero-rule AT-06` 全过
2. `ruff` + `compileall` + 双平台 `mypy --platform win32/linux scripts tools e2e` → 0 errors
3. `python tools/pre_push_gate.py --ci --revision <HEAD> --workers 4` → 0 failed, 0 skipped
4. 0 新增 `# type: ignore`；0 CRLF；`git status` 干净
5. 推送分支、开 PR 至 `main`，触发并等待 **`quality.yml`（`workflow_dispatch` + `pull_request`）双平台 + `coverage` + `Release verified` 全绿**。

## 5. 交付要求（严禁自行合入）
- **严禁合并 PR**！
- 汇报：分支名、HEAD SHA、PR URL、绿色 CI Run ID，及 D1–D7 测试文件与结果对照表。
~~~~

---

## 卡 5（Wave 1）：`P5-05` — `investment-dashboard` 七维离线真实 E2E 重构卡

> 复制下方 `~~~~text` 块内全部内容，直接粘贴给负责 `investment-dashboard` 的外包 Harness。

~~~~text
# S6 Phase 5 施工卡：P5-05（`investment-dashboard` 七维离线真实 E2E 体系）

## 0. 身份、仓位与冻结基线（开工前必验）
- **目标仓库**：`C:\Users\郑曾波\Projects\investment-dashboard`（远端 `https://github.com/zhengcb81/investment-dashboard.git`）
- **官方主线与冻结基线**：`origin/main` @ `419e6765396c20d0ce8bd3d7a357593e96bbfe4e`
- **工作方式**：必须在**独立 git worktree + 新分支**（`C:\Temp\s6a\p5-dash`，分支 `codex/p5-05-dash-e2e-20261208`，`core.autocrlf=false`）中开发，严禁污染主工作区。开工前验证：
  `git fetch origin && git merge-base --is-ancestor 419e6765396c20d0ce8bd3d7a357593e96bbfe4e origin/main`
- **只读保护**：`tools/anti_trick_gate_spec/`（v2.0.0）只读禁止修改。

## 1. Phase 5 铁律与严禁偷懒红线
1. 全部七维 E2E 必须使用**真实编译的 `apps/web/dist`** + 真实 `uvicorn`/后端子进程（监听 `127.0.0.1:0` 或隔离端口）+ 本地 loopback 上游替身 + 隔离 `--data-dir`，**严禁用进程内 TestClient-only 替代真实子进程生命周期测试**。
2. 零外网、零真实付费；零新增 `# type: ignore`；零 CRLF；零 `ratchet_baseline.json` 松弛。

## 2. 必须落地的“七维离线真实 E2E 矩阵”（全部纳入默认离线 CI）
1. **D1 主链正向与精确线协议**：构建/校验真实 `apps/web/dist`，启动真实后端子进程，通过真实 HTTP 客户端验证 `/` SPA 首页、核心 API（公司列表/原件预览含 **HTTP 206 Range** 分段流式读取/作业状态/saved views/metrics），校验响应契约与 48766 默认端口配置。
2. **D2 启动期 / 坏配置前移失败**：缺失 `apps/web/dist/index.html`（非 `--api-only`）、`--data-dir` 指向文件、非法 `DASHBOARD_*` 环境变量（非 `str`/`10**400`/下划线/Unicode 数字）、损坏配置文件，验证启动期立即非 0 退出、落轮转日志且真实 `Path.home()` 零写入。
3. **D3 运行中强杀（`TerminateProcess`/SIGKILL）+ 冷恢复 + 幂等零重复**：
   - 后台子进程/上游 adapter 挂起时强杀服务与工作进程（确认 0 孙进程残留）；
   - 重启后冷读原作业与已保存视图：验证无幽灵状态、外部上游请求增量 == 0、迟到旧子进程写隔离。
4. **D4 上游截断 / 损坏 / 畸形响应**：
   - 上游 loopback 返回 HTTP 200 头后断流、畸形 JSON、超大响应体、损坏本地 JSONL/缓存文件；验证后端返回带 `cause` 与真实可查 `correlation_id` 的结构化错误，不崩溃服务。
5. **D5 日志 / 旁路 / 磁盘双失败韧性**：日志目录只读/不可写时，HTTP API 仍返回准确业务响应或携带可追踪诊断的错误信封、`correlation_id` 前后端（API + Vitest 前端透传校验）一致、32 类凭据 0 泄露。
6. **D6 Windows 原生语义专项**：
   - 原生 Windows 子进程树新增可见控制台窗口数 `== 0`；
   - 含 `#` / `%` / 长路径 `--data-dir` 与文档预览路径；
   - 真实双 OS 进程并发轮转日志；
   - `WinError 5` 目录直拒与 `WinError 32` 原子替换重试。
7. **D7 洁净安装态（空目录 Wheel）全入口复验**：构建离线 wheel 安装到全新隔离 venv，在空目录 + `PYTHONPATH=""` 下真实启动全部 `[project.scripts]` 并走通 `--api-only` 与带静态 `dist` 路径的真实 HTTP 探测。

## 3. 四条铁律防线（严禁退化）
1. 只读预览与上游费用/防重派边界零退化；
2. 路径穿越防护、凭据脱敏与安全边界零退化；
3. 历史 saved views / F4 冷读 / 作业索引零退化；
4. Windows + Linux 双平台全量离线 CI（Python + Vitest + 覆盖聚合）100% 绿证。

## 4. 【强制】Harness 内部红队自检门禁
1. `verify-manifest` (`2.0.0`)、`baseline-diff`（对比 `419e6765`）、`ci-contract`、`scan --strict --no-slack` 全过
2. `ruff` + `compileall` + 双平台 `mypy` → 0 errors；前端 `npm test` (Vitest) & build 全绿
3. 全量离线 `pytest`（含七维 E2E）→ 0 failed；0 新增 `# type: ignore`；0 CRLF
4. 推送分支、开 PR 至 `main`，触发并等待 **CI（`workflow_dispatch` + `pull_request`）双平台全绿**。

## 5. 交付要求（严禁自行合入）
- **严禁合并 PR**！
- 汇报：分支名、HEAD SHA、PR URL、绿色 CI Run ID，及 D1–D7 测试文件与结果对照表。
~~~~

---

## 卡 6（Wave 1）：`P5-06` — `invest-quick-scan` 七维离线真实 E2E 重构卡

> 复制下方 `~~~~text` 块内全部内容，直接粘贴给负责 `invest-quick-scan` 的外包 Harness。

~~~~text
# S6 Phase 5 施工卡：P5-06（`invest-quick-scan` 七维离线真实 E2E 体系）

## 0. 身份、仓位与冻结基线（开工前必验）
- **目标仓库**：`C:\Users\郑曾波\Projects\invest-quick-scan`（远端 `https://github.com/zhengcb81/invest-quick-scan.git`）
- **官方主线与冻结基线**：`origin/master` @ `2d3b636a9c6d7c9fa9d174e4955aae59bbf40371`
- **工作方式**：必须在**独立 git worktree + 新分支**（`C:\Temp\s6a\p5-iqs`，分支 `codex/p5-06-iqs-e2e-20261208`，`core.autocrlf=false`）中开发，严禁污染主工作区。开工前验证：
  `git fetch origin && git merge-base --is-ancestor 2d3b636a9c6d7c9fa9d174e4955aae59bbf40371 origin/master`
- **只读保护**：`tools/anti_trick_gate_spec/`（v2.0.0）只读禁止修改。

## 1. Phase 5 铁律与严禁偷懒红线
1. 全部七维 E2E 必须使用真实 CLI / workbench HTTP 子进程 + `127.0.0.1:0` `ThreadingHTTPServer` 替身 + 隔离 `tmp_path`，**严禁用进程内 `monkeypatch`/`runpy` 代替真实子进程与网络边界**。
2. 零外网、零真实付费；零新增 `# type: ignore`；零 CRLF；零 `ratchet_baseline.json` 松弛或 `owner_assets` 排除膨胀。

## 2. 必须落地的“七维离线真实 E2E 矩阵”（全部纳入默认离线 CI）
1. **D1 主链正向与精确线协议**：真实启动 workbench HTTP 与 5 个官方入口（含题库组装/路由/分发/观察汇总/答案页），验证 8766 端口配置、精确 JSON 线协议与 14 个 `IQS_*` 动态环境变量生效。
2. **D2 启动期 / 坏配置前移失败**：非法 `IQS_*` 环境变量（非 `str`/`10**400`/下划线/Unicode 数字）、坏配置文件/空显式 `--ui-root`，验证首次外部请求前 fail-fast、落轮转日志、真实 `Path.home()` 零写入。
3. **D3 运行中强杀（`TerminateProcess`/SIGKILL）+ 冷恢复 + 幂等零重复**：
   - 批处理/后台作业在 loopback 挂起时真实强杀（确认 0 孙进程残留）；
   - 文件锁超时转终态（绝不困在 `preparing`）、按原作业冷恢复：验证外部请求计数增量 == 0、原作业可冷读、迟到旧子进程写隔离。
4. **D4 上游截断 / 损坏 / 畸形响应**：
   - loopback HTTP 200 头后真实断流、截断 JSON、超限载荷、断行 JSONL 追加与坏可选诊断文件；验证单条隔离、不阻塞有效结果与准确诊断落盘。
5. **D5 日志 / 旁路 / 磁盘双失败韧性**：真实子进程双只读日志目录下（禁止进程内 `monkeypatch` 替代），业务退出码与 `stdout` 机器 JSON 纯净、stderr 告警准确且 32 类凭据 0 泄露。
6. **D6 Windows 原生语义专项**：
   - 原生 Windows 子进程树新增可见控制台窗口数 `== 0`；
   - 含 `#` / `%` / 长路径工作目录；
   - 真实双 OS 进程并发轮转日志（含 `os.fsync`）；
   - `WinError 5` 目录直拒（symlink-safe `lstat`）+ `WinError 32` 原子替换 + `finally: suppress(OSError)` 不掩盖原异常。
7. **D7 洁净安装态（空目录 Wheel）全入口复验**：构建离线 wheel 安装到全新隔离 venv，在空目录 + `PYTHONPATH=""` 下真实启动全部 5 个官方 `[project.scripts]` 并走通隔离主链与冷恢复。

## 3. 四条铁律防线（严禁退化）
1. 预算/批控制锁与防重派边界零退化；
2. 凭据脱敏与安全边界零退化；
3. 历史冻结清单/作业恢复日志冷读零退化；
4. Windows + Linux 双平台全量离线 CI + `coverage` 100% 绿证。

## 4. 【强制】Harness 内部红队自检门禁
1. `verify-manifest` (`2.0.0`)、`baseline-diff`（对比 `2d3b636a`）、`ci-contract`、`scan --strict --no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14` 全过
2. `ruff` + `compileall` + 双平台 `mypy --warn-unused-ignores scripts tools` → 0 errors
3. 全量离线 `pytest`（含七维 E2E）→ 0 failed；0 新增 `# type: ignore`；0 CRLF
4. 推送分支、开 PR 至 `master`，触发并等待 **`quality.yml`（`workflow_dispatch` + `pull_request`）双平台全绿**。

## 5. 交付要求（严禁自行合入）
- **严禁合并 PR**！
- 汇报：分支名、HEAD SHA、PR URL、绿色 CI Run ID，及 D1–D7 测试文件与结果对照表。
~~~~

---

## 卡 7（Wave 1）：`P5-07` — `filing-fetch` 七维离线真实 E2E 重构卡

> 复制下方 `~~~~text` 块内全部内容，直接粘贴给负责 `filing-fetch` 的外包 Harness。

~~~~text
# S6 Phase 5 施工卡：P5-07（`filing-fetch` 七维离线真实 E2E 体系）

## 0. 身份、仓位与冻结基线（开工前必验）
- **目标仓库**：`C:\Users\郑曾波\Projects\filing-fetch`（远端 `https://github.com/zhengcb81/filing-fetch.git`）
- **官方主线与冻结基线**：`origin/main` @ `def1eee58693f5de7e16f704b1862e6b7b140b1a`
- **工作方式**：必须在**独立 git worktree + 新分支**（`C:\Temp\s6a\p5-ff`，分支 `codex/p5-07-ff-e2e-20261208`，`core.autocrlf=false`）中开发，严禁污染主工作区。开工前验证：
  `git fetch origin && git merge-base --is-ancestor def1eee58693f5de7e16f704b1862e6b7b140b1a origin/main`
- **只读保护**：`tools/anti_trick_gate_spec/`（v2.0.0）只读禁止修改；保留现有 `scripts/` 单树布局不迁 `src/`。

## 1. Phase 5 铁律与严禁偷懒红线
1. 全部七维 E2E 必须使用真实 CLI 子进程 + `127.0.0.1:0` `ThreadingHTTPServer` 替身 + 隔离 `tmp_path`，**严禁用进程内 `monkeypatch`/`runpy` 代替真实传输与配置加载**。
2. 零外网、零真实付费；零新增 `# type: ignore`；零 CRLF；零 `ratchet_baseline.json` 松弛。

## 2. 必须落地的“七维离线真实 E2E 矩阵”（全部纳入默认离线 CI）
1. **D1 主链正向与精确线协议**：通过真实子进程走通 **schema 2.0**（含 companion / 财报与电话会视图）：discovery → `ensure --allow-download`（`downloaded_new`）→ 入库 SHA-256 校验 → 二次运行复用（**0 新下载**），以及 `fetch_statements` 端到端链路。
2. **D2 启动期 / 坏配置前移失败**：非法 `FF_*` 环境变量（非 `str`/`10**400`/>4300 位数字/Unicode 数字/空 `FF_COMPANY_WIKI_ROOT`）、坏 JSON 请求与坏配置，验证首次外部请求前（计数 == 0）fail-fast、落轮转日志、真实 `Path.home()` 零写入。
3. **D3 运行中强杀（`TerminateProcess`/SIGKILL）+ 冷恢复 + 幂等零重复**：
   - `ff-job` / `ff-scheduled-refresh` 真实子进程在 loopback 挂起时强杀（0 孙进程残留）；
   - `reconcile` 冷恢复：验证原作业可查、已派发 `uncertain` 原态保留且恢复外部请求增量严格 == 0、迟到旧子进程写隔离。
4. **D4 上游截断 / 损坏 / 畸形响应**：
   - loopback 返回 HTTP 200 头后断流、`Content-Length` 截断、超限 stdout/stderr（含 `FF_MAX_STDOUT_BYTES`/`FF_MAX_STDERR_BYTES`）、坏作业记录与断行 JSONL；验证拒收损坏件且原已入库件完好。
5. **D5 日志 / 旁路 / 磁盘双失败韧性**：双只读日志目录下真实 CLI 保持业务退出码、`stdout` JSON 契约纯净、stderr 结构化告警可读且 32 类凭据 0 泄露。
6. **D6 Windows 原生语义专项**：
   - 原生 Windows 子进程树新增可见控制台窗口数 `== 0`；
   - 含 `#` / `%` / 260+ 长路径；
   - 真实双 OS 进程并发轮转（Windows 共享读锁下不丢当前事件）；
   - `WinError 5` 目录直拒（symlink-safe `lstat`）+ `WinError 32` 原子替换 + `.tmp` 暂存与 fd 零泄漏。
7. **D7 洁净安装态（空目录 Wheel）与 4 套技能同步复验**：
   - 离线 wheel 安装至全新隔离 venv，在空目录 + `PYTHONPATH=""` 下运行全部 **7 个 `[project.scripts]`** 并走通隔离主链；
   - 在隔离临时根实跑 `tools/sync_installs_b3.py` 覆盖全部 4 套技能目录（`.agents`/`.claude`/`.codex`/`.gemini/config`），验证二次同步零写入与孤儿残留检出。

## 3. 四条铁律防线（严禁退化）
1. 下载限额与 `uncertain` 防重派零退化；
2. 不可变原件 SHA-256 与凭据脱敏零退化；
3. 历史 `ff-job`/定时任务冷恢复零退化；
4. Windows + Linux 双平台全量离线 CI + `coverage` 100% 绿证。

## 4. 【强制】Harness 内部红队自检门禁
1. `verify-manifest` (`2.0.0`)、`baseline-diff`（对比 `def1eee5`）、`ci-contract`、`scan --strict --no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14` 全过
2. `ruff` + `compileall` + 双平台 `mypy --warn-unused-ignores scripts tools` + `host_assumption_guard.py` → 0 errors
3. 全量离线 `pytest`（含七维 E2E）→ 0 failed；0 新增 `# type: ignore`；0 CRLF
4. 推送分支、开 PR 至 `main`，触发并等待 **`quality.yml`（`workflow_dispatch` + `pull_request`）双平台全绿**。

## 5. 交付要求（严禁自行合入）
- **严禁合并 PR**！
- 汇报：分支名、HEAD SHA、PR URL、绿色 CI Run ID，及 D1–D7 测试文件与结果对照表。
~~~~

---

## 卡 8（Wave 1）：`P5-08` — `earnings-transcripts` 七维离线真实 E2E 重构卡

> 复制下方 `~~~~text` 块内全部内容，直接粘贴给负责 `earnings-transcripts` 的外包 Harness。

~~~~text
# S6 Phase 5 施工卡：P5-08（`earnings-transcripts` 七维离线真实 E2E 体系）

## 0. 身份、仓位与冻结基线（开工前必验）
- **目标仓库**：`C:\Users\郑曾波\Projects\earnings-transcripts\earnings-transcripts`（注意嵌套子目录！远端 `https://github.com/zhengcb81/earnings-transcripts.git`）
- **官方主线与冻结基线**：`origin/main` @ `210939666b77a74c7a6e8adea510c090a5355d54`
- **工作方式**：必须在**独立 git worktree + 新分支**（`C:\Temp\s6a\p5-et`，分支 `codex/p5-08-et-e2e-20261208`，`core.autocrlf=false`）中开发，严禁污染主工作区。开工前验证：
  `git fetch origin && git merge-base --is-ancestor 210939666b77a74c7a6e8adea510c090a5355d54 origin/main`
- **只读保护**：`quality/anti_trick_gate_spec/`（或本仓 `anti_trick_gate_spec` v2.0.0 所在路径）只读禁止修改。

## 1. Phase 5 铁律与严禁偷懒红线
1. 全部七维 E2E 必须使用真实 CLI / `reader` HTTP 子进程 + `127.0.0.1:0` `ThreadingHTTPServer` 替身 + 隔离 `tmp_path`，**严禁用进程内 `monkeypatch`/`runpy` 代替真实子进程与网络边界**。
2. 零外网、零真实付费；零新增 `# type: ignore`；零 CRLF；零 `ratchet_baseline.json` 松弛。

## 2. 必须落地的“七维离线真实 E2E 矩阵”（全部纳入默认离线 CI）
1. **D1 主链正向与精确线协议**：通过真实 CLI 子进程走通电话会检索/拉取（本地 loopback provider）→ 原语言 TXT/JSON 不可变落盘与登记 → 二次运行复用（0 新下载）→ 启动真实 `reader` HTTP 服务验证 `GET /` 及详情读取 200。
2. **D2 启动期 / 坏配置前移失败**：非法 `ET_*` 环境变量、缺失配置/坏 JSON 配置，验证首次外部请求前 fail-fast、落轮转日志、真实 `Path.home()` 零写入。
3. **D3 运行中强杀（`TerminateProcess`/SIGKILL）+ 冷恢复 + 幂等零重复**：
   - 真实拉起检索子进程树，在 loopback 挂起时强杀，验证 Windows Job Object / POSIX 进程组回收后 **0 孙进程残留**；
   - 按原任务冷恢复：验证外部请求增量 == 0、原状态保留、迟到子进程写隔离（`mkdir_parents=False` 不复活已删工区）。
4. **D4 上游截断 / 损坏 / 畸形响应**：
   - loopback HTTP 200 头后真实断流、截断 JSON/TXT、非 UTF-8、断行 JSONL 与中段 `OSError`；验证不覆盖已有原件且错误清晰记录。
5. **D5 日志 / 旁路 / 磁盘双失败韧性**：双只读日志目录下真实 CLI 保持原退出码、`stdout` 机器 JSON 纯净、stderr 诊断保留自定义异常类名与尾栈、32 类凭据 0 泄露。
6. **D6 Windows 原生语义专项**：
   - 原生 Windows 子进程树新增可见控制台窗口数 `== 0`；
   - 含 `#` / `%` / 260+ 长路径目录；
   - 真实双 OS 进程并发轮转日志；
   - `WinError 5` 目录直拒（symlink-safe `lstat`）+ `WinError 32` 原子替换重试。
7. **D7 洁净安装态（空目录 Wheel）全入口复验**：构建离线 wheel 安装到全新隔离 venv，在空目录 + `PYTHONPATH=""` 下真实启动全部 `[project.scripts]` 并走通隔离主链。

## 3. 四条铁律防线（严禁退化）
1. 请求限额与防重派零退化；
2. 电话会原语言不可变保存与凭据脱敏零退化；
3. 历史已登记原件与作业冷恢复零退化；
4. Windows + Linux 双平台全量离线 CI + `coverage` 100% 绿证。

## 4. 【强制】Harness 内部红队自检门禁
1. `verify-manifest` (`2.0.0`)、`baseline-diff`（对比 `21093966`）、`ci-contract`、`scan --strict --no-slack` 全过
2. `ruff` + `compileall` + 双平台 `mypy` → 0 errors
3. 全量离线 `pytest`（含七维 E2E）→ 0 failed；0 新增 `# type: ignore`；0 CRLF
4. 推送分支、开 PR 至 `main`，触发并等待 **CI（`workflow_dispatch` + `pull_request`）双平台全绿**。

## 5. 交付要求（严禁自行合入）
- **严禁合并 PR**！
- 汇报：分支名、HEAD SHA、PR URL、绿色 CI Run ID，及 D1–D7 测试文件与结果对照表。
~~~~

---

## 卡 9（Wave 1）：`P5-09` — `StockInfoDLSimple` 七维离线真实 E2E 重构卡

> 复制下方 `~~~~text` 块内全部内容，直接粘贴给负责 `StockInfoDLSimple` 的外包 Harness。

~~~~text
# S6 Phase 5 施工卡：P5-09（`StockInfoDLSimple` 七维离线真实 E2E 体系）

## 0. 身份、仓位与冻结基线（开工前必验）
- **目标仓库**：`C:\Users\郑曾波\Projects\StockInfoDLSimple\v2-clean-rewrite`（注意主线分支是 `v2-clean-rewrite`，远端 `https://github.com/zhengcb81/StockInfoDownloader.git`）
- **官方主线与冻结基线**：`origin/v2-clean-rewrite` @ `2b49e537399aebf68183f647b7ef948ebb0efcd1`
- **工作方式**：必须在**独立 git worktree + 新分支**（`C:\Temp\s6a\p5-sid`，分支 `codex/p5-09-sid-e2e-20261208`，`core.autocrlf=false`）中开发，严禁污染主工作区。开工前验证：
  `git fetch origin && git merge-base --is-ancestor 2b49e537399aebf68183f647b7ef948ebb0efcd1 origin/v2-clean-rewrite`
- **只读保护**：`tools/anti_trick_gate_spec/`（v2.0.0）只读禁止修改。

## 1. Phase 5 铁律与严禁偷懒红线
1. 全部七维 E2E 必须使用真实 CLI 子进程 + `127.0.0.1:0` `ThreadingHTTPServer` 替身（模拟 CNINFO API 与 PDF 流服务）+ 隔离 `tmp_path`，**严禁用进程内 `monkeypatch`/`runpy` 代替真实传输与配置加载**。
2. 零外网、零真实请求；零新增 `# type: ignore`；零 CRLF；零 `ratchet_baseline.json` 松弛。

## 2. 必须落地的“七维离线真实 E2E 矩阵”（全部纳入默认离线 CI）
1. **D1 主链正向与精确线协议**：通过真实 CLI（含 `company_wiki_adapter_cli`）走通 CNINFO 公告发现 → 流式 PDF 下载 → SHA-256 与长度校验 → 入库落盘 → 二次运行复用（0 新下载）。
2. **D2 启动期 / 坏配置前移失败**：非法环境变量/坏配置文件/非法股票代码或路径参数，验证首次外部 HTTP 请求前（计数 == 0）fail-fast、落轮转日志、真实 `Path.home()` 零写入。
3. **D3 运行中强杀（`TerminateProcess`/SIGKILL）+ 冷恢复 + 幂等零重复**：
   - 下载流挂起时强杀子进程（0 孙进程残留、无半截损坏 PDF 伪装为正式文件）；
   - 冷恢复后复跑：已下载完成件外部请求增量 == 0，中断件清理暂存后正常补下。
4. **D4 上游截断 / 损坏 / 畸形响应**：
   - loopback 发 `Content-Length: 10000` 实际发 `500B %PDF-` 后真实断连、HTTP 200 头后断流、畸形 JSON、非 PDF 伪造体、损坏本地索引/断行 JSONL；验证稳定拒收且既有原件完好。
5. **D5 日志 / 旁路 / 磁盘双失败韧性**：双只读日志目录下真实 CLI 保持业务退出码、`stdout` JSON 契约纯净、stderr 告警准确且 32 类凭据 0 泄露。
6. **D6 Windows 原生语义专项**：
   - 原生 Windows 子进程树新增可见控制台窗口数 `== 0`；
   - 含 `#` / `%` / 长路径下载目录；
   - 真实双 OS 进程并发轮转日志；
   - `WinError 5` 目录直拒（symlink-safe `lstat`）+ `WinError 32` 原子替换重试（绝无先 `unlink` 再 `replace` 窗口）。
7. **D7 洁净安装态（空目录 Wheel）全入口复验**：构建离线 wheel 安装到全新隔离 venv，在空目录 + `PYTHONPATH=""` 下真实启动全部 `[project.scripts]` 并走通隔离主链。

## 3. 四条铁律防线（严禁退化）
1. 请求/大小预算上限零退化；
2. 不可变 PDF 原件、`Content-Length` 校验与凭据脱敏零退化；
3. 历史下载清单与映射冷恢复零退化；
4. Windows + Linux 双平台全量离线 CI + 双平台覆盖聚合 100% 绿证。

## 4. 【强制】Harness 内部红队自检门禁
1. `verify-manifest` (`2.0.0`)、`baseline-diff`（对比 `2b49e537`）、`ci-contract`、`scan --strict --no-slack` 全过
2. `ruff` + `compileall` + 双平台 `mypy` → 0 errors
3. 全量离线 `pytest`（含七维 E2E）→ 0 failed；0 新增 `# type: ignore`；0 CRLF
4. 推送分支、开 PR 至 `v2-clean-rewrite`，触发并等待 **CI（`workflow_dispatch` + `pull_request`）双平台全绿**。

## 5. 交付要求（严禁自行合入）
- **严禁合并 PR**！
- 汇报：分支名、HEAD SHA、PR URL、绿色 CI Run ID，及 D1–D7 测试文件与结果对照表。
~~~~

---

## 卡 10（Wave 1）：`P5-10` — `revenue-forecast-audit`（本地单仓）七维离线真实 E2E 重构卡

> 复制下方 `~~~~text` 块内全部内容，直接粘贴给负责 `revenue-forecast-audit` 的外包 Harness。

~~~~text
# S6 Phase 5 施工卡：P5-10（`revenue-forecast-audit` 七维离线真实 E2E 体系 · 本地单仓）

## 0. 身份、仓位与冻结基线（开工前必验）
- **目标仓库**：`C:\Users\郑曾波\Projects\revenue-forecast-audit`（**无远端本地单仓**）
- **官方主线与冻结基线**：本地 `main` @ `17b86c1bd0efad0857293ecc0b0292b6471dd89a`
- **工作方式**：必须在**独立 git worktree + 新分支**（`C:\Temp\s6a\p5-audit`，分支 `codex/p5-10-audit-e2e-20261208`，`core.autocrlf=false`）中开发。
- **绝对禁区**：**严禁触碰主工作区**（主工作区有 3 份既有 `r4-owner-closure-20261102` 修改文档）；严禁修改 `tools/anti_trick_gate_spec/`（v2.0.0 只读）。

## 1. Phase 5 铁律与严禁偷懒红线
1. 全部七维 E2E 必须使用真实 CLI 子进程 + `127.0.0.1:0` `ThreadingHTTPServer` 替身 + 隔离 `tmp_path`，**严禁用进程内 `monkeypatch`/`runpy` 代替真实子进程与配置加载**。
2. 零外网、零真实付费；零新增 `# type: ignore`；零 CRLF；零 `ratchet_baseline.json` 松弛。

## 2. 必须落地的“七维离线真实 E2E 矩阵”（全部纳入 `tests/` 默认离线套件）
1. **D1 主链正向与精确线协议**：通过真实 CLI 子进程走通完整 7 步审计链（run 初始化 → capture → finding → operation → feedback replay → adoption/pool 聚合 → 最终审结包），校验精确 JSON 契约与完整证据溯源。
2. **D2 启动期 / 坏配置前移失败**：非法环境变量（`bool`/`10**400`/非 `str`/Unicode 数字/下划线）、坏参数或损坏 manifest，验证首次外部/写库前 fail-fast、落轮转日志、真实 `Path.home()` 零写入。
3. **D3 运行中强杀（`TerminateProcess`/SIGKILL）+ 冷恢复 + 幂等零重复**：
   - 真实子进程运行审计/回放挂起时强杀（0 孙进程残留）；
   - 按原 run/job ID 冷恢复与幂等重放：验证外部请求增量 == 0、原 capture/finding 不重复不丢失、迟到旧子进程写隔离。
4. **D4 上游截断 / 损坏 / 畸形响应**：
   - loopback HTTP 200 头后断流、截断 JSON、超限载荷（同时验证合法大证据遵循 R7 不被 1 MiB 武断拒收）、损坏可选账本/断行 JSONL 追加。
5. **D5 日志 / 旁路 / 磁盘双失败韧性**：双只读日志目录下真实 CLI（含 `feedback_owner`）保持业务退出码、`stdout` 机器 JSON 纯净（绝不向 stdout 打未脱敏错误）、stderr 告警准确且 32 类凭据（含折行 Bearer/Basic）0 泄露。
6. **D6 Windows 原生语义专项**：
   - 原生 Windows 子进程树新增可见控制台窗口数 `== 0`；
   - 含 `#` / `%` / 长路径工作目录；
   - 真实双 OS 进程并发轮转日志；
   - `WinError 5` 目录直拒（symlink-safe `lstat`）+ `WinError 32` 原子替换重试。
7. **D7 洁净安装态（空目录 Wheel）与 4 套技能同步复验**：
   - 离线 wheel 安装到全新隔离 venv，在空目录 + `PYTHONPATH=""` 下运行全部公开入口；
   - 在隔离临时根实跑技能同步器覆盖全部 4 套目录（`.agents`/`.claude`/`.codex`/`.gemini/config`），验证二次同步零写入与孤儿残留检出。

## 3. 四条铁律防线（严禁退化）
1. 预算/单次尝试防重派零退化；
2. 凭据脱敏（含多行折行）与证据不可变零退化；
3. 历史审计包/池进度冷恢复零退化；
4. **Windows + WSL Linux ext4 双平台全量 13/13 门禁 100% 全绿**。

## 4. 【强制】Harness 内部红队自检门禁（双平台实跑）
- **Windows (`C:\Temp\s6a\p5-audit`)**：跑通本仓全套 13 门禁（`verify-manifest`、`baseline-diff` 对比 `17b86c1b`、`ci-contract`、`scan --strict --no-slack`、`ruff`、`compileall`、双平台 `mypy`、全量离线 `pytest` 含七维 E2E），0 新增 `# type: ignore`、0 CRLF、`git status` 干净。
- **WSL Linux ext4（如 `/tmp/p5-audit-linux` 独立克隆）**：完整复跑全套 13 门禁与全量离线 `pytest`，0 failed。

## 5. 交付要求（严禁自行合入 `main`）
- **严禁合入本地 `main`**，严禁动主工作区！
- 汇报：分支名、HEAD SHA、Windows 与 WSL Linux 完整门禁计数，及 D1–D7 测试文件与结果对照表。
~~~~

---

## 卡 11（Wave 1）：`P5-11` — `industry-research` 七维离线真实 E2E 重构卡

> 复制下方 `~~~~text` 块内全部内容，直接粘贴给负责 `industry-research` 的外包 Harness。

~~~~text
# S6 Phase 5 施工卡：P5-11（`industry-research` 七维离线真实 E2E 体系）

## 0. 身份、仓位与冻结基线（开工前必验）
- **目标仓库**：`C:\Users\郑曾波\Projects\industry-research`（远端 `https://github.com/zhengcb81/industry-research.git`）
- **官方主线与冻结基线**：`origin/main` @ `28a247e740087bb09668081c80b222a4dbc290a9`
- **工作方式**：必须在**独立 git worktree + 新分支**（`C:\Temp\s6a\p5-ir`，分支 `codex/p5-11-ir-e2e-20261208`，`core.autocrlf=false`）中开发，严禁污染主工作区。开工前验证：
  `git fetch origin && git merge-base --is-ancestor 28a247e740087bb09668081c80b222a4dbc290a9 origin/main`
- **只读保护**：`tools/anti_trick_gate_spec/`（v2.0.0）只读禁止修改。

## 1. Phase 5 铁律与严禁偷懒红线
1. 全部七维 E2E 必须使用真实 CLI 子进程 + `127.0.0.1:0` `ThreadingHTTPServer` 替身（模拟 DeepSeek/LLM 接口）+ 隔离 `tmp_path`，**严禁用进程内 `monkeypatch`/`runpy` 代替真实 HTTP 与配置加载**。
2. 零外网、零真实 LLM 费用；零新增 `# type: ignore`；零 CRLF；零 `ratchet_baseline.json` 松弛。

## 2. 必须落地的“七维离线真实 E2E 矩阵”（全部纳入默认离线 CI）
1. **D1 主链正向与精确线协议**：通过真实 CLI 子进程走通 `deepseek_client → evaluate_company → report_generator → render/audit` 完整端到端链路，验证 `--model` 透传到 loopback 请求体、`evaluation_basis`/`recommendation_basis` 完整保留、输出报告原子落盘（含 bare filename `--output out.json`）。
2. **D2 启动期 / 坏配置前移失败**：非法环境变量、malformed `${...` 模板、损坏 YAML/JSON 配置，验证首次外部请求前（计数 == 0）fail-fast、落轮转日志、真实 `Path.home()` 零写入。
3. **D3 运行中强杀（`TerminateProcess`/SIGKILL）+ 冷恢复 + 幂等零重复**：
   - loopback 挂起时真实强杀子进程（0 孙进程残留）；
   - 冷恢复与幂等复查：验证已完成/已派发步骤外部请求增量 == 0、原状态保留、迟到旧子进程写隔离。
4. **D4 上游截断 / 损坏 / 畸形响应**：
   - loopback 返回 **HTTP 200 + 截断/畸形 JSON**（验证**绝不**误判为网络错触发额外 2 次付费重试！请求计数严格 == 1）；
   - HTTP 200 头后真实断流、损坏缓存/断行 JSONL；验证结构化报错且已保存结果完好。
5. **D5 日志 / 旁路 / 磁盘双失败韧性**：双只读日志目录下真实 CLI 保持业务退出码、`stdout` 协议纯净（绝不向 stdout 打错误）、标准 `logging` ↔ 轮转 JSONL 桥与 stderr 告警正常，32 类凭据 0 泄露。
6. **D6 Windows 原生语义专项**：
   - 原生 Windows 子进程树新增可见控制台窗口数 `== 0`；
   - 含 `#` / `%` / 长路径工作目录；
   - 真实双 OS 进程并发轮转日志；
   - `WinError 5` 目录直拒（symlink-safe `lstat`）+ `WinError 32` 原子替换重试 + 安全临时目录（无 CWE-377）。
7. **D7 洁净安装态（空目录 Wheel）与 4 套技能同步复验**：
   - 离线 wheel 安装到全新隔离 venv，在空目录 + `PYTHONPATH=""` 下运行全部 `[project.scripts]` 并走通隔离主链；
   - 在隔离临时根实跑技能安装器同步全部 4 套目录（`.agents`/`.claude`/`.codex`/`.gemini/config`，含 `config.yaml`/`checklist.md`/`templates/`），验证二次同步零写入与孤儿残留检出。

## 3. 四条铁律防线（严禁退化）
1. 单次付费请求防误重试与预算边界零退化；
2. 凭据脱敏与安全边界零退化；
3. 历史研究产物/反馈冷读零退化；
4. Windows + Linux 双平台全量离线 CI + `coverage` 100% 绿证。

## 4. 【强制】Harness 内部红队自检门禁
1. `verify-manifest` (`2.0.0`)、`baseline-diff`（对比 `28a247e7`）、`ci-contract`、`scan --strict --no-slack` 全过
2. `ruff` + `compileall` + 双平台 `mypy` → 0 errors
3. 全量离线 `pytest`（含七维 E2E）→ 0 failed；0 新增 `# type: ignore`；0 CRLF
4. 推送分支、开 PR 至 `main`，触发并等待 **CI（`workflow_dispatch` + `pull_request`）双平台全绿**。

## 5. 交付要求（严禁自行合入）
- **严禁合并 PR**！
- 汇报：分支名、HEAD SHA、PR URL、绿色 CI Run ID，及 D1–D7 测试文件与结果对照表。
~~~~

---

## 卡 12（Wave 1）：`P5-12` — `MeetingConverter` 七维离线真实 E2E 重构卡

> 复制下方 `~~~~text` 块内全部内容，直接粘贴给负责 `MeetingConverter` 的外包 Harness。

~~~~text
# S6 Phase 5 施工卡：P5-12（`MeetingConverter` 七维离线真实 E2E 体系）

## 0. 身份、仓位与冻结基线（开工前必验）
- **目标仓库**：`C:\Users\郑曾波\Projects\MeetingConverter`（远端 `https://github.com/zhengcb81/MeetingConverter.git`）
- **官方主线与冻结基线**：`origin/master` @ `536acb72884c45b57df896370638b5e3aaea4d1c`
- **工作方式**：必须在**独立 git worktree + 新分支**（`C:\Temp\s6a\p5-mc`，分支 `codex/p5-12-mc-e2e-20261208`，`core.autocrlf=false`）中开发，严禁污染主工作区。开工前验证：
  `git fetch origin && git merge-base --is-ancestor 536acb72884c45b57df896370638b5e3aaea4d1c origin/master`
- **只读保护**：`tools/anti_trick_gate_spec/`（v2.0.0）只读禁止修改。

## 1. Phase 5 铁律与严禁偷懒红线
1. 全部七维 E2E 必须使用真实 CLI 子进程 + `127.0.0.1:0` `ThreadingHTTPServer` 替身（模拟翻译 API）+ 隔离 `tmp_path`（可构造真实本地替身可执行 `ffprobe`/音频夹具），**严禁用进程内 `monkeypatch`/`runpy` 代替真实子进程与 HTTP 边界**。
2. 零外网、零真实付费；零新增 `# type: ignore`；零 CRLF；零 `ratchet_baseline.json` 松弛；跨进程确定性哈希（`PYTHONHASHSEED=1` vs `2`）零退化。

## 2. 必须落地的“七维离线真实 E2E 矩阵”（全部纳入默认离线 CI）
1. **D1 主链正向与精确线协议**：通过真实 CLI 子进程走通音频探测/分段/转录输出/分段翻译（经本地 loopback 翻译服务）→ 最终产物落盘与 `company_manager` 管理入口，验证 CLI 参数优先于 `config.json` 且输出格式精确。
2. **D2 启动期 / 坏配置前移失败**：损坏/非法 `config.json`（fail-closed，绝不静默关闭翻译）、非法环境变量、缺失输入文件，验证首次外部请求前（计数 == 0）非 0 退出、落轮转日志、真实 `Path.home()` 零写入。
3. **D3 运行中强杀（`TerminateProcess`/SIGKILL）+ 冷恢复 + 幂等零重复**：
   - `ffprobe` 超时或翻译 loopback 挂起时真实强杀子进程（0 孙进程残留）；
   - 单段翻译失败或强杀后断点续跑：**保留已付费/已完成的前段译文，冷恢复后已翻译段外部请求增量严格 == 0**，仅补未完成段。
4. **D4 上游截断 / 损坏 / 畸形响应**：
   - loopback 返回 HTTP 200 头后真实断流、截断/畸形 JSON、坏音频导致 `ffprobe` 非 0 退出、损坏 checkpoint/断行 JSONL 追加；验证抛出准确结构化异常且已有译文不丢失。
5. **D5 日志 / 旁路 / 磁盘双失败韧性**：双只读日志目录下真实 CLI 保持业务退出码（`company_manager`/`compare_engines` 失败绝不打 stdout 返 0）、stderr 保留脱敏异常消息与尾栈、32 类凭据（含 `api_key=`/`secret=`/`Bearer`/`Basic`）0 泄露。
6. **D6 Windows 原生语义专项**：
   - 原生 Windows 子进程树新增可见控制台窗口数 `== 0`；
   - 含 `#` / `%` / 空格 / 长路径音视频与输出目录；
   - 真实双 OS 进程并发轮转日志（含 `os.fsync`）；
   - `WinError 5` 目录直拒（symlink-safe `lstat`）+ `WinError 32` 原子替换重试。
7. **D7 洁净安装态（空目录 Wheel）全入口复验**：构建离线 wheel 安装到全新隔离 venv，在空目录 + `PYTHONPATH=""` 下真实启动全部 `[project.scripts]` 并走通隔离主链。

## 3. 四条铁律防线（严禁退化）
1. 已付费前段译文保全与防重发零退化；
2. 凭据脱敏与安全边界零退化；
3. 历史转录/翻译断点冷恢复零退化；
4. Windows + Linux 双平台全量离线 CI 100% 绿证。

## 4. 【强制】Harness 内部红队自检门禁
1. `verify-manifest` (`2.0.0`)、`baseline-diff`（对比 `536acb72`）、`ci-contract`、`scan --strict --no-slack` 全过
2. `ruff` + `compileall` + 双平台 `mypy` → 0 errors
3. 全量离线 `pytest`（含七维 E2E）→ 0 failed；0 新增 `# type: ignore`；0 CRLF
4. 推送分支、开 PR 至 `master`，触发并等待 **CI（`workflow_dispatch` + `pull_request` + `push`）双平台全绿**。

## 5. 交付要求（严禁自行合入）
- **严禁合并 PR**！
- 汇报：分支名、HEAD SHA、PR URL、绿色 CI Run ID，及 D1–D7 测试文件与结果对照表。
~~~~

---

## Wave 2（总控保留，不外包）：`P5-CROSS` — 跨仓公共链总验收与 W12 恢复前置

待 Wave 1 全部 **12/12 仓** 经总控独立只读对抗审查并合入各自官方主线后，由总控亲自执行：
1. 在 `company-wiki` 经 `.github/workflows/source-system.yml` 实跑绑定最新 Phase-5 主干 SHA 的 `CWP ↔ RF ↔ FF ↔ ET` 双平台（Ubuntu + Windows）跨仓公共链回归；
2. 实跑 `CWP ↔ StockWiki`（`test_public_canonical_browser.py`）、`StockWiki ↔ IQS`（`test_g2b_iqs_cli.py`）、`StockQA ↔ StockWiki ↔ IQS ↔ Dashboard` 跨仓公开接缝组合回归；
3. 复核 `python scripts/config_doctor.py` 健康与全生态 12 仓主干 SHA 绑定总账，签发 **S6 Phase 5 结案报告**；
4. 切换回 **W12 药明康德**业务循环（从原检查点接续，继续保留原 `/8` 未知费用与作业号）。
