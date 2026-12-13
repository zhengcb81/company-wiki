# Progress Log — 全 12 模块深度审查与综合整改规划

## 2026-12-13　Branch C（214 家 400 天 OS 级后台补抓）+ Branch D（全生态 12 仓三波次冗余门禁清理、下载提速与仪式拆除）100% 闭环 🎉

在 S6 与 3 公司定时试点闭环后，完成 **Branch C**（下载门禁精简 + 214 家全池 400 天 OS 级静默后台补抓上线）与 **Branch D**（全生态 12 仓三波次冗余门禁清理、下载 5–10× 提速与研究/看板/阅读仪式拆除），**全部 4 条核心安全底线（顶层付费/LLM 成本护栏、原件不可变 + SHA-256 去重、零凭据/路径泄露、发行人身份与历史 PIT `published <= as_of`）100% 保留**，所有改动仓均经独立只读对抗审查至 `ACCEPTED`（0 P0 / 0 P1）：

- **Branch C（下载卡点精简 + 214 家 400 天 OS 级后台补抓上线）**：
  - `company-wiki` [PR #70](https://github.com/zhengcb81/company-wiki/pull/70)（`68bae3155`，R2 `ACCEPTED`，3 套 CI 全绿）合并 7 项下载门禁简化，并把 `filing-fetch` 实时调度配置切至主仓 `tools/`（告别冻快照），扩池至 `all-tracked-companies`（**214 家**：CN 203 / HK 3 / US 8，Alphabet 仅 `GOOG`），按用户授权放宽 `lookback_days=400`、`backlog_enabled=false`、`transcripts_enabled=false`、`max_cost_usd="0"`（revision 9）。
  - Windows 计划任务 `\FilingFetch-ScheduledRefresh-Pilot`（`pythonw.exe`，开机 + 每 30 分钟静默后台运行，不依赖任何 agent/harness）：`State=Ready`、`LastTaskResult=0`、`Missed=0`；截至 2026-12-13 11:56 已自动发现 **`211 / 214` 家 / `829` 份历史财报候选**（`watermarks: 594`，花费 `$0.00`，0 `unsupported_sec_form`），下一周期（12:14）自动转入免费下载与本地阅读。详细日志见 [Branch C 进度](../branch-c-gate-simplification-and-full-refresh-2026-12-12/progress.md)。
- **Branch D — Wave D1（7/7 仓统一拆除 `anti_trick_gate_spec --no-slack` 与重型 CI 仪式，净减 11,523 行）**：
  - 全部 7 仓统一收敛为 `ruff + mypy + pytest + secret/redaction 扫描`（审计拦截修复 9 个 P0/P1）：`company-wiki@9a9963afd`、`revenue-forecast@3910ce8a`、`invest-quick-scan@3e0afd9`、`revenue-forecast-audit@218fb83e`（本地）、`StockWiki@1d0a3fc`（本地）、`StockQAbyLLM@da22344`、`investment-dashboard@60d64e9`。
- **Branch D — Wave D2（4/4 仓下载与后台采集提速 + 补齐残余下载卡点）**：
  - `dayu-agent@8304db2`（本地，SEC 429/503 冷却 600s→≤30s；CN/HK 默认 0 `HEAD`）、`filing-fetch@15aad44`（Windows 直启提速 2.34×、看门狗 ≥1800s、超窗跳过不毒 watermark、免费本地批量阅读）、`company-wiki@3710b2c7d`（未 pin 下载免无关噪声阻断、默认下载上限 16→100 MiB、实时读 `publication_date_unknown` 补齐）、`StockInfoDLSimple@2dc55a4`（静态版本号、健康 CLI 零热路径 `fsync`/收件箱、O(1) 日志、尊重 `discovery_since_date`、隔离 `orgId` 缓存、短重试）。
  - 实盘基准（`CN 000002` 3 品类）：发现墙钟 `11.3s → 5.8s`（adapter `8.63s → 3.75s`，**2.3× 提速**）、流量 `79,809 B → 495 B`（**减少 161×**）。
- **Branch D — Wave D3（9/9 仓研究/看板/阅读链路拆仪式、解版本锁、去微上限）**：
  - `revenue-forecast-audit@eb9739f`（本地，R1）、`revenue-forecast@a6c41aa7`（R2）、`invest-skills@ba41522`（R2）、`StockWiki@9abe1a7`（本地，R2）、`StockQAbyLLM@784edbc`（R2）、`company-wiki@6888ef967`（R2）、`earnings-transcripts@605f881`（R3）、`investment-dashboard@71a5021`（R2）、`invest-quick-scan@0d84532`（R2）。
- **Stage D4 终验卫生**：全部 12 仓位于官方主线，`C:\Temp\d1`/`d2`/`d3` 全部清空归零，`scripts/config_doctor.py` 返回 `OK`（`config/source_catalog.yaml` 0 diff）。详细分波总账见 [Branch D 进度](../branch-d-ecosystem-gate-cleanup-2026-12-12/progress.md)。

## 2026-12-12　三市场定时文档刷新试点升级与跨仓根修（`PR #68` + `PR #69`）全闭环 ✅

将本机 Windows 计划任务 `\FilingFetch-ScheduledRefresh-Pilot`（3 公司免费试点：`300750` 宁德时代 CN、`00700` 腾讯控股 HK、`MSFT` 微软 US，`max_cost_usd="0"`）从 11-26 历史运行快照（`sr-cwp-4154161d`）全面升级至 `company-wiki@master@d18a063f1`，并在真实运行中连续挖出并根修 6 项跨模块生产缺陷（含影响全库 209 家公司 / 1,287 份财报数据集的静默阻断）：

- **`company-wiki` [PR #68](https://github.com/zhengcb81/company-wiki/pull/68)（`master@1d4c95a41`，Round-1 独立对抗审查 `ACCEPTED`，分片双平台 CI [Run 48884447150](https://github.com/zhengcb81/company-wiki/actions/runs/48884447150) 28/28 全绿）**：
  1. `adapter_process.py::_page()`：归一化 `StockInfoDLSimple` 的结构化 `coverage: dict`，修复全部 CN `discover-incremental` 因 `TypeError: unhashable type: 'dict'` 崩溃。
  2. `_atomic_file.py::atomic_output()`：以有界 32 次 `_open_stage_file()` 替换 `tempfile.NamedTemporaryFile`，消除 Windows Low-IL `dayu-agent/.venv/Scripts/python.exe` 写 Medium 目录反馈时触发 `TMP_MAX` 死循环超时（US `MSFT` 发现由 124s 超时降至 24.2s）。
- **`company-wiki` [PR #69](https://github.com/zhengcb81/company-wiki/pull/69)（`master@d18a063f1`，Round-2 独立对抗审查 `ACCEPTED`，分片双平台 CI [Run 48959186696](https://github.com/zhengcb81/company-wiki/actions/runs/48959186696) 28/28 + PR CI [Run 48959191465](https://github.com/zhengcb81/company-wiki/actions/runs/48959191465) Win/Ubuntu + 跨仓 `source-system.yml` [Run 48961466013](https://github.com/zhengcb81/company-wiki/actions/runs/48961466013) 全绿）**：
  1. **美股 `quarterly_report`（10-Q）口径补齐**：`sec_primary_document_kind('10-Q'|'10-QT') -> 'quarterly_report'`，`sec_original` / `requires_fiscal_scope` / `verify_primary_scope` / `_scope_matches` / `resolver.filing_identity_tokens` 全链路支持（同时保持通用 `regulatory_filing` 查询兼容）。
  2. **非定期 SEC HTML 与 EDGAR XML 原生字节证明**：`8-K`、`DEF 14A`、`6-K` 及 `SC 13G`/`13D`/Form 4 XML（覆盖 16 家美股 `dayu_portfolio` 历史文件）支持原生字节验证排除，并附加定期词表拒绝、ASCII CIK 正则校验、DTD/UTF-16 拒绝等 fail-closed 防护。
  3. **第三方财报数据集归属（解除全库 209 家公司 / 1,287 份 `financial_statement_dataset` JSON 阻断）**：`CanonicalSourceWriter._record_third_party_dataset_capture` 写入 canonical `source-facts` 断言；`canonical_scope` 通过 `financial_statement_versions` 只读表授予既有历史数据集 `historical-third-party-dataset` 非相关排除权限（永不伪造正向 `MATCH`）。
  4. **同证券别名非相关排除**：`scope_relatedness` 对 `(market, security_id)` 精确匹配但 `entity` 为别名（如 `Microsoft` vs `MICROSOFT CORP`、`腾讯控股` vs `騰訊控股`）仅允许排除 `NOT_RELEVANT`、不伪造 `MATCH` 且不外借 `known_identity`。
- **试点部署升级与现网端到端实测验真（`max_cost_usd="0"`）**：
  - 不可变运行快照升级至 `.runtime/sr-cwp-d18a063f`（1,105 文件，22,970,499 字节），同步更新 `filing-fetch/.ff_jobs/scheduled/deployment/{company_wiki.json,source_acquisition.yaml,pilot-release.json}`（`discovery/acquisition` 超时 180s，`tick_seconds` 480s）。
  - 为 `companies/MICROSOFT CORP/raw/other/...EX-99.1.htm` 历史手工附件补登规范 `source-facts` 断言（`sa-753db841fd3c45448b1fb0e6b11e9784`）。
  - **真实免费下载 + 本地阅读**：
    - HK `00700`（腾讯 2026 Q3，`hkexnews:12416824`）：经 `sr-20261212T111500Z-22d2385fab` 实下入库 `a66964468491e2e5...pdf`（962,682 bytes）并完成本地阅读（`sr-read-bc17ab0514fa1911debdeb19`，`read: 1`，`narrative_read_results: visible`，`cost_usd: "0"`，`tokens: 0`）。
    - US `MSFT`（微软 FY2027 Q1 10-Q，`sec:0001193125-26-436133`）：两轮有界 `local_prepare` 固化 29 份历史 SEC 断言后，31s 完成真下载入库 `25e14a6462162578...html`（5,482,976 bytes，`cost_usd: "0"`）。
    - 电话会任务 `ffjob-e707b09cb67a` 按预期返回 `provider_entitlement_required`（FMP 免费档无转录权限，零付费）。
  - **三市场零重复下载复用终验**（`fetch_filing.py --source-ref-v2 --allow-download`）：CN `300750` FY2024（`downloads: 0`）、HK `00700` Q3 2026（`downloads: 0`）、US `MSFT` Q1 FY2027（`downloads: 0`）全部返回 `rc=0 / source_candidate`。
  - **计划任务与卫生复原**：`state.json` 已通过 `configure`（`revision: 7`）切回原每周一 `07:30 Europe/London`（`next_due_at: 2026-12-14T07:30:00Z`）；Windows 计划任务 `\FilingFetch-ScheduledRefresh-Pilot` 状态 `Ready`、`LastTaskResult: 0`、`NumberOfMissedRuns: 0`；`scripts/config_doctor.py` 返回 `OK`，主仓与临时工作树全部清零。

## 2026-12-11　`P0-12` 全生态 12 仓历史 Worktree / 本地分支 / `C:\Temp\s6a` 零误删大扫除闭环 ✅

遵循「零数据丢失 + 先扫生产锚定（live pin）再分批清理」原则，扫描全部 12 仓（含 `earnings-transcripts/earnings-transcripts` 与 `StockInfoDLSimple/v2-clean-rewrite` 嵌套 git 根）、Windows 计划任务、F4 `settings.json` 与 Dashboard `config/*.local.json`，锁定 11 个在用 live-pinned worktree 与 `codex/dashboard-rf-b37-release` 锚定分支后完成全量安全清理：

- **全 12 仓 Worktree**：**`217 → 48`（净清 169 个，-77.9%）** — 清除 51 个失踪 prunable 注册 + 87 个洁净已合并 worktree + 18 个 `C:\Temp\s6*` 已完工 S6 临时 worktree + 8 个补丁等效 `PATCH-EQ(0)` worktree + 5 个纯 CRLF/`.mimosa` 假脏已合并 worktree；**保留的 48 个全部为受保护项**（11 个在用 live-pinned F4/Dashboard worktree + 10 个含真实未提交笔记/改动的 dirty-merged + 27 个历史未合并 worktree）。
- **全 12 仓本地分支**：**`864 → 118`（净清 746 条，-86.3%）** — 删除 694 条严格已合并分支（`merge-base --is-ancestor == 0`）+ 52 条补丁 100% 已合入分支（`git cherry == 0`）；保留 10 条被保留工作树占用的已合并分支 + 108 条独有未合并/锚定分支；**零 stash 被删**。
- **`C:\Temp\s6a` 与 `C:\Temp\s6`**：**`1,918 → 0`（100% 清零）**（1,429 个散文件 + 440 个非 git 临时目录 + 19 个未注册 S6 git 目录 + 18 个注册 S6 worktree + 6 个只读 ACL 残留目录 + 2 个无 git 真孤儿目录）。
- **清理后健康验真**：12/12 仓均处于官方主线分支；**11/11 在用 live-pinned worktree 100% 完好**；**F4 `settings.json` 76/76 实时路径零缺失**；`scripts/config_doctor.py` 返回 `OK`（`config/source_catalog.yaml` 0 diff）。

## 2026-12-11　Pre-W12 卫生项 #1（4×4 全局技能同步）+ Branch B（6 仓多市场三表覆盖与 StockWiki 未合入支线）全闭环 🎉

继 S6 全阶段收官后，按用户指令依次完成 **Pre-W12 卫生项 #1**（4 套全局技能 4 目标重同步 + `filing-fetch/config/FMP_API_KEY.txt` `.gitignore` 保护 `79054ea`）及 **Branch B（全部 6 仓）** 的深度侦察、隔离 worktree 实施、独立只读对抗审查（多轮拦截并根修 3 处真实 P1 与 2 处 P2）、双平台 CI 绿证与跨仓实机验真：

### 1. Branch B 六仓收口总账（6 / 6 ✅）

| 支线 | 仓库 | 官方主线 HEAD | PR / 合并方式 | 独立对抗审查 | 关键交付与验证 |
| --- | --- | --- | --- | --- | --- |
| **B1** | `company-wiki` | `master@f07d5a6c4` | [PR #67](https://github.com/zhengcb81/company-wiki/pull/67) | Round-2 `ACCEPTED`（0 P0/0 P1/0 P2；一轮拦下 SEC sidecar ID 不一致与 429/403 缓存误报 `no_data`） | HK (`eastmoney_hk`) + US (`sec_edgar_xbrl`) 多市场三表全链路接线（零 `AT-06`/`AT-07`/环）+ SZSE `"302"` 前缀修复（`302132`）；28/28 生产原件字节重解析一致；[CI 48669308736](https://github.com/zhengcb81/company-wiki/actions/runs/48669308736) Win+Ubuntu 全绿；`config_doctor.py` OK |
| **B2** | `filing-fetch` | `main@38a097f` | [PR #36](https://github.com/zhengcb81/filing-fetch/pull/36) | Round-1 `ACCEPTED`（含与 B1 CWP 线级契约对测） | `ff_statement_usecase.py` 放开 `SUPPORTED_MARKETS = ("CN", "US", "HK")` + `SKILL.md` & 测试更新；6 个一次性 `tools/ff_*_statements_*.py` 迁出至 `docs/handoffs/_archived-oneoff-tools-20261210/`；[CI 48667714456](https://github.com/zhengcb81/filing-fetch/actions/runs/48667714456) 双平台全绿；4 处全局技能再同步二次零写 |
| **B3** | `StockWiki` *(本地单仓)* | 本地 `master@2f2eeac` | 本地 `--ff-only`（保留全部生产 `data/**.sqlite` 与 `wiki/`） | Round-2 `ACCEPTED`（一轮拦下 `STOCKWIKI_LIVE_WORKSPACE` `config_dir` 漂移 P1） | Track SW-A (`issuer_metric_scope`) + SW-B (`admin_identity_change`) 按 S6 `cli_entries` 规范重构（16 公开入口全过 wheel 测试）+ 3 份交接包与 PWF 文档；Win 349 文件质量门禁 + WSL Linux 88 passed + 主仓 live E2E 1 passed |
| **B4** | `invest-quick-scan` | `master@b7f6998` | [PR #43](https://github.com/zhengcb81/invest-quick-scan/pull/43) | Round-1 `ACCEPTED`（0 P0/0 P1） | 合入 `codex/historical-roster-20261128` 历史退市/合并名单修正证据（`688555`/`002013`，214 active + 2 logically_removed）并清理旧分支；[CI 48665346664](https://github.com/zhengcb81/invest-quick-scan/actions/runs/48665346664) 全绿 |
| **B5-1** | `investment-dashboard` | `main@ddba782` | [PR #20](https://github.com/zhengcb81/investment-dashboard/pull/20) | Round-1 `ACCEPTED`（0 P0/0 P1） | 14 份 `D00` 调度记录 + 14 张 `owner-requests` 卡片纯 LF 归档（`DASH-G12` 已在 S6 解除 CN/非日历财年硬编码）；[CI 48665362214](https://github.com/zhengcb81/investment-dashboard/actions/runs/48665362214) 全绿 |
| **B5-2** | `revenue-forecast` | `main@63870d83` | [PR #21](https://github.com/zhengcb81/revenue-forecast/pull/21) | Round-1 `ACCEPTED`（0 P0/0 P1） | 按 `a00211ee` 策略规范化落盘 12/5–6 `assurance/runs/*` 台账（纯 LF + 规范 JSON，`delivery/*` 完整保留）；[CI 48665381245](https://github.com/zhengcb81/revenue-forecast/actions/runs/48665381245) 全绿 |

### 2. Branch B 跨仓实机终验结果（全部基于最新主干 ✅）

- **`Source system integration`（`.github/workflows/source-system.yml`）**：[Run 48863009887](https://github.com/zhengcb81/company-wiki/actions/runs/48863009887)（`company-wiki@f07d5a6c4` + `filing-fetch@38a097f` + `revenue-forecast@63870d83` + `earnings-transcripts@afc3927`）**Ubuntu + Windows 双平台 `Verified release 6ef977f5456830eb...` 全部通过**。
- **全局 `filing-fetch` 技能 → `company-wiki@f07d5a6c4` 生产库零网络只读三表实机回放**（`~/.agents/skills/filing-fetch/scripts/fetch_statements.py`，空 `PYTHONPATH`，`COMPANY_WIKI_NETWORK=blocked`）：
  - CN：`300750` (`complete`, `12/12/12`, `CNY`, `2025-12-31`)、`688012` (`partial`, `1/1/1`, `CNY`, `2025-12-31`)
  - HK：`00700` (`complete`, `25/25/25`, `CNY`, `2025-12-31`)、`09988` (`complete`, `10/10/10`, `CNY`, 非日历财年 `2026-03-31`)
  - US：`MSFT` (`complete`, `58/20/19`, `USD`, `2026-06-30`)、`SNOW` (`complete`, `8/9/8`, `USD`, `2026-01-31`)、`NVO` (`complete`, `7/8/7`, `DKK`, `2025-12-31`)
  - 生产 `catalog.sqlite3` `mtime` 零变化（`1795847732836267500`）。
- **`company-wiki@f07d5a6c4 ↔ StockWiki@2f2eeac`**：`tests/contract/test_public_canonical_browser.py` **61 passed**。
- **`StockWiki@2f2eeac ↔ invest-quick-scan@b7f6998`**：`tests/e2e/test_g2b_iqs_cli.py` **19 passed**。
- **配置与工作区卫生**：`scripts/config_doctor.py` OK，6 个 Branch-B worktree（`C:\Temp\s6a\b1-*..b5-*`）全部清理归零。

## 2026-12-09　S6 Phase 5 全生态 12 仓七维离线真实 E2E 矩阵（12/12）+ `P5-CROSS` 跨仓总验收全闭环（S6 全面收官 🎉）

全生态 **12 个仓库（Wave 1：`P5-01 ~ P5-12`）** 均已完成七维离线真实 E2E 体系（D1 主链正向与精确线协议、D2 启动期/坏配置前移失败、D3 运行中强杀+0 孙进程残留+冷恢复零重复+迟到子进程隔离、D4 上游截断/损坏/畸形响应、D5 日志/旁路/磁盘双失败韧性与 32 类凭据零泄露、D6 Windows 原生零新增可见控制台窗口/`#`/`%`/长路径/真双 OS 进程并发轮转/`WinError 5/32`、D7 洁净空目录安装态 Wheel + 4 套技能同步复验）。

全部 12 仓均经**总控独立只读对抗审查（多轮拦截空壳断言、假强杀、Win32 句柄结构体错位、未缩进转义换行过度脱敏、`build/` 污染等真实 P0/P1 缺陷）直至全部 `ACCEPTED`（0 P0 / 0 P1）**，并通过 **Windows + Linux 双平台全量离线 CI 绿证** 后合入各自官方主线，全部临时 worktree 与特性分支已清理。随后完成 **Wave 2（`P5-CROSS`）** 跨仓公开链总验收。

### 1. Phase 5 全 12 仓收口总账（12 / 12 ✅）

| 卡号 | 模块 | 官方主线 HEAD | PR / 合并方式 | 独立对抗审查 | 双平台全量离线验证 |
| --- | --- | --- | --- | --- | --- |
| **P5-01** | `StockQAbyLLM` | `master@49f260e` | [PR #40](https://github.com/zhengcb81/StockQAbyLLM/pull/40) | Round-1 `ACCEPTED`（0 P0/0 P1） | CI [48322409051](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/48322409051)/[48136026370](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/48136026370) + Wheel [48322414125](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/48322414125)/[48135982699](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/48135982699) + Docs [48135982789](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/48135982789) 5/5 GREEN |
| **P5-02** | `company-wiki` | `master@970ae25dd` | [PR #66](https://github.com/zhengcb81/company-wiki/pull/66) | Round-2 `ACCEPTED`（0 P0/0 P1） | [48328733711](https://github.com/zhengcb81/company-wiki/actions/runs/48328733711)（28/28）+ PR [48328538967](https://github.com/zhengcb81/company-wiki/actions/runs/48328538967) 全绿；`config_doctor.py` OK |
| **P5-03** | `StockWiki` *(本地单仓)* | 本地 `master@3386c21` | 本地 `--ff-only`（保留 8 项在途改动） | Round-2 `ACCEPTED`（0 P0/0 P1） | Win 60/60 P5 E2E + `run_quality_gate.py` + WSL Linux ext4 60/60 全绿 |
| **P5-04** | `revenue-forecast` | `main@b3ec1756` | [PR #20](https://github.com/zhengcb81/revenue-forecast/pull/20) | Round-2 `ACCEPTED`（0 P0/0 P1） | [48324761692](https://github.com/zhengcb81/revenue-forecast/actions/runs/48324761692) + PR [48324677306](https://github.com/zhengcb81/revenue-forecast/actions/runs/48324677306) 双平台+`coverage` 全绿 |
| **P5-05** | `investment-dashboard` | `main@e74785f` | [PR #19](https://github.com/zhengcb81/investment-dashboard/pull/19) | Round-2 `ACCEPTED`（0 P0/0 P1） | [48325057560](https://github.com/zhengcb81/investment-dashboard/actions/runs/48325057560) + PR [48324936791](https://github.com/zhengcb81/investment-dashboard/actions/runs/48324936791)（50 P5 E2E + Vitest）全绿 |
| **P5-06** | `invest-quick-scan` | `master@6ec667f` | [PR #42](https://github.com/zhengcb81/invest-quick-scan/pull/42) | Round-2 `ACCEPTED`（0 P0/0 P1） | [48330517389](https://github.com/zhengcb81/invest-quick-scan/actions/runs/48330517389) + PR [48330536680](https://github.com/zhengcb81/invest-quick-scan/actions/runs/48330536680) 双平台+`coverage` 全绿 |
| **P5-07** | `filing-fetch` | `main@82402ec` | [PR #35](https://github.com/zhengcb81/filing-fetch/pull/35) | Round-2 `ACCEPTED`（0 P0/0 P1） | [48325371347](https://github.com/zhengcb81/filing-fetch/actions/runs/48325371347) + PR [48325287601](https://github.com/zhengcb81/filing-fetch/actions/runs/48325287601) 双平台全绿 |
| **P5-08** | `earnings-transcripts` | `main@afc3927` | [PR #17](https://github.com/zhengcb81/earnings-transcripts/pull/17) | Round-1 `ACCEPTED`（0 P0/0 P1） | [48290059680](https://github.com/zhengcb81/earnings-transcripts/actions/runs/48290059680) + PR [48291345555](https://github.com/zhengcb81/earnings-transcripts/actions/runs/48291345555) 双平台全绿 |
| **P5-09** | `StockInfoDLSimple` | `v2-clean-rewrite@d0f7584` | [PR #17](https://github.com/zhengcb81/StockInfoDownloader/pull/17) | Round-2 `ACCEPTED`（0 P0/0 P1） | [48327138282](https://github.com/zhengcb81/StockInfoDownloader/actions/runs/48327138282) + PR [48327151699](https://github.com/zhengcb81/StockInfoDownloader/actions/runs/48327151699) 双平台全绿 |
| **P5-10** | `revenue-forecast-audit` *(本地单仓)* | 本地 `main@7cb262e` | 本地 `--ff-only`（保留 3 份 `r4` 文档） | Round-2 `ACCEPTED`（0 P0/0 P1） | Win 13/13 门禁 1,122 passed + WSL Linux ext4 13/13 门禁 1,122 passed |
| **P5-11** | `industry-research` | `main@0c6303d` | [PR #15](https://github.com/zhengcb81/industry-research/pull/15) | Round-1 `ACCEPTED`（0 P0/0 P1） | [48271776644](https://github.com/zhengcb81/industry-research/actions/runs/48271776644) + PR [48271518288](https://github.com/zhengcb81/industry-research/actions/runs/48271518288) 双平台全绿 |
| **P5-12** | `MeetingConverter` | `master@2b5544e` | [PR #15](https://github.com/zhengcb81/MeetingConverter/pull/15) | Round-2 `ACCEPTED`（0 P0/0 P1） | [48328725833](https://github.com/zhengcb81/MeetingConverter/actions/runs/48328725833) + PR [48328743079](https://github.com/zhengcb81/MeetingConverter/actions/runs/48328743079) 双平台全绿 |

### 2. Wave 2（`P5-CROSS`）跨仓公开链终验结果（全部基于最新主干 ✅）

- **`Source system integration`（`.github/workflows/source-system.yml`）**：[Run 48333669780](https://github.com/zhengcb81/company-wiki/actions/runs/48333669780) 在最终 Phase-5 主干组合（`company-wiki@970ae25dd` + `revenue-forecast@b3ec1756` + `filing-fetch@82402ec` + `earnings-transcripts@afc3927`）上 **Ubuntu + Windows 双平台 `Verified release 3bfed376be662a7c...` 全部通过**。
- **`company-wiki@970ae25dd ↔ StockWiki@3386c21` 公开规范浏览器接缝**：`tests/contract/test_public_canonical_browser.py`（`CWP_SW_CHECKOUT`）实跑 **61 passed**（109.54s，临时目录已清理）。
- **`StockWiki@3386c21 ↔ invest-quick-scan@6ec667f` G2b 身份协议 CLI 接缝**：`tests/e2e/test_g2b_iqs_cli.py`（`IQS_G2B_IQS_ROOT`）实跑 **19 passed**（12.74s）。
- **配置卫生**：`python scripts/config_doctor.py` 返回 `OK: config\source_catalog.yaml healthy`；全 12 个 `C:\Temp\s6a\p5-*` worktree 均已清理完毕。
- **主线就绪状态**：**S6 全阶段（Phase 0 – Phase 5）100% 正式收官**，现已具备恢复 **W12 药明康德**业务循环的前置条件（继续保留原 `/8` 未知费用与作业号）。外包施工卡结案台账见 [phase5-outsource-workcards-20261208.md](phase5-outsource-workcards-20261208.md)。

## 2026-12-08　S6 Phase 4 全生态 12 仓硬编码清零、Typed Settings 与原子 I/O 统一全闭环（12/12）

全生态 **12 个仓库（P4-01 ~ P4-12）** 均已完成硬编码/个人路径/隐式同级目录猜测清零、惰性 `Path.home()` 与 PEP 562 `__dir__()`、零死变量 Typed `Settings.from_env()`（拒绝非 `str` / `bool` / `NaN`/`Inf` / `10**400` `OverflowError` / Unicode 数字 / 下划线 / >4300 位超限整数）、统一原子写入（symlink-safe `lstat` 目录直拒 + 写前重试边界校验 + `finally: suppress(OSError)` 清理不掩盖原异常 + `.tmp` 暂存）、严格 JSON 解析与全仓双平台 `mypy`/`ruff`/`anti-trick` 零增量 `# type: ignore` 门禁。每仓均经**独立只读对抗审查多轮把关至 `ACCEPTED`（0 P0 / 0 P1）** 与 **Windows + Linux 双平台全量离线 CI 绿证** 后合入各自官方主线，本地主仓已同步，全部临时 worktree 与特性分支已清理。

### 1. Phase 4 全 12 仓收口总账（12 / 12 ✅）

| 卡号 | 模块 | 官方主线 HEAD | PR / 合并记录 | 独立对抗审查 | 双平台全量离线验证 |
| --- | --- | --- | --- | --- | --- |
| **P4-01** | `StockQAbyLLM` | `master@d5039e7` | [PR #39](https://github.com/zhengcb81/StockQAbyLLM/pull/39) | Round-3 `ACCEPTED`（0 P0/0 P1） | CI [48038393430](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/48038393430) + PR [48038406615](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/48038406615) + Wheel [48038398686](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/48038398686)/[48038406790](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/48038406790) + Docs [48038406617](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/48038406617) 全部 GREEN |
| **P4-02** | `company-wiki` | `master@551dc5c57` | [PR #65](https://github.com/zhengcb81/company-wiki/pull/65) | Round-1 `ACCEPTED`（0 P0/0 P1） | [48039957393](https://github.com/zhengcb81/company-wiki/actions/runs/48039957393) + PR [48039970243](https://github.com/zhengcb81/company-wiki/actions/runs/48039970243) 双平台全绿；`config/source_catalog.yaml` 0 diff，`config_doctor.py` OK |
| **P4-03** | `StockWiki` *(本地单仓)* | 本地 `master@eb05542` | 本地 `--ff-only` 并线（保留 8 项在途改动） | Round-2 `ACCEPTED`（0 P0/0 P1） | Win 2,583/2,583 + WSL Linux ext4 2,569/2,569 + 双平台 `mypy` 343 files 0 error |
| **P4-04** | `revenue-forecast` | `main@9ee76143` | [PR #19](https://github.com/zhengcb81/revenue-forecast/pull/19) | Round-3 `ACCEPTED`（0 P0/0 P1） | [48070895987](https://github.com/zhengcb81/revenue-forecast/actions/runs/48070895987) + PR [48070910996](https://github.com/zhengcb81/revenue-forecast/actions/runs/48070910996) 双平台+`coverage` 全绿 |
| **P4-05** | `investment-dashboard` | `main@419e676` | [PR #18](https://github.com/zhengcb81/investment-dashboard/pull/18) | Round-2 `ACCEPTED`（0 P0/0 P1） | [48035675785](https://github.com/zhengcb81/investment-dashboard/actions/runs/48035675785) + PR [48035686375](https://github.com/zhengcb81/investment-dashboard/actions/runs/48035686375)（2,064 Python + 378 Vitest）全绿 |
| **P4-06** | `invest-quick-scan` | `master@2d3b636` | [PR #41](https://github.com/zhengcb81/invest-quick-scan/pull/41) | Round-3 `ACCEPTED`（0 P0/0 P1） | [48065122657](https://github.com/zhengcb81/invest-quick-scan/actions/runs/48065122657) + PR [48065045982](https://github.com/zhengcb81/invest-quick-scan/actions/runs/48065045982) 双平台+`coverage` 全绿 |
| **P4-07** | `filing-fetch` | `main@def1eee` | [PR #34](https://github.com/zhengcb81/filing-fetch/pull/34) | Round-3 `ACCEPTED`（0 P0/0 P1） | [48065466533](https://github.com/zhengcb81/filing-fetch/actions/runs/48065466533) + PR [48065409934](https://github.com/zhengcb81/filing-fetch/actions/runs/48065409934) 双平台全绿 |
| **P4-08** | `earnings-transcripts` | `main@2109396` | [PR #16](https://github.com/zhengcb81/earnings-transcripts/pull/16) | Round-2 `ACCEPTED`（0 P0/0 P1） | [48027352705](https://github.com/zhengcb81/earnings-transcripts/actions/runs/48027352705) + PR [48027360524](https://github.com/zhengcb81/earnings-transcripts/actions/runs/48027360524)（1,096 passed）全绿 |
| **P4-09** | `StockInfoDLSimple` | `v2-clean-rewrite@2b49e53` | [PR #16](https://github.com/zhengcb81/StockInfoDownloader/pull/16) | Round-2 `ACCEPTED`（0 P0/0 P1） | [48026212267](https://github.com/zhengcb81/StockInfoDownloader/actions/runs/48026212267) + PR [48026222587](https://github.com/zhengcb81/StockInfoDownloader/actions/runs/48026222587)（802 passed）全绿 |
| **P4-10** | `revenue-forecast-audit` *(本地单仓)* | 本地 `main@17b86c1` | 本地 `--ff-only` 并线 | Round-2 `ACCEPTED`（0 P0/0 P1） | Win 13/13 门禁 1,075 passed + WSL Linux ext4 13/13 门禁 1,075 passed |
| **P4-11** | `industry-research` | `main@28a247e` | [PR #14](https://github.com/zhengcb81/industry-research/pull/14) | Round-2 `ACCEPTED`（0 P0/0 P1） | [48026463845](https://github.com/zhengcb81/industry-research/actions/runs/48026463845) + PR [48026473395](https://github.com/zhengcb81/industry-research/actions/runs/48026473395)（544 passed）全绿 |
| **P4-12** | `MeetingConverter` | `master@536acb7` | [PR #14](https://github.com/zhengcb81/MeetingConverter/pull/14) | Round-2 `ACCEPTED`（0 P0/0 P1） | [48022490547](https://github.com/zhengcb81/MeetingConverter/actions/runs/48022490547) + PR [48022500736](https://github.com/zhengcb81/MeetingConverter/actions/runs/48022500736) + push [48022489004](https://github.com/zhengcb81/MeetingConverter/actions/runs/48022489004)（620 passed）全绿 |

### 2. Phase 4 跨仓公共链回归实证 & 节点暂停

- **`Source system integration`（`.github/workflows/source-system.yml`）**：[Run 48073060883](https://github.com/zhengcb81/company-wiki/actions/runs/48073060883) 在 Phase 4 全新主线组合（`company-wiki@551dc5c57` + `revenue-forecast@9ee76143` + `filing-fetch@def1eee` + `earnings-transcripts@2109396`）上 **Ubuntu + Windows 双平台 `Verified release 005c295b3027d08d...` 全部通过**。
- **配置卫生**：`python scripts/config_doctor.py` 返回 `OK: config\source_catalog.yaml healthy`。
- **节点状态**：**S6 Phase 4（12/12）正式结案并按用户要求在此节点暂停**，等待用户指令后再启动 **Phase 5** → 恢复 **W12 药明康德**业务循环（继续保留原 `/8` 未知费用与作业号）。

## 2026-12-08　S6 Stage 3 五仓全闭环（5/5）+ 跨仓公开接缝实证 + 全生态 CI 修复收口

按 **Option A**（5 仓全部 Track 1 实质缺口清零 + 跨仓公开接缝实证结案 Phase 3；Track 2 超长文件拆分 / `source_catalog` 平铺重组 / `scripts/` 迁 `src/` 定性为 advisory），**原 Phase 3 剩余 5 仓已 5/5 全部通过总控独立机械验收、独立只读对抗审查（0 P0 / 0 P1）与双平台全量离线验证，合入各自正式主线并完成本地同步与工区清理**。

### 1. Stage 3 五仓总收口总账（5 / 5 ✅）

| 仓 | 交付切片 / PR | 正式主线 HEAD | 核心退出指标（Before → After） | 双平台全量离线验证 & 独立审查 |
| --- | --- | --- | --- | --- |
| **P3-06 `invest-quick-scan`** | 卡 2 `P3-06-T1` [PR #40](https://github.com/zhengcb81/invest-quick-scan/pull/40) | `master@71ae0cc2` | `RequestPorts` 拆分 + `dispatch` 收敛 + 事务关闭写守卫 + 5 脚本空目录 `B-03` 同任务冷恢复 + `AT-02: 4→0` | Win+Linux 全绿；总控独审 `ACCEPTED`（0 P0/0 P1） |
| **P3-07 `filing-fetch`** | 卡 1 `P3-07D` [PR #33](https://github.com/zhengcb81/filing-fetch/pull/33) | `main@90711a1b` | `B-03` 全流程 wheel E2E + `mypy: 42→104` + `_private: 20→0` + 2 文件 ≤500L + `host_assumption_guard` 纳管 + `AT-00..14` 全 `0` | Win+Linux 全绿；总控独审 `ACCEPTED`（0 P0/0 P1） |
| **P3-03 `StockWiki`** *(本地单仓)* | WP-1（`107fdcb5`）+ 卡 4 `P3-03-WP2+WP3`（`a8481d03`）+ G2b 对齐（`3466b90`） | 本地 `master@3466b90` | 写前校验 P0 修复 + 14 脚本 `B-03` / `B-01` / `B-02` + 移除 `test_f05` 3 域环豁免 + `AT-02/06/08` 清零（8 项既有在途改动完整保留） | Win 2,557/2,557 + WSL Linux ext4 2,551/2,551 + `C06` 58/58；总控独审 `ACCEPTED` |
| **P3-01 `StockQAbyLLM`** | 卡 3 `A+B1` [PR #33](https://github.com/zhengcb81/StockQAbyLLM/pull/33) + 卡 7 `B2` [PR #34](https://github.com/zhengcb81/StockQAbyLLM/pull/34) + 总控 `B3/C1/C2` [PR #35](https://github.com/zhengcb81/StockQAbyLLM/pull/35)/[#36](https://github.com/zhengcb81/StockQAbyLLM/pull/36)/[#37](https://github.com/zhengcb81/StockQAbyLLM/pull/37) + CI 加固 [PR #38](https://github.com/zhengcb81/StockQAbyLLM/pull/38) | `master@c7d9e163` | `AT-02: 48→0`、`AT-05: 13→0`（冻结 `DispatchContext`）、`AT-06: 245→0`、`AT-07: 147→0`、`STORE_SQL_ADAPTERS: 11→0`、**全仓反作弊 `findings: []` 零项**、环 `0/0/0` + 上层 `B-01/B-02` 实证 | B3 [47753665433](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/47753665433) / C1 [47768405590](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/47768405590) / C2 [47786658699](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/47786658699) + `Installed wheel` 全绿；各切片独审 `ACCEPTED` |
| **P3-02 `company-wiki`** | `cw-lr` [PR #61](https://github.com/zhengcb81/company-wiki/pull/61) + 卡 5 `P3-02-T1A` [PR #62](https://github.com/zhengcb81/company-wiki/pull/62) + CI 修护 [PR #63](https://github.com/zhengcb81/company-wiki/pull/63) + 卡 6 `P3-02-T1B` [PR #64](https://github.com/zhengcb81/company-wiki/pull/64) | `master@9a6d24070` | `AT-02: 75→0`、`AT-06: 355→0`、`AT-07: 129→0`（12 文件全部归仓既有存储属主，`--storage` 白名单 0 扩张）、环 `0/0/0`、`mypy` 双平台 0 error (642 files)、`B-01/B-02/B-03` 全绿、`config_doctor.py` OK | T1A [47791690116](https://github.com/zhengcb81/company-wiki/actions/runs/47791690116)（28/28）+ T1B [47932767935](https://github.com/zhengcb81/company-wiki/actions/runs/47932767935)（28/28 含 `Verified release`）+ PR CI [47940523673](https://github.com/zhengcb81/company-wiki/actions/runs/47940523673)（Win+Ubuntu 双绿）；总控独审一次 `ACCEPTED`（0 P0/0 P1，7 条非阻塞 P2 留档） |

### 2. 跨仓公开接缝最终实证（全部基于最新主线 ✅）

- **`Source system integration`（`.github/workflows/source-system.yml`）**：[Run 48014348246](https://github.com/zhengcb81/company-wiki/actions/runs/48014348246) 在最新主线组合（`company-wiki@9a6d24070` + `revenue-forecast@4e22a894` + `filing-fetch@90711a1b` + `earnings-transcripts@a0e83b5c`）上 **Ubuntu + Windows 双平台 `Verified release ccdd0d5d3b108d45...` 全部通过**。
- **`company-wiki@9a6d24070 ↔ StockWiki@3466b90` 公开规范浏览器接缝**：`tests/contract/test_public_canonical_browser.py`（`CWP_SW_CHECKOUT`）本地实跑 **61 passed**（exit 0，临时目录已清理）。
- **`StockWiki@3466b90 ↔ invest-quick-scan@71ae0cc2` G2b 身份协议 CLI 接缝**：对齐 `tests/e2e/test_g2b_iqs_cli.py` 最后一处 pre-G8 旧断言（`IQS-G15` `74bb07d` 放宽未注册市场回退；以 `registry_market_entry_empty` 维持非法注册表拒收，新增 `test_unregistered_market_is_accepted_under_iqs_g15` 锁定放宽语义），实跑 **19 passed**（exit 0），定点提交 `StockWiki@3466b90`。

### 3. 全生态远端 CI 根因修护与历史 PR 清理

- **3 类系统性远端 CI 根因已全部根修并线**：
  1. `company-wiki` PR CI `test_p4_contract/conftest.py` 无条件挂 `netguard` 误杀非 P4 环回测试 + Windows 大 PR `CWP_TARGETS` 超 32,767 字符破坏 `os.environ.update`（[PR #62](https://github.com/zhengcb81/company-wiki/pull/62) + [PR #63](https://github.com/zhengcb81/company-wiki/pull/63)）；
  2. `company-wiki` `.github/workflows/source-system.yml` 缺 `core.longpaths`/`PYTHONUTF8` 与 2 处 pre-G8 断言失配（[PR #63](https://github.com/zhengcb81/company-wiki/pull/63)，Run [47802090151](https://github.com/zhengcb81/company-wiki/actions/runs/47802090151) 双绿）；
  3. `StockQAbyLLM` `.github/workflows/ci.yml` Windows CP1252 与 `offline` 25 分钟超时（[PR #38](https://github.com/zhengcb81/StockQAbyLLM/pull/38)）。
- **过期历史 PR 清理**：已附关闭说明正式关闭 3 个已被后续版本取代的历史未合 PR（`invest-quick-scan#16`、`earnings-transcripts#6`、`earnings-transcripts#14`）；全生态 14 个远端 GitHub 仓库主线 CI 均为 100% GREEN。
- **下一阶段入口**：**Phase 3（Stage 1–3）全部正式结案**，现已具备立即转入 **Phase 4**（预检 12 仓已有 10/12 仓静态干净，仅剩 5 处静态命中：`company-wiki` 工具脚本 4 处个人路径 + `MeetingConverter/src/meeting_converter/translation/translator.py:54` 1 处非确定性 `hash()`）→ **Phase 5** → 恢复 **W12 药明康德**业务循环（继续保留原 `/8` 未知费用与作业号）。

## 2026-12-06　S6 Stage 2 全生态 12 仓 G1–G7 机械机检与治本收口（12/12）+ Stage 3 五仓摸底

### 1. Stage 2 全生态 12/12 机械终审总账

`P3-00 v2`（`anti_trick_gate_spec` v2.0.0，规范 `spec_manifest.json` LF SHA-256 `84568690e8b5d966dd87a63127b642cabe58a31f9bcb45a2680b698a9cd032e4`，[PR #59](https://github.com/zhengcb81/company-wiki/pull/59) `master@4da34cdbf`）及 **`P3-R01 ~ P3-R12` 全部 12 仓** 均已完成独立只读对抗审查（`ACCEPTED`）、全量双平台离线 CI（或无远端仓原生 Windows + WSL Linux ext4 + 联合 `coverage`）、合并入各自官方主线并快进同步本地主仓。

12 仓总控自动机检复核结果：**12/12 `verify-manifest v2.0.0` 一致、12/12 `ci-contract` 通过、12/12 `review_receipt.json` 为 `ACCEPTED` 且与绑定提交 Git/LF 字节 100% 匹配**（注：11 仓在 Windows 主仓检出受 `core.autocrlf=true` 转为 CRLF，内容与 Git LF 提交完全一致）。

| 卡号 | 模块 | 官方主线 HEAD | PR / 合并记录 | 独立审查收据 (`ACCEPTED`) | 双平台全量离线验证 |
| --- | --- | --- | --- | --- | --- |
| **P3-R01** | `StockQAbyLLM` | `master@7eed48eb` | [PR #32](https://github.com/zhengcb81/StockQAbyLLM/pull/32) | `1c0fc565` | [Run 47594219589](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/47594219589) + Installed wheel [47594223494](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/47594223494) 全绿 |
| **P3-R02** | `company-wiki` | `master@62ec4f8e9` | [PR #60](https://github.com/zhengcb81/company-wiki/pull/60) | `662ea930` | [Run 47584919026](https://github.com/zhengcb81/company-wiki/actions/runs/47584919026)（28/28 全绿） |
| **P3-R03** | `StockWiki` *(本地单仓)* | 本地 `master@1091d32` | 本地快进并线 | `ede39b27` | Win 2,510/2,510 + WSL Linux ext4 2,446（0 回归） |
| **P3-R04** | `revenue-forecast` | `main@4e22a894` | [PR #18](https://github.com/zhengcb81/revenue-forecast/pull/18) | `680075aa` | [Run 47657039175](https://github.com/zhengcb81/revenue-forecast/actions/runs/47657039175)（Win+Linux+联合 `coverage`）+ PR [47657044791](https://github.com/zhengcb81/revenue-forecast/actions/runs/47657044791) 全绿 |
| **P3-R05** | `investment-dashboard` | `main@68fe60ce` | [PR #17](https://github.com/zhengcb81/investment-dashboard/pull/17) | `c2e496ff` | [Run 47632589205](https://github.com/zhengcb81/investment-dashboard/actions/runs/47632589205)（Win+Linux+`Coverage`）+ PR [47632594421](https://github.com/zhengcb81/investment-dashboard/actions/runs/47632594421) 全绿 |
| **P3-R06** | `invest-quick-scan` | `master@6e0a2a60` | [PR #39](https://github.com/zhengcb81/invest-quick-scan/pull/39) | `bb821fd7` | [Run 47601554717](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47601554717)（Win×4+Linux+`coverage`）+ PR [47601558498](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47601558498) 全绿 |
| **P3-R07** | `filing-fetch` | `main@77b8110` | [PR #32](https://github.com/zhengcb81/filing-fetch/pull/32) | `b7735d57` | [Run 47577434514](https://github.com/zhengcb81/filing-fetch/actions/runs/47577434514) 全绿 |
| **P3-R08** | `earnings-transcripts` | `main@a0e83b5c` | [PR #15](https://github.com/zhengcb81/earnings-transcripts/pull/15) | `4eae6c4c` | [Run 47632578770](https://github.com/zhengcb81/earnings-transcripts/actions/runs/47632578770)（Win×3+Linux×3+`coverage`）+ PR [47632583364](https://github.com/zhengcb81/earnings-transcripts/actions/runs/47632583364) 全绿 |
| **P3-R09** | `StockInfoDownloader` | `v2-clean-rewrite@cc79d4e4` | [PR #15](https://github.com/zhengcb81/StockInfoDownloader/pull/15) | `127cb77f` | [Run 47629745953](https://github.com/zhengcb81/StockInfoDownloader/actions/runs/47629745953)（Win+Linux+联合 `coverage`）+ PR [47629750722](https://github.com/zhengcb81/StockInfoDownloader/actions/runs/47629750722) 全绿 |
| **P3-R10** | `revenue-forecast-audit` *(本地单仓)* | 本地 `main@303e934e` | 本地快进并线 | `98d79022` | Win 1,051/1,051（13 门禁）+ WSL Linux ext4 1,051/1,051 + 联合 `coverage` 0 skip |
| **P3-R11** | `industry-research` | `main@fd5e28f9` | [PR #13](https://github.com/zhengcb81/industry-research/pull/13) | `16a15ae0` | [Run 47628983944](https://github.com/zhengcb81/industry-research/actions/runs/47628983944)（Win+Linux+`coverage`）+ PR [47628987425](https://github.com/zhengcb81/industry-research/actions/runs/47628987425) 全绿 |
| **P3-R12** | `MeetingConverter` | `master@012ae9a7` | [PR #13](https://github.com/zhengcb81/MeetingConverter/pull/13) | `6886f67b` | [Run 47630913433](https://github.com/zhengcb81/MeetingConverter/actions/runs/47630913433) + `push` [47630913172](https://github.com/zhengcb81/MeetingConverter/actions/runs/47630913172) + PR [47630917449](https://github.com/zhengcb81/MeetingConverter/actions/runs/47630917449) 全绿 |

### 2. Stage 3 入口：原 Phase 3 剩余 5 仓只读摸底结论

全部 5 仓在当前主线均已达成 **`AT-01=0`（零运行期环）、`AT-04=0`、`AT-11/13/14=0`、`baseline_slack=0`、`verify-manifest v2.0.0` 有效**。剩余真实缺口分为 **Track 1（`priority-and-dispatch-20261202.md` 必结功能/存储/隔离/B-01..03 实证）** 与 **Track 2（巨石文件拆分 / 目录搬迁等大改结构项，待决策范围）**：

| 仓 | 当前已达成 | Track 1 必结缺口（功能 / 隔离 / B-01..B-03） | Track 2 可选结构大改 | 估算与外包建议 |
| --- | --- | --- | --- | --- |
| **P3-07 `filing-fetch`** | 0 环 / 0 `AT-01..14`；`fetch_filing.py` 2,095→66L；7 入口打包；B-01/02/04 绿 | B-03 Wheel 补发现/采集/入库/`ff-job` 冷恢复；`mypy` 42→104 全量；20 处跨文件 `_private` 导入 + `adapters/__init__.py` 去急加载；拆 2 个超 500L 文件（550/528L）；纳管 `tools/host_assumption_guard.py` | 保留现行 `scripts/` 单树布局并签收（不迁移 `src/`） | **1.5–2.5d**；**高适合外包**（单仓 1 卡） |
| **P3-03 `StockWiki`** | 0 环 / 0 `AT-04` / 0 `AT-07`（53/53 SQLite 全在 `storage/`）；Saga 断电回归；14 入口打包 | **P0** 修复 `RefreshRecordStore._publish`（及 `FactsQueryService.save_facts`）协议校验前先落盘；14 命令 B-03 离线 Wheel + 补全 B-01/B-02；破 `test_f05` 3 域环豁免并扩扫 69→322；清 `AT-02`(8)/`AT-08`(2)/`AT-06`(67) 与 9 跨模块私有导入 | 13 文件 >600L（3 文件 >1,000L） | **2.5–3.5d**；WP-1 总控直改，WP-2/WP-3 **高适合外包** |
| **P3-06 `invest-quick-scan`** | 0 环；`legacy_oracle` 清零；`copy.copy(self)`=0；143/144 垫片清退；`AT-06` 280→5 | 拆 `RequestPorts`（8→类型化域 Protocol）与 `DashboardRequest.dispatch` + B-02 替身；补 `FileCommandJournal.save()`/`FileJobRecoveryJournal`/`BatchRecords` 事务关闭写保护；B-03 Wheel 实跑 5 脚本 + 同任务冷恢复；清 `AT-02`(4) 并扩 `test_dashboard_module_boundaries.py` | 4 个 workbench 巨石（938–1,301L）、最后 1 处 `scripts/dashboard_owner.py:11` 垫片、`owner_tests/` 跨仓导 StockQA `tests.*` | Track 1 **1.5–2.5d**；**高适合外包** |
| **P3-02 `company-wiki`** | 0 环（`runtime_import_cycles()==()`）；0 `_COMPATIBILITY_PORTS`；0 外部 `sqlite3.connect`；`automation/store.py` 2,011→657L；B-03 底座已并 | 合入已审未并的 `C:/Temp/s6a/cw-lr@39a5d952a`（本地阅读账本）；清 `AT-06`(355) / `AT-02`(75) / 余下 124 处 `AT-07` SQL；修 `pre_push_gate`/`run_source_system_tests` 导 `_bounded_process` 与 P3-02B OI-1/OI-2；补 `source_contract` B-01 与 `narrative_batch` B-02 端口注入并复跑终版 B-03 | 290 文件平铺 `source_catalog/` 重组与 45 文件 >700L（涉 `code_sha256` 冲击面大，建议留 Phase 4 或渐进拆分） | Track 1 **3–5d**；`cw-lr`/B-01..03/AT-06 **高适合外包**，SQL 归口中度监督 |
| **P3-01 `StockQAbyLLM`** | 0 环（23 文件 SCC 清零）；`ReadOnlyWorkView` 组合化（`AT-04=0`）；`src/storage/` 51 模块；17 `api_work_store_*` 删除；18/18 Wheel 脚本绿 | Slice A：`AT-02`(48 含 2 重复 `MODULE_API_PROTOCOL`)、`AT-08`(3)、`logger.py:49` `--log-context`、`service._bundle`；Slice B：余下 147 处 `AT-07` SQL（含 5+1 `sqlite3.connect`）归口 `src/storage/` 并清零 11 条 `STORE_SQL_ADAPTERS`；Slice C：13 业务 `ContextVar` → `DispatchContext` + `AT-06`(255) + 扩 B-01/B-02 + 终版 `installed-wheel.yml` | 29 文件 >600L（含 6 个 1,870–3,046L 巨石） | **最大仓**：Slice A/B1 **高适合外包**，Slice B3/C 涉真实付费账本建议总控主导 |

### 3. Stage 3 范围裁定（Option A）、两项总控前置并线与外包施工卡发包（2026-12-06）

- **用户正式拍板方案 A（Option A）**：Stage 3 严格合拢 5 仓全部 **Track 1 实质缺口（架构边界、存储属主、事务/写前守卫、`AT-02/06/07/08` 清零与 `B-01/B-02/B-03` 实证）+ 跨仓公开接缝联调** 即正式结案 Phase 3 进入 Phase 4；**Track 2**（45+ 个 `>600/700L` 超长单文件纯拆分、`company-wiki` 290 文件 `source_catalog/` 平铺重组、`filing-fetch`/`invest-quick-scan` 保持 `scripts/` 布局不迁 `src/`）正式定性为 advisory / 后续增量重构。
- **两项总控高敏感前置已双平台验证并线**：
  1. **`company-wiki` PR #61（`cw-lr` 阅读结果账本合入）**：合入 `origin/master@0fdbdcd4b4fb0b42a1ae05e0afc3d33421412f86`（补齐 `narrative_artifact_contract` `__all__` 与层边界注册、`narrative_artifact_store.py` `AT-07` 由 `10 -> 5`、`baseline-diff` 0 回退、双平台全量 CI [Run 47666896909](https://github.com/zhengcb81/company-wiki/actions/runs/47666896909) 28/28 + `Verified release` 全绿，`config_doctor.py` OK）。
  2. **`StockWiki` WP-1（P0 写前校验修复）**：本地 `master` 快进至 `107fdcb531de937c08ee0815654315d825abee71`（`RefreshRecordStore.publish()` 在 `mkdir`/`lock`/`mkstemp`/`os.link` 前执行 JSON 往返 + 全 6 子类 `_validate()`，消除 `qualification_review.py` & `execution_qualification.py` 2 处 `._publish` 私调并同步对齐 `interop/test_c06_execution_qualification.py`，独立对抗审查三轮 `ACCEPTED`，Windows `run_quality_gate.py` + 2,511/2,511 离线测试 + C06 互操作 58/58 + WSL Linux ext4 93/93 全绿，完整保留主工作区 8 个在途文件）。
- **升级版 Stage 3 外包施工卡总汇（含内嵌 `RT-01 ~ RT-07` Harness 强制红队自检与防空壳负例审查门）**：已落盘至 [stage3-outsource-workcards-20261206.md](stage3-outsource-workcards-20261206.md)（Wave 1 五卡跨 5 仓零冲突可立即并行：`P3-07D`、`P3-06-T1`、`P3-01-A+B1`、`P3-03-WP2+WP3`、`P3-02-T1A`；Wave 2 两卡待同仓并线后发：`P3-02-T1B`、`P3-01-B2`；总控保留 `StockQA` B3/C 与最终跨仓公开接缝联调）。

## 2026-12-05　全生态 12 仓 G8 运行时业务门禁整仓清零收口（12/12）

按 [2026-12-05 极速清理规则（SSOT）](priority-and-dispatch-20261202.md#模块提交与批次发布)，全生态 **12 个仓库 + 两条跨仓主链（`GR-01`、`ET → FF`）已全部完成 G8 运行时业务门禁清零、通过完整双平台离线验证、合入各自正式主线并同步本地主目录**；4 条铁律（真实花费/单次付费 `uncertain` 防重派、安全与原件不可变、历史落盘 SQLite/账本无损、合并前双平台离线全绿）全线守住。

| 模块 | 正式主线 HEAD | 覆盖范围与关键 PR | 双平台离线全量回执 |
| --- | --- | --- | --- |
| `company-wiki` (CWP) | `master@1d4903a6` | 剩余 5 项 `CWP-G04/G07/G08/G11/G14` → 17/17（[PR #58](https://github.com/zhengcb81/company-wiki/pull/58)） | [Run 47527597163](https://github.com/zhengcb81/company-wiki/actions/runs/47527597163)（Win + Linux 全绿） |
| `StockWiki` | 本地 `master@8b16a56` | `SW-G01..SW-G17` 全清（删 dead delegation 模块，保留 `SW-G18..G20`） | 无远端：Windows 2,508 passed（782/782 G8）+ WSL Linux 2,404 passed（701/701 G8，零回归） |
| `StockQAbyLLM` | `master@061860a` | `SQA-G01..SQA-G15` → 15/15（删 3 废弃审批模块，零改 ratchet 基线，[PR #31](https://github.com/zhengcb81/StockQAbyLLM/pull/31)） | [Run 47547444761](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/47547444761)（Win + Linux 4,300+ 全绿） |
| `invest-quick-scan` (IQS) | `master@299bc08` | GR-01 [PR #37](https://github.com/zhengcb81/invest-quick-scan/pull/37) + 剩余 `IQS-G03/04/06/07/09/11..15` [PR #38](https://github.com/zhengcb81/invest-quick-scan/pull/38) | [Run 47496572040](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47496572040) · [Run 47539336913](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47539336913)（Win×4 + Linux 全绿） |
| `investment-dashboard` | `main@d492f16` | GR-01 [PR #15](https://github.com/zhengcb81/investment-dashboard/pull/15) + 剩余 11 项 `DASH-G03/05..14` [PR #16](https://github.com/zhengcb81/investment-dashboard/pull/16) | [Run 47496581759](https://github.com/zhengcb81/investment-dashboard/actions/runs/47496581759) · [Run 47543847409](https://github.com/zhengcb81/investment-dashboard/actions/runs/47543847409)（Win + Linux + 378 Vitest + Playwright 全绿） |
| `filing-fetch` (FF) | `main@3f604fa` | 剩余 7 项 `FF-G01/G03..G08` → 8/8（[PR #31](https://github.com/zhengcb81/filing-fetch/pull/31)，严守 `ET → FF` 顺序） | [Run 47544094936](https://github.com/zhengcb81/filing-fetch/actions/runs/47544094936)（Win×3 + Linux×3 全绿） |
| `earnings-transcripts` (ET) | `main@c02cba8` | `ET-G03/G04/G06` → 6/6（[PR #13](https://github.com/zhengcb81/earnings-transcripts/pull/13)） | [Run 47503722741](https://github.com/zhengcb81/earnings-transcripts/actions/runs/47503722741)（Win×3 + Linux×3 全绿） |
| `StockInfoDLSimple` (SID) | `v2-clean-rewrite@d1322c8` | `SID-G01/G06/G08` 全清（PR #12 / #13 / #14） | [Run 47504609731](https://github.com/zhengcb81/StockInfoDownloader/actions/runs/47504609731)（Win + Linux 全绿） |
| `revenue-forecast` (RF) | `main@3983ee9c` | 剩余 10 项门禁全清 + 回归补强（PR #16 / #17） | [Run 47511485962](https://github.com/zhengcb81/revenue-forecast/actions/runs/47511485962)（Win + Linux 全绿） |
| `industry-research` (IR) | `main@004b140` | `IR-G01/G03/G04/G05/G07` → 8/8（PR #11 / #12） | [Run 47507276964](https://github.com/zhengcb81/industry-research/actions/runs/47507276964)（Win + Linux 全绿） |
| `MeetingConverter` (MC) | `master@52e8a79` | `MC-G05/G06/G07` → 7/7（[PR #12](https://github.com/zhengcb81/MeetingConverter/pull/12)） | [Run 47506274887](https://github.com/zhengcb81/MeetingConverter/actions/runs/47506274887)（Win + Linux 全绿） |
| `revenue-forecast-audit` | 本地 `main@0b9dddc` | `RFA-G01..G10` 此前已全清并线 | 无远端，既有双平台收口回执有效 |

**S6 下一阶段入口**：进入阶段 2 —— 实施 `P3-00 v2`（`anti_trick_gate_spec` v2 工具升级与 12 仓 `G1–G7` 真机检）及原 Phase 3 剩余 5 仓（StockQA / CWP / StockWiki / IQS / FF）架构收尾。

## 2026-12-05　大刀阔斧极速清理规则（SSOT 单源）落地

经用户确认，全面升级为 [2026-12-05 极速清理规则（SSOT）](priority-and-dispatch-20261202.md#模块提交与批次发布)：**1 仓 1 卡 1 PR 整仓清零**、**规则单一事实源（以后改总规不再跨 12 仓同步文档 PR）**、**PR 即回执（免四件套与事后文档 PR）**、**分级审查（纯 `REMOVE` 免独审 / 单仓 `RELAX` 最多 1 轮 P0/P1 独审 / 免切旧版录 RED）**、**废弃审批在全自有生态一刀切删除（死守落盘历史数据）**、**开发快检 (<2 min) + 合并前 1 次完整双平台全绿 + G8 范围防火墙**。本次为最后一次跨 12 仓 PWF 同步（11 个子仓均已精简为 SSOT 指针 + 本仓特有命令）。[极简施工卡模板](harness_lanes/CARD_TEMPLATE.md)

| 模块 | 正式分支与精简提交 | 说明 |
| --- | --- | --- |
| company-wiki | `master`（本次提交） | SSOT 总控规则、模板、`p3-runtime-gate-relaxation`、`p3-remediation-spec`、`anti-trick-governance` 及 12 张 `p3-r01..r12` 全量对齐 |
| filing-fetch | `main@a365385b` | [task_plan.md](https://github.com/zhengcb81/filing-fetch/blob/a365385b80b849e72b6095c9bc10cb255c939b74/docs/plans/s6-p3-07-filing-usecase/task_plan.md) 精简为 SSOT 指针 + 本仓入口 |
| earnings-transcripts | `main@0a2debc3` | [task_plan.md](https://github.com/zhengcb81/earnings-transcripts/blob/0a2debc32ac3177bff01d5a675491f25cb75fb4e/docs/plans/s6-et-p3-08/task_plan.md) 精简为 SSOT 指针 + 本仓入口 |
| StockInfoDLSimple | `v2-clean-rewrite@640bb1f1` | [task_plan.md](https://github.com/zhengcb81/StockInfoDownloader/blob/640bb1f154bb16a460e4a727a8329d3b06294748/docs/plans/s6-p3-09-sid-package/task_plan.md) 精简为 SSOT 指针 + 本仓入口 |
| revenue-forecast | `main@d7878369` | [task_plan.md](https://github.com/zhengcb81/revenue-forecast/blob/d787836975c12e7530dad80845b53c587a7cd817/docs/plans/f4-s3-rf-2026-11-25/task_plan.md) 精简为 SSOT 指针 + 本仓入口 |
| invest-quick-scan | `master@803b4369` | [task_plan.md](https://github.com/zhengcb81/invest-quick-scan/blob/803b4369cf539cc58634be92bed13ee4118ea585/docs/plans/s6-p3-06-iqs/task_plan.md) 精简为 SSOT 指针 + 本仓入口（已验证与 GR-01 `1b49848` 无冲突） |
| investment-dashboard | `main@f61cd952` | [task_plan.md](https://github.com/zhengcb81/investment-dashboard/blob/f61cd952849f7f52853305fcf801ec7b4034cc0c/docs/plans/s6-p3-05-dashboard/task_plan.md) 精简为 SSOT 指针 + 本仓入口 |
| StockQAbyLLM | `master@e373504f` | [task_plan.md](https://github.com/zhengcb81/StockQAbyLLM/blob/e373504fe0c6a479bd90d0752b366a9b7e7085ef/docs/plans/s6-p3-01-stockqa/task_plan.md) 精简为 SSOT 指针 + 本仓入口 |
| industry-research | `main@8a4f9de7` | [task_plan.md](https://github.com/zhengcb81/industry-research/blob/8a4f9de74ddb4eb4644ef8faa9551ef009efbdf3/.planning/modularity-closeout-20261111/task_plan.md) 精简为 SSOT 指针 + 本仓入口 |
| MeetingConverter | `master@f860035b` | [task_plan.md](https://github.com/zhengcb81/MeetingConverter/blob/f860035b64f0df271c1cb727924da98e02e4c9aa/docs/plans/s6-p3-12-mc/task_plan.md) 精简为 SSOT 指针 + 本仓入口 |
| StockWiki | 本地 `master@3786b2f6` | 无远端，`docs/plans/s6-p3-stockwiki/task_plan.md` 定点提交，保留全部在途改动 |
| revenue-forecast-audit | 本地 `main@0b9dddc5` | 无远端，`docs/plans/company-pool-cycle-2026-10-09/task_plan.md` 定点提交，保留全部在途改动 |

## 2026-12-04 G8 复盘后的十二仓发布规则

新版规则明确公开入口定向、已验树增量、同因收敛和独审后冻结。发布负责人优先复用本仓实际受测输入与范围匹配的成功回执。普通和正式重复覆盖共用结果，保留必要的独有步骤。自动化改造在 ET、SID 的后续发布批次试验，业务和测试入口按各仓原有合同运行。 [总控规则](priority-and-dispatch-20261202.md#模块提交与批次发布) · [施工卡模板](harness_lanes/CARD_TEMPLATE.md) · [耗时基线](findings.md#2026-12-04-五张-g8-施工卡合并耗时复盘)

| 模块 | 正式分支及文档版本 | 核对证据 |
| --- | --- | --- |
| company-wiki | 远端 `master`，本次总控说明 | [本仓规则与入口](priority-and-dispatch-20261202.md#模块提交与批次发布) |
| filing-fetch | `main@d554d0b0` | [本仓 PWF](https://github.com/zhengcb81/filing-fetch/blob/d554d0b0ed252d63ced4fc633e3819690e3c328c/docs/plans/s6-p3-07-filing-usecase/task_plan.md) · [PR #30](https://github.com/zhengcb81/filing-fetch/pull/30) · [文档检查](https://github.com/zhengcb81/filing-fetch/actions/runs/47450173792) |
| earnings-transcripts | `main@b6eb665e` | [本仓 PWF](https://github.com/zhengcb81/earnings-transcripts/blob/b6eb665eb72a1e1699ee208e8928519fbd98a0a5/docs/plans/s6-et-p3-08/task_plan.md) · [PR #12](https://github.com/zhengcb81/earnings-transcripts/pull/12) · [文档检查](https://github.com/zhengcb81/earnings-transcripts/actions/runs/47450184054) |
| StockInfoDLSimple | `v2-clean-rewrite@4f052eb8` | [本仓 PWF](https://github.com/zhengcb81/StockInfoDownloader/blob/4f052eb828ced736f76b94e9eff3cda3c4b52744/docs/plans/s6-p3-09-sid-package/task_plan.md) · [PR #11](https://github.com/zhengcb81/StockInfoDownloader/pull/11) · [文档检查](https://github.com/zhengcb81/StockInfoDownloader/actions/runs/47450175795) |
| StockQA | `master@e498c5a4` | [本仓 PWF](https://github.com/zhengcb81/StockQAbyLLM/blob/e498c5a426ef26eec3c0425ce2a560aa14448b2e/docs/plans/s6-p3-01-stockqa/task_plan.md) · [PR #30](https://github.com/zhengcb81/StockQAbyLLM/pull/30) · [文档检查](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/47450399885) |
| invest-quick-scan | `master@db8baf0f` | [本仓 PWF](https://github.com/zhengcb81/invest-quick-scan/blob/db8baf0ff1d290d095e6bfccf1a3b5307c932f7f/docs/plans/s6-p3-06-iqs/task_plan.md) · [PR #36](https://github.com/zhengcb81/invest-quick-scan/pull/36) · [文档检查](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47450409668) |
| Dashboard | `main@d097df42` | [本仓 PWF](https://github.com/zhengcb81/investment-dashboard/blob/d097df4275b3188ca43b5213088b9d2622ecdc5f/docs/plans/s6-p3-05-dashboard/task_plan.md) · [PR #14](https://github.com/zhengcb81/investment-dashboard/pull/14) · [文档检查](https://github.com/zhengcb81/investment-dashboard/actions/runs/47450430187) |
| revenue-forecast | `main@5e123f32` | [本仓 PWF](https://github.com/zhengcb81/revenue-forecast/blob/5e123f32b28ae137280f1ba96c671b00ea030673/docs/plans/f4-s3-rf-2026-11-25/task_plan.md) · [PR #15](https://github.com/zhengcb81/revenue-forecast/pull/15) · [文档检查](https://github.com/zhengcb81/revenue-forecast/actions/runs/47450289099) |
| industry-research | `main@be782b6e` | [本仓 PWF](https://github.com/zhengcb81/industry-research/blob/be782b6e7e343fc35d72282d3ab7b6fdf0bf4b7f/.planning/modularity-closeout-20261111/task_plan.md) · [PR #10](https://github.com/zhengcb81/industry-research/pull/10) · [文档检查](https://github.com/zhengcb81/industry-research/actions/runs/47450298391) |
| MeetingConverter | `master@3bd56ff9` | [本仓 PWF](https://github.com/zhengcb81/MeetingConverter/blob/3bd56ff9aa795d4af1c8040d2dd8cc4fda81099f/docs/plans/s6-p3-12-mc/task_plan.md) · [PR #11](https://github.com/zhengcb81/MeetingConverter/pull/11) · [文档检查](https://github.com/zhengcb81/MeetingConverter/actions/runs/47450306828) |
| StockWiki | 本地 `master@03a53a8c` | `docs/plans/s6-p3-stockwiki/task_plan.md`，定点提交与差异已验 |
| revenue-forecast-audit | 本地 `main@2badc4b1` | `docs/plans/company-pool-cycle-2026-10-09/task_plan.md`，定点提交与差异已验 |

九个远端模块 PR 的现有文档检查已通过。StockWiki 和 Audit 当前没有配置远端。两份本地提交仅修改本仓指定 PWF，保留在途工作。IQS 和 Dashboard 的 GR-01 候选已核对规则文档可三方合并，实际切换沿原计划。

## 2026-12-04 五张 G8 施工卡验收

12 月 3 日派出的五张卡均已验收并合入各仓远端正式分支。按各仓新规则核对真实源码、测试输入、独审记录和实际合并版本。验收发现的问题在所属仓直接修复。

| 卡 | 合并后的业务版本 | 验收证据 |
| --- | --- | --- |
| ET-G01/G02 | `main@138c394d` | 统一工具和批量入口的供应商配置，显式关闭时零请求；缺配置保留原文件异常。Windows 和 Ubuntu 各 968 项通过。 [PR #9](https://github.com/zhengcb81/earnings-transcripts/pull/9) · [正式双平台](https://github.com/zhengcb81/earnings-transcripts/actions/runs/47444466479) |
| RF-G09/G10 | `main@3c222548` | 发布原始历史观测与覆盖缺口。沿用原批次双平台完整成功回执，合并只改动发布调度和计划文档，调度由本仓定向 CI 验证。 [PR #11](https://github.com/zhengcb81/revenue-forecast/pull/11) · [正式双平台](https://github.com/zhengcb81/revenue-forecast/actions/runs/47224059539) |
| SID-G02 至 G05 | `v2-clean-rewrite@e14a7eb1` | 巨潮分页把有效记录、续页和完整性分别判断，保留被错误总数或空页遮住的公告，原预算和期次边界保留。138 项定向及 4 项 CWP 组合通过；Windows 680 项、Ubuntu 674 项，另各 26 项安装验收与 7 子用例通过。 [PR #10](https://github.com/zhengcb81/StockInfoDownloader/pull/10) · [正式双平台](https://github.com/zhengcb81/StockInfoDownloader/actions/runs/47447151030) |
| IR-G06/G08 | `main@844d36e7` | 可选资料缺失时仍生成报告，未知满分的高分保留原义。等价测试绑定同一生成时间。两平台各 388 项和 118 个子用例通过。 [PR #9](https://github.com/zhengcb81/industry-research/pull/9) · [正式双平台](https://github.com/zhengcb81/industry-research/actions/runs/47444633152) |
| DASH-G02 | `main@6efeb46c` | 移除保存视图容量限制并读回完整列表；SQLite 读取和存储 JSON 失败走统一的公开错误。Windows 1,943 项、Linux 1,924 项 Python，两平台各 373 项前端通过。 [PR #13](https://github.com/zhengcb81/investment-dashboard/pull/13) · [正式双平台](https://github.com/zhengcb81/investment-dashboard/actions/runs/47443301440) |

SID 有一轮正式流程在最终独审结束前启动。发布以最终冻结版 `62068c36` 的完整成功回执为准。原 CWP 组合同时核对实际访问页数、候选 ID、披露截止日和共享预算。Dashboard 和 SID 使用专用发布分支执行既有正式矩阵，避免默认分支与实际维护线不一致时无法启动。

该登记对应五张卡的实际交付范围。跨仓门禁条目的其它入口、GR-01 的 IQS 与 Dashboard 切换按已有主线记录推进。本批使用离线夹具，真实供应商费用为零。

## 2026-12-04 十二仓验证规则同步

本轮落实 GR-01 耗时复盘。普通 PR 聚焦模块和原问题，返工按已验候选的增量及失败组，冻结批次一次正式全量，同版充分覆盖的成功回执复用。各模块写明自己的定向入口、公开消费者、正式验收和回执。此批只验证 PWF 文档与差异。普通 PR 自动选择、发布调度和启动环境的代码改造分开推进，现有业务候选仍沿原顺序。 [总控规则](priority-and-dispatch-20261202.md#模块提交与批次发布)

| 模块 | PWF 发布位置 | 计划与说明回执 |
| --- | --- | --- |
| company-wiki | `master`，本次说明发布 | [总控及 CWP 本仓入口](priority-and-dispatch-20261202.md#模块提交与批次发布) · [施工卡模板](harness_lanes/CARD_TEMPLATE.md) |
| filing-fetch | `main@0d3b1ead` | [本仓 PWF](https://github.com/zhengcb81/filing-fetch/blob/0d3b1ead91990828810b0a5b069442542272ddf6/docs/plans/s6-p3-07-filing-usecase/task_plan.md) · [PR #29](https://github.com/zhengcb81/filing-fetch/pull/29) |
| earnings-transcripts | `main@39098623` | [本仓 PWF](https://github.com/zhengcb81/earnings-transcripts/blob/39098623303eca930be0137638a928ad9f307039/docs/plans/s6-et-p3-08/task_plan.md) · [PR #11](https://github.com/zhengcb81/earnings-transcripts/pull/11) |
| StockInfoDLSimple | `v2-clean-rewrite@05002f41` | [本仓 PWF](https://github.com/zhengcb81/StockInfoDownloader/blob/05002f41469b73ab3b44a4c7cc25c48e8040066e/docs/plans/s6-p3-09-sid-package/task_plan.md) · [PR #9](https://github.com/zhengcb81/StockInfoDownloader/pull/9) |
| StockQA | `master@bccbedde` | [本仓 PWF](https://github.com/zhengcb81/StockQAbyLLM/blob/bccbeddeb1889476a2d38c3722ab2ba16caedfc5/docs/plans/s6-p3-01-stockqa/task_plan.md) · [PR #29](https://github.com/zhengcb81/StockQAbyLLM/pull/29) |
| invest-quick-scan | `master@018347b6` | [本仓 PWF](https://github.com/zhengcb81/invest-quick-scan/blob/018347b6fabf24ab357d095eb9ad578e409023dc/docs/plans/s6-p3-06-iqs/task_plan.md) · [PR #35](https://github.com/zhengcb81/invest-quick-scan/pull/35) |
| Dashboard | `main@139a0d67` | [本仓 PWF](https://github.com/zhengcb81/investment-dashboard/blob/139a0d67c2d62013783ed5755b238de6b2713b82/docs/plans/s6-p3-05-dashboard/task_plan.md) · [PR #12](https://github.com/zhengcb81/investment-dashboard/pull/12) |
| revenue-forecast | `main@a438086f` | [本仓 PWF](https://github.com/zhengcb81/revenue-forecast/blob/a438086f2d1a88b9657c30b4ba9ab82eb6da85e3/docs/plans/f4-s3-rf-2026-11-25/task_plan.md) · [PR #13](https://github.com/zhengcb81/revenue-forecast/pull/13) |
| industry-research | `main@53a1be54` | [本仓 PWF](https://github.com/zhengcb81/industry-research/blob/53a1be54e8989bc56ce5b7b928203311dd5cf64b/.planning/modularity-closeout-20261111/task_plan.md) · [PR #8](https://github.com/zhengcb81/industry-research/pull/8) |
| MeetingConverter | `master@7c849554` | [本仓 PWF](https://github.com/zhengcb81/MeetingConverter/blob/7c849554906e8dfc3685605297345da44d3b7763/docs/plans/s6-p3-12-mc/task_plan.md) · [PR #10](https://github.com/zhengcb81/MeetingConverter/pull/10) |
| StockWiki | 本地 `master@7367a3a0` | `docs/plans/s6-p3-stockwiki/task_plan.md`，Git 差异检查通过 |
| revenue-forecast-audit | 本地 `main@9a0a7ec2` | `docs/plans/company-pool-cycle-2026-10-09/task_plan.md`，Git 差异检查通过 |

StockWiki 与 Audit 已保留既有在途差异。IQS 文档两处与 GR-01 候选 `1b498486` 的三方合并探针均无冲突。

## 2026-12-04 GR-01 恢复

StockQA 正式批次已通过，Ubuntu 4,295 项、Windows 4,299 项，各另有 34 个子用例通过。独审通过后已合入 `master@e74c889080dc3e2fa5a4cf4a18cd54856f1f8bc9`。合并树与通过的 `af919270` 树 `8a678aede5135e59b922a8040894386f857bc0f0` 完全一致，沿用正式回执。 [StockQA PR #25](https://github.com/zhengcb81/StockQAbyLLM/pull/25) · [双平台验收](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/47431173327)

IQS 独审发现两处需同批修复。公开能力仍宣传已经移除的交互审批。交付、收件定位和导出仍读取当前登记，在同名任务重新绑定配置时可能偏离原作业。IQS 用既有冻结作业定位统一处理并复验，正式切换后再验 Dashboard。

[耗时复盘](findings.md#2026-12-04-gr-01-耗时复盘)

用户要求依照新流程恢复 GR-01。两个 401 失败和一个已付共享恢复失败在 StockQA 同批修复。区分供应商原始拒绝和下一次实际派发的费用判断。共享恢复只使用原作业及已验证输入。

StockQA 定向复验 37 项通过，包含真实历史原作业的共享恢复，102 行账目逐行一致，外部调用为零。独立源码审查通过。原提交钩子保留全项，Windows 钩子通过现有宿主适配保留 Git 空配置值后检查成功。冻结提交 `cc84502b97a3a13cad09ff69e2e796e2bdba8478` 已正常推送，正式双平台只手动触发一次。 [PR #25](https://github.com/zhengcb81/StockQAbyLLM/pull/25) · [定向 CI](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/47425551588) · [正式全量](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/47426817850)

IQS 切换需保留完整题库中的精确选题、主体和原工作定位。只按裸 manifest 进入会扩大选题，StockQA 所属接口与 IQS 绑定分别在本仓处理。切换次序仍为 StockQA、IQS、Dashboard，随后核对旧审批入口确实无消费者。

## 2026-12-04　流程调整，业务施工暂停

模块 owner 按变更范围测试、修本卡问题并交可合并 PR。批次负责人只在冻结发布候选上跑一次全量，复用同版成功结果。总控仅验跨仓接缝。旧门禁按公开行为保留回归，实际发单 owner 在新增付费处判断预算。原业务发布计数和暂停点见下方记录。[执行规则](priority-and-dispatch-20261202.md#模块提交与批次发布) · [施工卡模板](harness_lanes/CARD_TEMPLATE.md)

### 十二仓流程并线回执

10 个远端仓的最终 PR 均已通过定向 CI 并入正式分支。StockWiki 和 revenue-forecast-audit 均无远端，各通过 4 项流程自测后快进本地主线。

| 仓库 | 正式分支与合并版本 | 验证记录 |
|---|---|---|
| investment-dashboard | `main@0a712817` | [PR #11](https://github.com/zhengcb81/investment-dashboard/pull/11) · [定向 CI](https://github.com/zhengcb81/investment-dashboard/actions/runs/47417372275) |
| company-wiki | `master@021f889e` | [PR #50](https://github.com/zhengcb81/company-wiki/pull/50) · [定向 CI](https://github.com/zhengcb81/company-wiki/actions/runs/47417646538) |
| filing-fetch | `main@e6d6c839` | [PR #28](https://github.com/zhengcb81/filing-fetch/pull/28) · [定向 CI](https://github.com/zhengcb81/filing-fetch/actions/runs/47418454437) |
| earnings-transcripts | `main@163c93af` | [PR #10](https://github.com/zhengcb81/earnings-transcripts/pull/10) · [定向 CI](https://github.com/zhengcb81/earnings-transcripts/actions/runs/47418457554) |
| StockInfoDownloader | `v2-clean-rewrite@974079d8` | [PR #8](https://github.com/zhengcb81/StockInfoDownloader/pull/8) · [定向 CI](https://github.com/zhengcb81/StockInfoDownloader/actions/runs/47418648845) |
| invest-quick-scan | `master@ecd82fe4` | [PR #34](https://github.com/zhengcb81/invest-quick-scan/pull/34) · [定向 CI](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47418686802) |
| MeetingConverter | `master@48f0a896` | [PR #9](https://github.com/zhengcb81/MeetingConverter/pull/9) · [定向 CI](https://github.com/zhengcb81/MeetingConverter/actions/runs/47418675954) |
| industry-research | `main@ccb25f3c` | [PR #7](https://github.com/zhengcb81/industry-research/pull/7) · [定向 CI](https://github.com/zhengcb81/industry-research/actions/runs/47418663564) |
| StockQAbyLLM | `master@97684b63` | [PR #26](https://github.com/zhengcb81/StockQAbyLLM/pull/26) · [定向 CI](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/47418646020) |
| revenue-forecast | `main@ea2c9e55` | [PR #12](https://github.com/zhengcb81/revenue-forecast/pull/12) · [定向 CI](https://github.com/zhengcb81/revenue-forecast/actions/runs/47418582535) |
| StockWiki | `master@96ef24ed` | 本地流程自测 4 项通过 |
| revenue-forecast-audit | `main@5a40d3d7` | 本地流程自测 4 项通过 |

ET 和 FF 的初版 CI 把流程文件名 `receipt` 匹配到了业务测试。收紧匹配范围后，最终候选分别通过 4 项和 6 项相关检查。Dashboard 通过 7 项流程检查。发布结果复用及失败结果失效已用流程夹具验证。本次未启动发布全量、业务联调、监听或付费调用，业务施工继续暂停。

## 2026-12-03　两批外包 11/11 已并线，业务门禁继续清理

### 正式发布与在验收版本

- StockWiki 的 GR-01 服务端兼容版 `17f7b6b745c02473910c5dda8b5706fd98930fac` 已快进本地 `master`。冻结树 `269331aa7f4f`，总控对最终源码独立复跑四项全过，前一版的九项独立测试覆盖实际管道、原收据冷读和错主体。新增故障实测用原 run/attempt 在新进程冷读到 QA 的既有诊断。9 项原有 tracked 改动及原有未跟踪内容不变。本仓无配置远端。
- StockQA 用真实双实例复现并消除了额度变动引起的整份版本误拒。原路线按现行 2 美元真实余额准入，下一笔超额被拒；换 provider、计价来源或币种分别报告不匹配。61 项及 15 个子用例通过。CATL 历史发布与预检从原账本冷读，102 行费用保持原样。高级共享、题包、恢复和封存还需统一 native 输入来源。两仓组合与 StockQA 正式发布尚在 GR-01 服务端阶段，IQS 和 Dashboard 待切。
- 按用户调整，把同类问题归到整批删除。新工作与历史冷读共用作业定位，费用只在实际新派发处判断。两仓同源测试中，StockWiki 的首次非交互刷新、同键重放与新进程冷读均返回同一收据，发送为零。已取到真实双仓成员与工作预演，发布终态留给最终合流一并验证。已启动的中间合流树 `5fe90128` 前 113 项通过；CATL 组合用的 CompanyAgent 测试组件未加入独立环境，首个用例因此未执行到业务判断。记入最终验收的夹具定位，不重跑这棵中间树。

- GR-01 已依 §5.1 进入服务端并行改造，StockQA 工区 `C:/Temp/s6a/g8-qa-budget`，StockWiki 工区 `C:/Temp/s6a/sw-g1`。准备在真实 CLI 和隔离原账本验证旧请求兼容、已付结果冷读一次、新请求仅按实际额度，以及同一个研究动作的非交互执行。
- StockQA 的同组基线新增五项红灯、九项正反对照通过。现金和预付 MCP 都会因另一题的未决初始化拒绝新题。Tavily 的 2 credits 实际高于该尝试预留，同公司另一条 Brave 路线却被挡，另一个公司走原 Tavily 费率却获放行。由原账本保存历史费用，超报价只影响同一账户和费率路线。StockWiki 已从正式 `4a1a3bc2` 冻结入口，并用真实管道复现资格拒绝；保留既有事实主体和业务请求范围，统一去除重复人工交互。
- StockQA 原账本和 StockWiki 采用收据分别归各自的模块。两仓保持现有公开 DTO 和原件定位，待服务端同版独审再切消费者。IQS 的准备、恢复、已付封存以及收件人查询都列入切换；Dashboard 的另一个 M7 在途工区单独保护。
- 服务端复验中，StockQA 账本和普通入口第一轮 346 项、10 个子用例通过；增加了旧参数仍可调用、原账本读回和 v28 迁移的对照。StockWiki 的 `49bf9449` 冻结树独立跑 9 项全过，覆盖无终端、原工作重新打开、错主体及任务/部署路径混淆。真实 CATL 的两项已付研究在 StockQA 的独立库可发布并重复取回，费用表未改变。真实组合额外确认两类同根问题：只读子进程不应向源码目录写日志，已有原件的历史回读应沿用落盘的来源印记。统一在本轮合流处理，当前证据不代表最终整组发布。

- **GR-01 服务端进入统一设计。** StockQA 的 Brave 第一题已有结果、费用待核，仅用 1/10 次、预留 1/25 美元、在途为零。冷开同库，第二道不同题仍报 `external_search_unresolved`。预付 MCP 还有 2,400,000 额度且占用为零，第一题结果未知也会连带挡住第二题。已完成的预付序列可从原单复用且新增发送 0。搜索账本与 MCP 阶段账本共享了按公司和范围遍历历史的准入决定。跨路由费率边界是代码线索，另记待证。StockQA 旧库确认、单笔费用、发送去重及合法的新步骤由同组用例核对。参考本仓 `docs/plans/s6-p3-01-stockqa/findings.md`。
- StockWiki 基线 `4a1a3bc2` 的 SW-G01–05 已按同一套临时输入调查。现有刷新、已知付费响应、资格三个公开入口均因没有交互终端误拒，在业务输入相同时三个正对照全部成功。旧委托及保存研究发布另依赖能力文件；已有可信材料重放不应再走一次人工许可。当前主工区已有其他项目的研究框架和测试改动，在该工作区只读取证。先由两仓分别提出覆盖各自全部入口的设计，再做 IQS 与 Dashboard 消费者切换。冻结发现不计为清除门禁。

- CWP [#49](https://github.com/zhengcb81/company-wiki/pull/49) 已合入 `e403b878`，冻结源码 `3c269456` 的[正式 CI](https://github.com/zhengcb81/company-wiki/actions/runs/47193216161) 27/27。Linux 六轮共 270 个任务；Windows 独立双进程确认空轮询让出写事务，已有或换代的租约仍只处理一次。这是队列工程修复，业务门禁计数不变。
- FF [#27](https://github.com/zhengcb81/filing-fetch/pull/27) 已合入 `f271fb43`，本仓 PWF 已推 `453ad940`。冻结源码 `78216ff0` 的[正式 CI](https://github.com/zhengcb81/filing-fetch/actions/runs/47195823389) 7/7，Linux 2,137 项、Windows 2,154 项。总控用固定的 CWP 版本复跑 28 项，两个输出入口都能保留来源模块实际返回的缺件或阻断，并按本次请求限额工作，复验新增下载与供应商字节均为零。FF-G03 仍需待 ET 的兼容卡交付后收掉余下的 FMP 专用路径。
- StockQA 已暂存可复现候选 Git 树 `0b38245686b4168dfbf086b7e26b236a8bc27e7b`，独立审查直接从冻结树取源码，五次冷开 SQLite 进入公开发送入口，原单重放、相同 SDK 标签换输入、相同输入换独立执行的累计预留为 1→1→2→2→3，实际供应商调用与费用均为零。较早一轮扩大回归发现 17 项失败，修正后一组 19 项定向重跑通过，扩大回归尚待整组复验。提交时 Windows 的 pre-commit 宿主恢复环境，两个合法空值在原生 Git 子进程中丢失。同一工区的只读命令在恢复前退出 0，恢复后退出 128。此项记为开发工具问题，候选未发布，不计业务门禁。
- StockWiki 在 `4a1a3bc2` 对照刷新 CLI 的 15 个选择器与工作决策、资格入口。用 `tests/test_quick_scan_refresh_delegation.py`、`tests/test_quick_scan_work_decision_owner.py` 及 `interop/test_c06_qualification_review.py` 的同一来源和幂等键，在管道输入和原确认入口间切换即可复现。真实非交互资格调用新增反馈日志，但原来的三份 SQLite 与主体策略字节均未改。保存发布目前只验证到资格检查，未执行实际发布。

- CWP [#48](https://github.com/zhengcb81/company-wiki/pull/48) 已正式并入 `74a78d6c`。[27 项 CI](https://github.com/zhengcb81/company-wiki/actions/runs/47190453312)及[来源集成](https://github.com/zhengcb81/company-wiki/actions/runs/47190453327)通过。总控用 ET 的真实公开格式夹具做了独立 CLI 冷读，630 字节原件只存一次，两种提取范围可分别记录，同长度改一个字节则拒绝。该发布只关闭 CWP 接收缺口，ET→FF→CWP 整链仍待组合。

- 总控复查实际执行顺序：原 PWF 已要求按共同根因组批。IQS-G07 的原件、研究、目录、筛选池和设置分别发过版本，整行仍开放。IQS [#33](https://github.com/zhengcb81/invest-quick-scan/pull/33) 修正真实业务库与诊断日志的验收归属，正式合并 `ad28bb5a`，本仓 PWF `2a188a6b`，[六项 CI](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47192116784)通过。该工程修复不给业务台账扣项。
- 当前主攻 GR-01 服务端。StockQA 双进程独审已验证模型预算、旧 writer 不回退限额、同作业不重复发送、同一内容的新步骤可运行。外部搜索还有按实体/范围遍历旧操作、再调用旧续跑判断的路径；其余入口按同一预算决策矩阵检查，SQA-G11 未结。StockWiki 在原服务端范围核查三处 TTY、旧委托和非交互公开入口。五张已派卡照原范围开展。

- IQS [#32](https://github.com/zhengcb81/invest-quick-scan/pull/32) 已并入 `9aa3de05`，本仓 PWF `832286bf`。冻结源码 `aa9f3d8e` 的 [六项 CI](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47188508650) 全绿。公开入口接收 2,185,812 字节、2,200 项设置，重启后完整读回；并发写得到 200/409。IQS-G07 尚有其他入口。另有 [#33](https://github.com/zhengcb81/invest-quick-scan/pull/33) 区分历史集成测试中的诊断写入和真实业务修改。
- 总控独审用双进程复现 StockQA 单笔待结算会阻断另一家公司、旧客户端会把收紧的费用上限写回、同一未知付费作业换尝试号后可重复申请。已用真实 SQLite 和原版客户端复现，费用记录与原作业恢复分别补测，本仓候选待独审发布。
- CWP [#47](https://github.com/zhengcb81/company-wiki/pull/47) 的字符集候选已纳入空队列修复，冻结为 `5ae8f726`，原生组合 19 项通过。[主 CI 27/27](https://github.com/zhengcb81/company-wiki/actions/runs/47194281632)及[来源集成 1/1](https://github.com/zhengcb81/company-wiki/actions/runs/47194281916)全过，已合入 `ba3f7091`。与 [#40](https://github.com/zhengcb81/company-wiki/pull/40) 的日本市场、语言和长证券 ID 正反例合并验收，CWP-G12 整行结清，当前剩 105 项。

- MeetingConverter [#8](https://github.com/zhengcb81/MeetingConverter/pull/8) 已并入正式 master 05ab0d6a，本仓 PWF 2aeaae6c。源码 5a80fc1e 的[正式双平台 CI](https://github.com/zhengcb81/MeetingConverter/actions/runs/47184355030)通过，Windows 455 项、Linux 451 项，另各自 26 项工具自检。独审使用未知后缀的 307,451 字节双声道媒体，核对实际 MP3、PCM、按用户段长生成文本，以及原件 SHA、时间戳和零付费。旧 PyAV 17 与托管 PyAV 19 均已验证。按原台账结清 MC-G02、G03、G04，剩 106 项。

- 12 月 3 日恢复实施。CWP [#45](https://github.com/zhengcb81/company-wiki/pull/45) 冻结源码 `cfe8bfb7` 已合并主线 `523d9d4e`。[主 CI 27/27](https://github.com/zhengcb81/company-wiki/actions/runs/47050200476)及[来源集成 1/1](https://github.com/zhengcb81/company-wiki/actions/runs/47050200542)全绿。把 G11 历史 SEC 与 G14 合并后，Windows 公开原件归属、错误主体、可恢复失败、并行扫描和历史发行人等 14 项通过，耗时 8.23 秒。正式合并与本地所测的源码、脚本、测试及 workflow 无差异。G14 剩余跨进程发布锁与强停接续继续开放。
- 复核发现两组同根误拒。IQS 设置 owner 能保存 2,200 条设置，旧 HTTP 入口的 2,185,812 字节请求被拒，启动器和快照读取器重复限制同一文件。MC 本地保存的 Wave64 和 WavPack 原件可由解码器处理，两个转录适配器仍被格式名表挡住。两仓均在独立目录复现并开始修复。用户已将第三批五张[施工卡](priority-and-dispatch-20261202.md#12-月-3-日可独立开工的五仓)交给对应 harness，共覆盖 11 个冻结 ID。待正式交付后逐卡验收。

- CWP-G15 [#42](https://github.com/zhengcb81/company-wiki/pull/42) 已并入 `f38a3090`，冻结 `b015f068` 的 [正式 CI 27/27](https://github.com/zhengcb81/company-wiki/actions/runs/47025305296) 及来源集成通过。额外独审找出少字原生 PDF 误判，以及纯图本该进 OCR 却只报空文档。修复统一在旧 PDF 所属解析边界，用真实页面区分可读正文、可见光栅来源和空页，保留原件字节与经规范化的段落定位。原生独立 46 项加三个可见面积对照。
- Filing-fetch [#25](https://github.com/zhengcb81/filing-fetch/pull/25) 已并入 `6f58bde`，RF [#9](https://github.com/zhengcb81/revenue-forecast/pull/9) 已并入 `afd19f08`，两个本仓 PWF 已推送。CWP→FF→RF 两条公开路径用实际原始预算拒绝复验，下载及外部请求均为零。CWP [#41](https://github.com/zhengcb81/company-wiki/pull/41) 前两轮新版分别暴露组合 CI 固定旧依赖和公开限额类型的延迟导入。已将公开组合固定实际已发布的 FF/RF 版本，使用模块级边界，原失败定向 11 项通过。最新 `c025e1d7` [正式 CI](https://github.com/zhengcb81/company-wiki/actions/runs/47035943442)与[来源集成](https://github.com/zhengcb81/company-wiki/actions/runs/47035943441)在同一候选登记。
- IQS [#26](https://github.com/zhengcb81/invest-quick-scan/pull/26) 的原件读取切片已并入 `04b9330`，本仓 PWF `77ec5f4`。[精确 CI 6/6](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47024734815)，本机 201 项、独立 10 项。以前 512 KiB 的重复验收上限不再挡住已有原件，同一 SHA、实际请求容量和可公开身份仍经原合同验证。原包更广的队列、HTTP、分页是同条目剩余职责。
- CWP-G10 [#41](https://github.com/zhengcb81/company-wiki/pull/41) 已并入 `3fb80690`。`c025e1d7` 的 [正式 CI 27/27](https://github.com/zhengcb81/company-wiki/actions/runs/47035943442)及[来源集成](https://github.com/zhengcb81/company-wiki/actions/runs/47035943441)通过。取消虚设的 16 个候选默认限额，正常根内接点可读。坏 sidecar、占位或不相关组只影响自身，原件 SHA、真实限定和路径越界保护继续生效。FF/RF 使用各自已发布的诊断合同，三仓公开复验 2/2，下载和真实请求为零。全项销账。
- CWP-G08 [#43](https://github.com/zhengcb81/company-wiki/pull/43) 已并入 `a904b3b7`。`7bdf1782` 的 [正式 CI 27/27](https://github.com/zhengcb81/company-wiki/actions/runs/47035963060)及[来源集成](https://github.com/zhengcb81/company-wiki/actions/runs/47035963115)通过，GitHub 合并原件树与实际本机组合一致。锁定视图的三公开入口 2/2、错误身份和原号恢复等 10 项对照通过。FF `3275543c` 显式采用候选按新主线复验，随后再做摘要、缓存和 RF 实际采用。整项继续开放。
- CWP-G12/G16 [#40](https://github.com/zhengcb81/company-wiki/pull/40) 已并入 `35805394`。`9de2dd02` 的 [正式 CI 27/27](https://github.com/zhengcb81/company-wiki/actions/runs/47028474983) 与[来源集成](https://github.com/zhengcb81/company-wiki/actions/runs/47028474986)通过。前两版的延迟导入和私有导入已收敛为归一化公开接口。G16 的大 DOCX 与大 OCR 传输可按实际预算通过，整项销账。G12 的市场、语言和有语言线索的编码已发布，只有 HTTP 头提供编码时的持久化与回放仍需复验。
- CWP-G14 [#44](https://github.com/zhengcb81/company-wiki/pull/44) 的 `9316a036` 通过 [正式 CI 27/27](https://github.com/zhengcb81/company-wiki/actions/runs/47031119350) 和[来源集成](https://github.com/zhengcb81/company-wiki/actions/runs/47031119403)，已合并 `951641bf`。文件读、解析和哈希移出 SQLite 写事务，入事务后以短检查防止等锁期间替换原件。
- CWP-G11 [#46](https://github.com/zhengcb81/company-wiki/pull/46) 的 `40c5bb95` 保留本地可选预算、退市发行人诊断和实际来源封面校验。103 项联合回归、推送自测 23 项、[正式 CI 27/27](https://github.com/zhengcb81/company-wiki/actions/runs/47049726562)及[来源集成](https://github.com/zhengcb81/company-wiki/actions/runs/47049726886)通过，合入 `b2fa1b4c`。旧纯 HTML 年报及注册资料的可信回执模式仍待继续。
- CWP-G14 #45 的前序验收共覆盖 115 项组合回归和 23 项推送自测。首轮 CI 暴露的跨层导入、旧登记预期及事务故障注入已修正。本轮最终合并和 G11 组合见本节首条。
- IQS-G07 作业分页 [#29](https://github.com/zhengcb81/invest-quick-scan/pull/29) 已并入 `232fdf6`，真实 203 条作业分页全读。研究引用 [#30](https://github.com/zhengcb81/invest-quick-scan/pull/30) 已并入 `21098a8e`，1,501 条的原始引用和 URL 经本仓 176 项、独审 11 项及 [正式 CI 6/6](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47040586937)覆盖。实际读取与持久化容量保持原界面，研究筛选池、回环资源处理另行复验。
- CWP-G12 HTTP 字符集的 A+B 本地冻结 `254289a1`。只靠 HTTP 头的 GB18030 HTML 经真实 AUTO 命令生成证据，另一进程读回原摘要，原件网络桩与模型桩各一调用，热回放新增为零；同一原件按另一实际解码生成的版本无法命中旧缓存。当前组合 139 项、Ruff 和 mypy 通过。待同 G14 与新主线复验发布。旧电话会 HTML 独立定位解析另行核对。
- RF-G08 [#10](https://github.com/zhengcb81/revenue-forecast/pull/10) 的 `a8193312` 修复草稿在输入、计算和输出三处重复套用发表要求。数学与敏感性相同，缺采集凭据的远端主张按实际未核验展示，正式要求仍生效。首轮 CI 发现的历史调用签名、F4 故障注入和职责复杂度已修复，104 项本地组合、独审 36 项与[正式双平台 CI](https://github.com/zhengcb81/revenue-forecast/actions/runs/47052283404)通过，合入 `1cafff4a`，RF 本仓 PWF 已推 `01a710d0`，整项销账。
- FF 的 CWP→ET 指定视图 [#26](https://github.com/zhengcb81/filing-fetch/pull/26) 在 `e23dcc02` 补上跨平台 CI 真实测试所需的两个冻结公开依赖，现有覆盖聚合继续要求这两项实际执行。[正式 CI 7/7](https://github.com/zhengcb81/filing-fetch/actions/runs/47051479614)，合入 `b3506dd0`。默认查询保持安排，指定视图的摘要缓存和 RF 实际采用继续保留在 CWP-G08。
- IQS-G07 筛选池分页 [#31](https://github.com/zhengcb81/invest-quick-scan/pull/31) 的 `675d7753` 经[正式 CI 6/6](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47051065884)合入 `4163d24e`，本仓 PWF `436399b8`。公开入口实测分两页带回 101 行和 18,180 条引用。另一真实设置用例中，设置 owner 可保存 2,200 条，2,185,812 字节的同一请求被 HTTP 通用 1 MiB 拒绝且无写入。恢复后由设置 owner 定义该入口的真实容量并保留现有原子更新，暂未实施。

### 暂停交接

- 门禁清理按用户要求暂停。G14 隔离工作区 `C:/Temp/s6a/cwpub` 保留未提交的预合流，包含已发布 G11 的 `40c5bb95`。自动合流没有冲突，整组本机复验达到执行器时间上限，缺最终收据。恢复时先对齐已发布的 G11 基线，用带逐项进度的定向测试核对两者共同经过的来源归属和扫描路径。继续沿用 #45 已冻结版本的正式 CI 作为该版本的证据。
- G12 停在本地完成、待新版基线独审与正式 CI，暂无 PR。CWP-G08 的指定电话会接线已发布，真实摘要、缓存恢复和 RF 实际采用仍是后续组合项。
- IQS 设置入口的真实 413 已复现，工作区暂无代码修改。恢复沿筛选池分页发布后的同仓分支，使用之前的 2.19 MB 设置夹具，并保留原子版本匹配、CSRF 和其他路由边界。
- MeetingConverter G02–G04 的本地媒体与配置边界留在隔离工作区 `C:/Temp/s6a/mc-g01-root` 的 `codex/s6-mc-g01-owner-acceptance`。真实格式、短配置与 Windows 长路径冷读复验通过。最后 14 项含全组发现的 10 个失败及 4 项对照，全部通过。本仓 PWF 记录到这一版，恢复后先独审和运行同版完整矩阵，再发布。
- IQS-G16 完整验收。临时主体沿真实 StockWiki G2b 原始标识通过本仓公开研究接口，历史零值按证据原样复核，发布真实交付仍使用其所属正式确认规则。修订 [#28](https://github.com/zhengcb81/invest-quick-scan/pull/28) 的 128 项及 61 子例、9 项独立复验和 [同版 CI 6/6](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47036177335) 通过，合并 `5c40fbce`，本仓 PWF `f8497bb9`。单独的 G07 完整作业分页 [#29](https://github.com/zhengcb81/invest-quick-scan/pull/29) 进入 CI。
- IQS-G16 历史回答回放 [#27](https://github.com/zhengcb81/invest-quick-scan/pull/27) 已并入 `9e77ef1`，本仓 PWF `0c18d64`。从实际公开入口离线核对 43 问档案，可信零观察仍可读取，无新增发布或费用。[正式 CI 6/6](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47031549427)及独审 10 项通过，真实临时主体的归属和发布规则另行核验。

- **CWP-G02 已发布。** [`a81be201`](https://github.com/zhengcb81/company-wiki/pull/35) 经本仓定向 1,333 项、原红灯相关 158 项独立复验及 [正式 CI 27/27](https://github.com/zhengcb81/company-wiki/actions/runs/47013718388)、[来源集成](https://github.com/zhengcb81/company-wiki/actions/runs/47013718394) 后并入 `e059d4f9`。把来源材料是否有用与模型排序解耦，包含实际 SEC 文档收入确认、定性业务范围和经营驱动原文的严格定位复验。
- **Audit-G04 已在本地发布。** 源 `06b7f630` 独立 30 项加 16 子例，组合 54 项加 16 子例，本地主线 `f7e4dd28`。5,000 份历史已验证的按 SHA 原件可按原路径读回，新原件按 SHA 分片，真正的进程级磁盘预算照常生效。Audit 的 G01–G10 全部按各自证据验收，G11–G13 保留真实保护。
- **ET G08 生产者已发布，CWP 消费者仍在实施。** `18107d3e` 的 156 项本仓和 ROOT 独立 16 项通过，真实 CLI 和 worker 以离线桩收取一次并保留全原始数组。无关证券或期次不升级为整个查询失败，目标本身身份不明或真正歧义继续如实报告。[ET #8](https://github.com/zhengcb81/earnings-transcripts/pull/8) 经[双平台正式 CI](https://github.com/zhengcb81/earnings-transcripts/actions/runs/47019915865) 合入 `3d0a4997`，本仓 PWF 已推 `569528f`。CWP 已复验收据和原文定位 55 项，独审发现 Python 3.10 的 Z 时区兼容与静态类型缺口，已在 `6d92b027` 修订，49 项定向测试和实际离线 ET → CWP 收据及 UTF-8 定位通过。持久视图与多记录冷读验收仍打开。
- **CWP G10 / G12–G16 在正式验证。** [#41](https://github.com/zhengcb81/company-wiki/pull/41) 加真实 Windows 根内接点、越界及循环反例，源码 `7d56e5fc` 原生 221 项、独立 67 项绿。发现公共 ensure 的预算收据仍要求旧固定数值，需跟可选附属元数据一起补回归后再放行。FF 入口也需沿自己的只读协议保留 CWP 的空候选限额与本地读取观察，先做兼容消费者再接供应者。 [#40](https://github.com/zhengcb81/company-wiki/pull/40) 首次正式架构检查发现跨层局部导入。移为共享编码轻量接口，架构和导入 48 项、正常推送 23 项绿，重新冻结 `9ed40dcd`。[修正后 CI](https://github.com/zhengcb81/company-wiki/actions/runs/47020888570)。

- CWP-G15 兼容 PDF 的短正文和 CRLF/NFC 误拒已按 TDD 修复。独立临时生成 PDF 的实际旧提取入口、原文回读与架构 31 项通过，正式验收待续。
- CWP-G04 已付发布恢复切片通过 [正式 CI 27/27](https://github.com/zhengcb81/company-wiki/actions/runs/47013930592) 与 [来源集成](https://github.com/zhengcb81/company-wiki/actions/runs/47013930710)，[PR #37](https://github.com/zhengcb81/company-wiki/pull/37) 并入 `a75d3e539`。恢复原作业采用当初已生成且可验真的产物，移除与之无关的当前提示文件检查。实际离线组合第一次生成一次，已有结果恢复新增请求和费用均为零。仍保留在途工作与未知结算的真实配置和恢复条件。
- CWP-G09 的官网索引已通过 [正式 CI 27/27](https://github.com/zhengcb81/company-wiki/actions/runs/47013133984) 和 [来源集成](https://github.com/zhengcb81/company-wiki/actions/runs/47013133995)，[PR #39](https://github.com/zhengcb81/company-wiki/pull/39) 并入 `0e448c601`。两条原则在同一发现入口生效：有效预算由请求所有者统一计量，一个免费 URL 的失败不能中止其他 URL。
- RFA-G01 的读回继承调用方真实超时，`72b9ecfc` 已独审 30 项并并入本地 `16b271f6`。RFA-G03 已移除公司池状态与描述等展示尺寸对原子写入的限制，超过 300 KiB 的 50 公司状态及旧作业冷读通过。`05266d5c` 独立 60 项加 3 子例，组合 90 项加 3 子例，已并入 Audit 本地 `bd819a0c`。Audit 未配置远端。
- RFA-G02 的完整摘要产物已并入 Audit 本地 `b86e3e75`。源 `bbea2ebe` 经 ROOT 独立复验实际 CLI 两项，组合 171 项加 12 子例。5,000 片段和 5,000 结论的对照保留末尾引用和未知状态，产物超过 35 MB，显式总输入预算单点执行。
- IQS-G10 的只读外围扩展 [PR #23](https://github.com/zhengcb81/invest-quick-scan/pull/23) 经 [正式 CI 6/6](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47015600506) 合入 `a63f2fbd`，本仓 PWF `18f52e23`。嵌套业务字段冲突、原始输入 SHA 和身份按所属模块校验。IQS-G17 [#24](https://github.com/zhengcb81/invest-quick-scan/pull/24) 同版 6/6 后并入 `2d029097`，本仓 PWF `d0304e4f`。同一实体、同一范围的旧回执与身份小修订可以带提示复用，真的主体或期间冲突仍按 owner 界定。IQS-G16 的有证据零事实切片 [#25](https://github.com/zhengcb81/invest-quick-scan/pull/25) 同版 6/6 后并入 `b3a7b2cd`；其余临时实体和显式历史包复验仍打开。
- CWP-G12/G16 在 [PR #40](https://github.com/zhengcb81/company-wiki/pull/40) 冻结 `fde349c0`，通过 132 项组合测试、23 项推送自测；简体页面语言提示给出额外的字符集证据，保留西文识别。DOCX/OCR 用真实文档与原件数据流正反例验证指定预算。HTTP 只在响应头声明编码的原文仍需一个能冷读的来源观测；[主 CI](https://github.com/zhengcb81/company-wiki/actions/runs/47017652064) 在跑，[来源集成](https://github.com/zhengcb81/company-wiki/actions/runs/47017652018) 已绿。
- CWP-G10 本地原件数量及占位子项冻结 `607655b80`，136 项测试与正常钩子通过。独审找到了同目录同范围两份不同原件的假 `ready`，已补 RED/GREEN 并复验真实 `ambiguous`。签入这一子项后继续查验实际 Windows 目录接点；整条 G10 未销账。
- CWP-G08 多记录按本仓边界推进。ET 首个冻结版本 `fa298320` 的 CLI 传输由 ROOT 独立复验 11 项；复查发现它会把一条可明确排除的其他证券或期次记录升级为整批失败，ET 修订中。CWP 消费者从完整原数组确认记录位置、身份、展开时间和内容 SHA，首轮 42 项通过。存储记录视图、冷读和 ET→CWP 公开组合验收仍打开。


- 九张历史交付逐一核对。八个远端发布分支均包含原合并，后续仅有验收和 PWF 提交。Audit 的 main 已包含原指针改造及下列后续修复。九个作者工作树均无交接后的新增生产源码。
- SW-G12 品质标记子项从作者 2e161709 接收。补上空白、非文本、重复等协议形状回归，兼容新的非空品质标记并保留顺序和原文定位。源码 9160cba3，本仓测试及独审各 35 项通过。合入本地 master 4a1a3bc2 并更新本仓 PWF。该仓无远端。在途工作树原内容已逐项核对。
- IQS-G05 透镜子项从原交接接收，首轮 CI 发现缺少离线清单登记。修正后 25 项本地验证和双平台 6/6 通过。另从实际 CLI 复验六种情况、已冻结题包 56 文件不变、wheel 从空目录运行、零付费。行为 2780fae3，合入 master 37eaaedb，本仓 PWF 20e92482 已推送。[PR #20](https://github.com/zhengcb81/invest-quick-scan/pull/20) · [正式 CI](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47000864396)。
- RFA 文件读取补验已完成。普通和精确读取均删除默认 128 层门，调用者仍可设真实字节、时间及 token 工作上限。固定夹具走公开 CLI 验到 6,000 层。独审复现极端指数中止整批，修正后独立坏文件只影响自己的条目。精确源码 d6c93f2e 的本仓 193 项、74 子例通过并获独审，发布与 PWF 均在本地 main a47e0222。该仓无远端。
- CWP G01 拆开物理表和摘要，已并入 master 79d9ba7d。独审 285/285，正式 CI 27/27，公开资料链通过。[PR #34](https://github.com/zhengcb81/company-wiki/pull/34) · [CI](https://github.com/zhengcb81/company-wiki/actions/runs/47002914878)。已冻结三种分部表和固定容量门的反例。真实药明康德年报第 183 页和金山云中报第 12 页通过几何探测，微软 10-K 实际第 14 张表有 88 个来源引用，四个分部同比值保持精确 DOM 定位。微软的 general_table 是未声称用途的标注。这些检查只验原页/表与直接读取。
- CWP-G02 独审找到真实微软 10-K 的受限增长原因漏掉，以及无事实载荷的目标词被提前。改用来源层共用的分句与论据结构，完整保留限定，定性策略、收入确认仍明确为披露内容。最终候选 06e2bf6f 同版 392 项，前一等效实现的整组 2,405 项通过。公开资料链通过；正式矩阵发现未经论据支持的英语套话和中文会计解释仍被提升为摘要材料，在 a81be201 要求因果解释有本句绑定的具体论据，从而保留原文可读性与真实摘要选材。四个原失败文件 158 项由总控独立复验，模块整组 1,333 项通过，微软实物原文及三个不同 DOM 定位保留。新版正式矩阵已经启动。[PR #35](https://github.com/zhengcb81/company-wiki/pull/35) · [同版 CI](https://github.com/zhengcb81/company-wiki/actions/runs/47008024074)。
- RFA-G01 清理文件、总字节、事件和运行时间的默认固定门。显式限制由唯一读取 owner 执行。两份超过 5 MiB 的真实文件夹具在缺省和 20 MiB 下可查，超过 4,096 条的事件仍可对齐。精确 f62057e6 本仓 209 项加 74 子例，独审 15/15，已入本地 main adf0b27c。独立便携工具的历史重复限制另有本仓记录。
- CWP-G06 已在 PDF 增强调用链找到同一个上限在配置、页帧、旧响应、缓存和对齐重复执行。已跑到 24 页、32 KiB 以上密集原文和 2,050 条实际子流程结果。独审另外发现 stderr 溢出会丢整页、65 个对齐原文块被拒。改动后定向 142 项，独审复验四项。首次完整 CI 暴露两项已退休常量仍写在公开接口清单中。现登记实际运行时清单接口，22 项架构及隔离测试通过，新版 3a17c156 正式 CI 27/27、公开资料链 1/1，已并入 master def5fba6。测试使用可复现的进程夹具；未使用真实外部 OCR 服务。[PR #36](https://github.com/zhengcb81/company-wiki/pull/36) · [同版 CI](https://github.com/zhengcb81/company-wiki/actions/runs/47009372337)。
- IQS-G06/G07 只读预览子项经本仓与独审各 79 项，从公开命令打开 14,786,770 字节、19,900 条的过期冻结预览，原历史状态和身份仍可核对，零外部请求。原 StockWiki 运行确认接口仍兼容。精确 e031c51e 正式 CI 6/6，已合入 master 76710c7e，本仓 PWF e7a182f8。两条台账 ID 仍有其他职责待处理。[IQS #21](https://github.com/zhengcb81/invest-quick-scan/pull/21) · [正式 CI](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47005073072)。
- CWP-G05 源目录已与旧启用片区、快照和哈希脱钩。在已发布 f2a6b05b 的隔离原入口连跑两次，损坏旧快照保持原字节，目录只登记一个已验 SHA 的原文。旧维护命令已退役，历史兼容读取器仍按其原用途验证收据。
- CWP-G17 已发布实现复验 11/11。摘要和原文引用里的路径字样按来源文字保留，存储位置字段仍由公开证据契约约束。两条旧门禁已在主线，无需变更生产代码。
- CWP-G04 完成已付产物的发布恢复切片。精确 c3a80182 有 32 项与独审。真实 CLI 经本地替身先形成已付尚未激活的出版物，改坏原件仍拒绝并保留账。恢复字节、模拟旧 parser 不可用后能按原号发布，一次初始回环调用、零重复请求或费用。旧矩阵发现 v1 测试仍要求已付、待激活收据在旧 prompt 退役时失败。现同一真实场景改为沿原号发布，原请求改动、坏原件、未完成执行反例照常复验。版本 923bc855 定向 37 项；正式矩阵重新执行。未完成的解析和新作业缓存发现继续分项核对。[PR #37](https://github.com/zhengcb81/company-wiki/pull/37) · [同版 CI](https://github.com/zhengcb81/company-wiki/actions/runs/47013930592)。
- IQS-G08 候选 e41f1b8 在真实 HTTP 搜索测试和 StockWiki 公开 CLI 组合下按原查询恢复过期页，重新编号并明确标记刷新。本仓 HTTP 45 项、总控 4 项和 StockWiki 本地公开 CLI 五页通过。精确 CI 6/6，已并入 master b286519d；本仓 PWF 74e4507c 已推送。两个 schema 7 历史 membership 用例已在旧版独立复现为消费端适配问题，留在本仓后续修正。[IQS #22](https://github.com/zhengcb81/invest-quick-scan/pull/22) · [正式 CI](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47009889905)。
- RFA-G09 空的换算项目列表输出 NOT_APPLICABLE，缺整个必需输入及真实算错仍返回各自失败。精确 a33430d1 本仓 104 项与 29 子例，独审 9 项与 10 子例。源码及本仓 PWF 已发布至本地 main a09c2a60。未配置远端。
- CWP-G08 电话会收据恢复读取兼容扩展、RFC3339 合法偏移、同 HTTPS 来源重定向和 payload 相同的 base64 表示。JSON 按结构定位唯一记录的直接字段，保留完整原件及可重放字节位置。跨站、控制字符、变更原文或期次仍有负例。精确 bba8b14e 本仓 93 项、独审 48 项。正式 27/27、公开资料链 1/1，已并入 master 28a4167f；FMP 多记录仍需 ET 的公开选择、同一原件和 CWP 的绑定定位。[PR #38](https://github.com/zhengcb81/company-wiki/pull/38) · [同版 CI](https://github.com/zhengcb81/company-wiki/actions/runs/47011854699)。
- CWP-G09 已在实际 discover CLI 复现免费首 URL 断线即挡住后续所有 URL，以及显式 100 项、9 MiB、140 秒仍被旧默认挡住。候选 327d90c8 使用同一真实字节与截止时间预算，单页失败记录不完整并继续。定向 146 项通过，十网址实际回环请求收回九个健康候选。独立公开入口 3/3，正式公开资料链通过，正式矩阵在运行。[PR #39](https://github.com/zhengcb81/company-wiki/pull/39) · [同版 CI](https://github.com/zhengcb81/company-wiki/actions/runs/47013133984)。
- RFA-G10 同一个 AUTO 原包如遇有明确原生协议标识且破损的可选标记，隔离标记、继续校验原包并只确认一次。无可归属的旧破片保留待证。精确 a4d4cba、独审 83 项加 15 子例，CWP 对原标记和无标记恢复各确认一次。组合及本仓 PWF 已并入本地 main 5443f86d。
- RFA-G07 按流完整落盘脱敏日志，原默认固定截断造成的拒收消除。独审发现不支持硬链接的文件系统仍误拒，已统一为本仓同目录原子发布。真实隔离捕获超过 3 MiB 的完整输出，6 MiB 输入能按原 SHA 查回尾部证据。精确 a5739e5 独审 7 项，联合 185 项加 74 子例，PWF 已在本地 main 3ed79e55。
- RFA-G06/G08 将未知格式和可选部署漂移作为来源诊断，已知 owner 的实际限额仍取 scope、deploy、模板的更紧值，显式配置 SHA 冲突拒绝。精确 f2c48d4 独审 10/10，联合 104 项加 16 子例；本仓源码和 PWF 已合入本地 main 92477764。
- CWP-G12 官网原件复验通过 108 项。带编码标注的 GB18030 HTML 能入库和按原 SHA 打开，日本市场及语言和长证券 ID 的写入与事实字段共享同一规则。未知可选字段不写入持久收据。CWP-G16 复验 20 MiB DOCX 和 37.76 MB 有效 PNG，按实际读取分块，独审 183/183，配置上限仍在两侧执行。初次组合 fea6d605 后独审又复现未标 charset 的简体中文网页乱码。共享解码器按明确的语言线索增加严格 GB18030 回退，中文和西文对照已过，待将追加修复合入同一候选。

## 2026-12-02　CWP-G03 与外包签收

| 项目 | 已验收的结果 |
| --- | --- |
| IR-G02 | 精确源码 `9fac3f25`，独立冷验证通过。实际 wheel 用 41 公司、18 指标和 9 来源读取完整报告，显式公司摘要仅限制公司，指标和来源完整。双平台 2/2，合入 main `4ef0a68b`。本仓 PWF `8d61ea38` 已推送并通过文档提交触发的 CI。[PR #6](https://github.com/zhengcb81/industry-research/pull/6) |
| SID-G07 | 接收时先复现旧候选将公司名 Q3 当期次、Q10 当 Q1、混合年段错误取单年。词法规则和跨年判断统一后，精确源码 `46d088aa` 独立复验 88/88、双平台安装通过，并入 `v2-clean-rewrite` `d7fa4b13`，本仓 PWF `fb66bbe2` 已推送并验证。[PR #7](https://github.com/zhengcb81/StockInfoDownloader/pull/7) |
| RFA-G05 | 精确源码 `8ea81f80` 独立复验 50/50，合入本地 main `f9b470c4`，该仓无远端。已去除指针解析器的长度和层数门；文件读取上的 128 层限制仍由另一层拦截合法指针，留作后续验收项。三个在途文档内容和索引一致。 |
| MC-G01 | 真实已安装 wheel 的开放值透传与引擎失败日志均已独立复验。Ubuntu 单作业在依赖下载超时后复跑通过，双平台均绿，已并入 master `65937a38`，本仓 PWF `8696670` 已推送。[PR #7](https://github.com/zhengcb81/MeetingConverter/pull/7) |
| DASH-G04 | 独立冷验 29/29，候选 `d6df68a9` 的正式双平台 CI 通过，合入 main `582a3b45`，本仓 PWF `a56ba284` 已推送。[PR #10](https://github.com/zhengcb81/investment-dashboard/pull/10) |
| RF-G04 | 候选 `6fb5399f` 独立复验 10/10，公开 CLI 完整读回 20,000 字符摘录和 5,000 字符定位符。双平台通过，合入 main `4b9747b4`，本仓 PWF `d0a60a3e` 已推送。[PR #8](https://github.com/zhengcb81/revenue-forecast/pull/8) |
| ET-G05 | 接收方在 ET 模块内修复空正文、导航、登录面板与内容标题的归属，按独审最终版 `e3fcb0b3` 并入 `fa245a0c`，本仓 PWF `c54d5d31` 已推送且 CI 绿色。独立复跑与正式 CI 见 [本仓 PR](https://github.com/zhengcb81/earnings-transcripts/pull/7)。 |
| FF-G02 | 发布 `71562882`，正式 CI 7/7。真实公开入口保留所有合法候选；缺可选字段不会整项丢失，坏字段和私有值只在所属字段诊断。本仓 PWF `45567e63` 已推送。[PR #24](https://github.com/zhengcb81/filing-fetch/pull/24)。 |
| StockQA-G13 语言子项 | 发布 `6c828076`。保留原始语言标签与原作业身份，由供应商适配器表达可用选项。定向 296 项、本方独审 41 项、安装包和双平台全量通过。本仓 PWF `3cd08f63` 已推送。[PR #24](https://github.com/zhengcb81/StockQAbyLLM/pull/24)。 |

截至本条 12 月 2 日记录，九张已正式交付的外包卡和 CWP-G03 已并线。StockWiki、IQS 及 RFA 文件读取补验见上方 12 月 3 日记录。

CWP-G03 的可选缓存降级已定向验收。独审额外复现真 SEC HTML 和 XBRL/XML 伴随文件被误判成多份原件，以及旧布局损坏字段被误判成已知未完备状态，已由发现与登记共同使用候选规则修正。首版 `09dd9f52d` 独立定向 34/34、真实公开 CLI 11/11。随后双平台相同两例暴露同一公告的原始 URL 与本地存储别名被误判为竞争来源。最终 `c9f03701a` 把 CIK/accession 归属集中到一处，区分出处与文件名，并拒绝借用同公告的附件 URL 或另一发行人的 URL。本机相关套件 88/88、最终独审 9/9、27 个正式 CI 作业及公开资料链通过。已并入 master `96a188cb0`。[CWP #33](https://github.com/zhengcb81/company-wiki/pull/33) · [双平台 CI](https://github.com/zhengcb81/company-wiki/actions/runs/46992018213) · [来源组合](https://github.com/zhengcb81/company-wiki/actions/runs/46992018239)。 [本地独审收据](review/p3-r02/cwp-g03/local_review.json)


## 2026-12-02　门禁优先，接收三张已交付卡

总控已完成本轮节点并依用户要求暂停。用户确认两批施工卡已发出，首批四张、第二批六张。IQS 透镜按原 harness 队列，尚无单独开工回告。详见[逐卡工作目录、范围及状态](priority-and-dispatch-20261202.md#第二批门禁卡的分发情况)。CWP-G13 已发布，原 CLI 在零个和单个限额、只读绑定五个实测输入上误拒；两条对照返回预期结果。各仓负责人及门禁 ID 见 [调度工作表](priority-and-dispatch-20261202.md)。共用工具现可核对每项门禁所对应的旧版失败、新版结果和独审源码。全套 v2 仍待冻结，Phase 1/2 的其余工具及十二仓复验仍待完成。W12 维持原检查点。

| 本轮对象 | 实际结果 |
| --- | --- |
| CWP #29、IQS #19 | [CWP #29](https://github.com/zhengcb81/company-wiki/pull/29) 精确 27 个 CI 作业及公开资料链通过，master 为 ae9278411。[IQS #19](https://github.com/zhengcb81/invest-quick-scan/pull/19) 六项全过，master 为 d94ce2da。 |
| StockWiki P3-03C | 本地 master d6596099，含交接 aae101a9。合成源码 0c1caebd，离线安装后从项目外执行实际 Wiki 重生成，43 项通过。并行的 9 个文件及索引逐一一致。该仓无远端。 |
| StockQA P3-01E | 前置 [#22](https://github.com/zhengcb81/StockQAbyLLM/pull/22) 已合入 7e76170c。接收方修复安装扫描位置、wheel 来源与 SHA、失败回执保留，以及 Python 继承运行环境的误判。最终源码 841a6c40 经 ROOT 独立复验，[#23](https://github.com/zhengcb81/StockQAbyLLM/pull/23) 合入 master 36828c48，PWF 4b53ea2f 已发布。双平台均从 wheel 实测 18 个公开命令、26 个业务用例，常规 Windows 4191 项、Ubuntu 4187 项，两边各另有 34 个子测试。[安装 CI](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/46967634970) · [常规 CI](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/46967634770) |
| FF P3-07C | 前置 [#22](https://github.com/zhengcb81/filing-fetch/pull/22) 已合入 70fed2be。作者交接 2abee83d。合成补齐 wheel 的三个模块，原生与备用落盘同时失败时两条原因均可读回。两位独审又复现 PWF 验证器误签否定观察、串用阶段命令和日期，修后分别重放 6 和 7 组反例。最终 cf0724e 在 Windows、Ubuntu 六片及汇总 7/7 全绿，[#23](https://github.com/zhengcb81/filing-fetch/pull/23) 已合入 main f939ff55，本仓 PWF 已推 2a536b13。[正式 CI](https://github.com/zhengcb81/filing-fetch/actions/runs/46967058825) |

### 本轮总控发布

- 公司资料公开采集命令现可只传一个限额。未指定费用时按免费来源的零费用预算运行，已配置的更低上限仍然生效。[CWP #31](https://github.com/zhengcb81/company-wiki/pull/31) 已合入 `7eb09eb05`。独审的源码为 `9c246c96f`。ROOT 从固定 FF 公开 CLI 进入 CWP，测试了三个市场的免费采集、已知收费在零预算时停在报价、允许费用时一次取件以及再次读取零新增。费用由独立的本地模拟账本计数。超额或无收据仍能读回原消费状态。原版五个失败和两个有效对照均可逐个重放。[单项交接](review/p3-r02/cwp-g13/handoff.json) · [原版对照](review/p3-r02/cwp-g13/red_freeze.json) · [正式 CI](https://github.com/zhengcb81/company-wiki/actions/runs/46974679104) · [公开接口组合](https://github.com/zhengcb81/company-wiki/actions/runs/46974679091)
- 此次 CI 揭示两条独立问题。Linux 工作进程在枚举后可以正常退出，采样器原先会抛异常丢整段峰值。现在仅略过已经消失的那个进程，继续记录其余进程，意外 I/O 失败仍可见。跨市场旧断言把“进入免费发现”和“已经付费”混在一起，现直接断言报价、实际取件、独立计费账和原件复用。ROOT 用普通 Windows 解释器在独立临时目录复验上述边界，11 项全部通过，退出码 0，临时目录已恢复。
- 共享工具自测已纳入公司资料仓的默认测试及双平台分片。[CWP #32](https://github.com/zhengcb81/company-wiki/pull/32) 已合入 `3d2428588`，冻结源码 `3eb0e04db` 的[正式 CI](https://github.com/zhengcb81/company-wiki/actions/runs/46969120994)通过。六条门禁证据用例可从正常测试入口收集。整套 v2 的命名空间与依赖扫描、全量测试资产、日志脱敏和轮转仍需实施和十二仓采纳。

### 总控的范围和下一次整卡计数

- 业务误拒优先。两批外包均已发出。总控的 CWP-G13 基线有五项真实误拒，在独立适配器上验证单项限额、只读旧绑定、适配器不可用、配置上限和重复读取原件。首次 ROOT 普通 pytest 复验中，十项产品断言通过后，SQLite 的未关闭连接使临时目录清理失败。修复夹具的连接所有权后，ROOT 在 a0eb9036 用相同入口及新增排他接管反例获得 11/11、退出码 0，临时目录回到原样。产品源码为 f71c60bd，源预算与实际二次零派发均经独审。[CWP #31](https://github.com/zhengcb81/company-wiki/pull/31)
- [共用 G8 工具 #30](https://github.com/zhengcb81/company-wiki/pull/30) 已合入 master c8111f2d。独审按 429454fc 检查了十二仓冻结台账，刻意删除或增加门禁共 24 次均能发现。确认的 187 项分为 71 删除、70 放宽、46 保留。该证据工具在开发和验收时执行。[正式 CI](https://github.com/zhengcb81/company-wiki/actions/runs/46965186199)
- CWP 的正式配置此前只收集 tests/，发布工具的自测位于 tools/anti_trick_gate_spec/tests/。默认 pytest 与双平台清单均可重现漏收。注册现有自测后，独审又复现宿主预先导入一种标准字符编码会使首次导入夹具报错。改为用例独有的临时模块，并保留已载入时拒绝的单测。最终组合 3eb0e04d 默认 Windows 35/35，全数通过且临时目录恢复。独立收集到 G8 的六个唯一用例，实际分片调度使用同一份清单。[双平台收集与修复 #32](https://github.com/zhengcb81/company-wiki/pull/32)
- 原 Phase 3 仍有五仓整卡。十二仓新口径逐仓独立验收、公开接口跨仓组合、各自发布三个条件齐备后再报整卡。此前 7/12 只计原验收。W12 原作业和费用坐标均保留。

## 2026-12-01 总控暂停检查点

| 整卡 | 本轮已验收 | 恢复后的第一个动作 |
| --- | --- | --- |
| P3-01 StockQA | 原预付额度配置失败可以留下替代现金预算。把预付资格和现金策略并入同一个原生事务，实际重开 SQLite 仍读出旧预算。103 项、独审、精确 Windows、Ubuntu 与文档 CI 通过，#21 合入 master fcd6cca4。 [正式 CI](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/46751778491) | #22 97adda57 原 MCP 三阶段统一落在所属仓储，已独审及 116 项。公开冷读含模拟既有费用的夹具不造空库，不触发新请求。等待其精确双平台 CI，随后接收已派的 P3-01E 安装卡，继续剩余外部作业、AT-06/07 和 B-01/02/03。30KB 来自本地 SQLite 约束并叠加不一致字节预检，已进入原仓根因清单。 [MCP 候选](https://github.com/zhengcb81/StockQAbyLLM/pull/22) |
| P3-02 CWP | #28 已合入 02d00a573，移除退休核对误删短文件的路径。目录身份旧 SQL 来自通用门面，迁入真实存储快照后 47 本地全过，原生 WAL 预算可在读中提交，首次公开来源链通过。 | #29 的旧性能测试跟踪已迁走的读门面，远端实测收到 0 条。79f4b9d73 将断言接到实际原生存储，保留绑定查询和结果范围，10 项本地通过，等待精确重跑。已独审且本地 64 项全过的后续读结果账本 39a5d952a 保存在隔离工区 cw-lr，待 #29 并线再合成。当前 SCC=0，生产树仍有延迟依赖待清点。 [身份索引候选](https://github.com/zhengcb81/company-wiki/pull/29) |
| P3-03 StockWiki | 本地 3e0c0f37 的 323 个模块原生扫描，SCC=0，AT-07 存储越层为 0。原 C06 断言全过，外层退出限时另见下方。StockWiki 无远端。 | 已派 P3-03C 单独负责重生成。总控下次先写原生 RED，证明 WorkDecision 继承的通用 save 能把错误协议写入合法 ID 后才拒绝，并阻塞原 ID 恢复。接着改成具体 owner 组合私有持久接口、发布前由本协议校验。待核其余私有导入、超大模块和 B-03 同版本地安装。 |
| P3-06 IQS | #18 首次正式 Windows 的一条测试在网络等待超时。直接验证查询逻辑的服务入口，保留真实 HTTP 传输测试，44 本地检查通过。精确 c27da34 六项正式 CI 全绿，合入 master 7eed3fa2。 [正式 CI](https://github.com/zhengcb81/invest-quick-scan/actions/runs/46752874946) | #19 65b2d472 的命令账本独审和 277 项合成全过，正式 CI 已起跑。核对原生锁外不能再用写入能力、错误坐标不损坏其他作业和同一作业无重发。在后续拆闭请求端口，按最终版本 B-03 安装。 [命令账本候选](https://github.com/zhengcb81/invest-quick-scan/pull/19) |
| P3-07 filing-fetch | 短 CLI 单次请求准备。同一结果 owner 分类畸形来源响应并保留原归因，校正非整数下载事件；Windows 测试只还原所改的环境键。CWP 真实 UTF-8 进程和 7 条 wheel 命令均过。#21 通过 7 项正式 CI，合入 main 3fd1dbd1。 [正式 CI](https://github.com/zhengcb81/filing-fetch/actions/runs/46754920964) | [#22](https://github.com/zhengcb81/filing-fetch/pull/22) 96ba14da 修复已收到下载结果、公开投影失败后原作业一直显示 running 的缺口。原作业费用可冷读、未知费用可查原号且不重发，74 项和 13 个子用例通过并独审。正式 CI 起跑。P3-07C 外部回馈仍由独立工区施工，最后按最终组合执行 B-03 与边界扫描。 |

恢复顺序是精确验收在途 PR，确认三张外派的正式交接，按各整卡原要求完成原生回归、跨 owner 合成、同版空目录安装和独立审查。W12 保持原检查点。总控本轮没有真实下载或付费。

## 2026-11-29　Phase 3 逐仓收口

**11 月 29 日历史暂停点。** 已读回 CWP 5f6e88092、IQS 97b3e81 和 StockWiki 当时的本地版本 aa82b0f。11 月 30 日起下表按恢复后的当前结果更新。

总控以已发布的 `20a43ec25` 为 company-wiki 基线。首批 12 仓已发布的改造保留原状态。各仓继续按原卡的完整验收项实施，交付记录必须包含准确源码版本、真实入口测试及独立审查。


### Phase 3 最新证据

| 卡 | 最近通过的工作 | 下一项验收 |
| --- | --- | --- |
| P3-01 StockQA | 终态读取和检查点写入已合入 master `fd49b2e1`。Windows 4,162、Ubuntu 4,158 项通过，两边各 34 个子用例。首轮远端两处故障注入迁至实际 SQLite 读边界，继续验证不会多发送。 [正式 CI](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/46735116431) | 健康账簿仓储 [#19](https://github.com/zhengcb81/StockQAbyLLM/pull/19) 双平台通过并合入 master 48e39891。P3-01D 独立复验发现 1 个新增循环和 15 个延迟导入，已在独立工区改为入口传入原作业生命周期，121 项本地定向通过，[#20](https://github.com/zhengcb81/StockQAbyLLM/pull/20) Ubuntu、Windows 与文档 CI 均通过，已并入 e596620。P3-01E 和剩余边界仍开放。 |
| P3-02 company-wiki | #26 `f005fe61e` 已合入 `7f3d8480b`。同版 27 项双平台 CI 与公开来源链全绿，长诊断下 FF 仍能读回原始失败及用量、费用，未重发。 [正式 CI](https://github.com/zhengcb81/company-wiki/actions/runs/46729748552) · [来源组合](https://github.com/zhengcb81/company-wiki/actions/runs/46729748241) | Office 解包、DOCX 和 PPTX 职责拆分 [#27](https://github.com/zhengcb81/company-wiki/pull/27) 已独审，72 项 Office 和 3 项 DOCX 正常入口通过，8 个冻结夹具输出一致，公开链通过。27 项正式 CI 全过，并入 master e73fb9fa。精确合并后本机组合触发宿主限时，未计为通过，服务端公开来源组合已通过。隔离复现退休核对会误删 200 字节以下原件，已从层次上移除原件删除路径，改为只核对并写入所属目录元数据。[#28](https://github.com/zhengcb81/company-wiki/pull/28) 已独审，12 项原生、23 项推送前复验及公开来源链通过，正式 CI 27/27 和来源链全过，已并入 02d00a573。接续把财报身份索引的数据库职责归入存储 owner。 |
| P3-03 StockWiki | 去掉两次多余验证的切片已快进本地 master `7064efe9`，68 项通过。合并覆盖的 11 个文件与现有工作无交叉。8 个已修改文件核对原字节，第 9 个根 `findings.md` 不在本次变更中，独立记录未取得它合并前的原始字节。 | 第二切片已并入本地 master 3e0c0f3。最终并线核对了 9 个在途文件的原字节和索引，作者工作区内容未被覆盖。其源码 `ef2f79c` 已独审，95 项回归通过。真实预览去掉同一请求内三次路线验证中的两次，原结果及绑定原字节一致。精确三仓完整 C06 原断言 1/1 通过，包含原作业中断、冷恢复、热重跑与 ACK。外层在 pytest 完成后的进程退出阶段触及 850 秒原限时，宿主退出待优化。 |
| P3-05 Dashboard | `4e7139d` 已推远端 main。Windows Job Object 原生错误按原请求冷读，35 项无窗与架构测试、4 项真实 CWP 流式合同、双平台 CI 通过。 [同版 CI](https://github.com/zhengcb81/investment-dashboard/actions/runs/46288021006) | **整卡完成**。远端 main c7a4faf。源码 f253fc4 的[精确双平台 CI](https://github.com/zhengcb81/investment-dashboard/actions/runs/46292129199)和空目录 wheel B-01/B-02/B-03 通过，81 模块生产导入图零循环。前端 372 项及实际构建通过，保留并行文档 15dbe44。 |
| P3-06 IQS | master `e2aa992`。最后旧公开入口 #16 的六项 CI 通过。 [正式 CI](https://github.com/zhengcb81/invest-quick-scan/actions/runs/46530536280) | `d4eb405` 的原执行引用与 StockWiki 新路线读取、已发布 StockQA 实际组合，C06 原断言通过，[IQS #17](https://github.com/zhengcb81/invest-quick-scan/pull/17) 首轮暴露旧日志夹具绕过构造函数和新文件未登记，已修正接线并通过相关 106 项，同版复跑六项通过，含 Ubuntu、Windows 和覆盖聚合，已并入 e2aa992。P3-06D 正式交接源码 6fc1f65，独审后仅有测试清单和文档变化，生产 LF 字节与交接哈希一致，组合源码已提交 672ba938，先前 7 项和合成后的 29 项定向通过。原 C06 证据继续适用。合同组合进入正式发布验收。[IQS #18](https://github.com/zhengcb81/invest-quick-scan/pull/18)。 |
| P3-07 filing-fetch | #19 已合入 main `31c17b4e`，双平台和覆盖聚合七项全绿。旧、新回执沿同一重试判断，保留源端具体拒绝原因。有原用量、收费或 HTTP 证据时不得盲目再发，确证未启动仍按原限额重试。 [正式 CI](https://github.com/zhengcb81/filing-fetch/actions/runs/46736682096) | [原请求绑定 #20](https://github.com/zhengcb81/filing-fetch/pull/20) 已并入 main cfcfbb9e，七项正式 CI 全绿。纠正了用旧 ID 外观猜协议的误拒，按明确协商启用新绑定。先前候选 `0eaa8648` 已通过 114 项和 11 个子用例，实际 CWP 获取成功和失败均能绑定，未追加下载。P3-07C 回馈、布局与全入口安装仍开放。 |

整卡总数现为 7/12。Dashboard 已完成，剩余五个模块继续按明确出口验收。发布表记录的是已验收的具体源码。Dashboard 和 StockQA 主线快进未触发本机部署或定时任务，StockWiki 无远端。其余便于复验的作业沿各 owner 的独立工区继续。

### RF 整卡发布和 FF 分工

- RF P3-04 正式源码 `a5d5444124252895cd157f848adbbf90e55ea5dd` 独审通过。公开门面不再交出可变作业仓储，原公开调用、预算、幂等和冷读保留。生产 184 个模块扫描无运行环、跨层私有引用或同包延迟导入。Windows 定向 83 项。Linux 实跑 5 个平台专属用例及 B01/B02，合计 8 项。洁净 wheel 18 条真实命令，旧 B34 回放、原收据和原费用保持。最终 [PR #7](https://github.com/zhengcb81/revenue-forecast/pull/7) 已合并，[同版双平台 CI](https://github.com/zhengcb81/revenue-forecast/actions/runs/46279600192) 绿色。远端 main 读回 `f7bf8b62cfbbfbbcbec0e3615ecef02289ec2aff`，后者仅补两份本仓 PWF。新版来源组合最后一条真实命令单独通过，新版 32 项整组首跑超时未得完整计数。后续跨仓正式组合、正式部署、日志广度和全树类型目标按 Phase 4/5 执行。
- FF P3-07A 已收到冻结交接，作者暂存树 `fb5d640ea7afa4253306df9160e127b087e984b2`。此前提交被自动审查拦住。用户明确交由原 harness 提交。总控退出其工区的修改、测试和 Git 写入，保留原作者树和现有未暂存修复。收到正式提交后，以源码和收据同版验收。四张派发卡的作者交付与六张未闭环整卡状态分别记录。

### CWP 两个公开边界与 StockWiki 复验

- CWP 反馈账本 [PR #13](https://github.com/zhengcb81/company-wiki/pull/13) 独审通过。[双平台 27 作业](https://github.com/zhengcb81/company-wiki/actions/runs/46280295192)均绿。三个红例分开处理真实语义与测试假设。冷读正常缺库不创建状态，损坏仍记录。正式源码 `9b3b84b608885ef98a3b69efc4a08ec183a51ee0` 产品和测试与 `45f5da9d3efd8064890f33dcfa966b19eecf2475` 相同，已并入 master。
- CWP 标准化、回放共享实际解析所有者 [PR #14](https://github.com/zhengcb81/company-wiki/pull/14) 独审通过。[双平台 27 作业](https://github.com/zhengcb81/company-wiki/actions/runs/46280286696)均绿，[公开来源链](https://github.com/zhengcb81/company-wiki/actions/runs/46280286722)对已发布 RF `764ce49` 实际 32 项通过，隔离业务临时根已清理。两候选各自产品和测试逐字节相同，组合 `d2cc61d4ffe7a54b0ec2e8dc9112e54335070107` 的 8 条定向、冷读与真实一次解析回归通过。另一次更宽本机组合达到墙钟限额，无完整计数。P3-02 剩余依赖图、兼容口和旧付费工件采用仍按原验收。
- StockWiki 后续评估观察快照切片 `242a75d6e6a09184d4cc41614a2aa068f80fca2a` 独审确认读连接由存储 owner 管理，并保留原事务。独审发现发布继续时真实 SQLite 损坏原因被吞；新增真实 operator 入口复现并用已有零写观察诊断修正。原生 190 项观察快照回归，最终源码 173 项发布与留痕回归成功。正常缺库不出告警，损坏库的链按原 run/attempt 冷读，原件字节保持。已快进本地 master `e544c9470caa1cb80ffe87f552c8b54ba00d6ea5`，读回其它 11 处跟踪改动和未提交状态完全一致。P3-03 整卡仍开放。

### 追加隔离验收和失败归因

- FF 原 harness 已提交源码 `a5545fe4c4f3efd660cb98ae3538644e6560dae8`，产品树经过 Git 比较与冻结 `fb5d640ea7afa4253306df9160e127b087e984b2` 一致。最终 `c14c8a54a1213aedbe0299c8205d8f3a0b7c0750` 增量只有计划和证据。远端 main 仍为 `a2c2fc5`。作者上轮 1957 个离线用例通过，Windows 其中一个分片临时长路径清理退出码非零，在相同基线也复现。原工区两个未暂存反馈文件来自另线。总控在短路径独立树核对已提交版本和应用层是否真正使用声明的 CatalogPort，再办理同版 CI。
- StockWiki B34 预览和不存在的作业状态此前构造两个写仓储。真实 B34 反例先红。将身份和回执的共用查询归入原所有者，写仓储只在明确写入时使用。原生 78 项和独审通过，已快进本地 master `cb6faccec526712071619d9177f056260975845c`。原在途 11 处跟踪修改、未提交状态完全一致。独审指出已有完成作业经 Dashboard 身份桥仍可间接实例化写类，由隔离实施补足。
- Dashboard [PR #6](https://github.com/zhengcb81/investment-dashboard/pull/6) 首版在双平台复现 12 个后端用例和 2 个浏览器流程失败。静态查找把动态提供的公开能力误判缺失，导致丢失真实结果与错误归因。执行时只解析所请求的公开能力，启动时不触发无关 owner。Windows 87 项后端和 4 项真实 Chromium 通过，另一批公开边界与无窗启动 104 项通过。修正版 `bfee1417210c656f28f458666940af7d55f4a85e` 已推候选，[同版 CI](https://github.com/zhengcb81/investment-dashboard/actions/runs/46283869583)验收中。私有模块别名路径的扫描及启动失败清理不冒充已验收。
- StockQA [PR #6](https://github.com/zhengcb81/StockQAbyLLM/pull/6) 的原迁移和归档独审通过。精确 `cdc041e5` 双平台首轮发现存储断言在优化模式中会丢失，Windows 全量收集又抓到两条测试仍导入已移动的私有帮助。继续按真实 owner 合同修正，不缩小测试。较大的 P3-01 依赖环、SQL 所有权和安装验收仍待实施。
- IQS 真实 A/B 工作区切换加 TCP RST 复现日志错写；修后可从原作业定位两个原生错误，239 项原生通过。另一次独审复现同一工作区追加执行包时旧请求混用两个配置版本。正把请求执行清单快照与仍共享的原运行实例拆开。主线继续使用已发 A 切片，另线不重启服务。

### StockWiki 并线与冲突回交

- StockWiki 的已完成 B34 状态、身份解析与搜索改造 `d80422c1170729f851d16d92aed8e5ff56bfdcbf` 独审通过。151 项原生测试确认不构造写仓储，SQLite 仅读，原回执与错误链可查回。用户明确授权处理与并行项目重叠的身份桥文件。先保存完整原字节与 Git 补丁，在独立副本重放证明能恢复，再快进本地 master。副本三方合并有一处冲突，原并行历史功能按原文件和补丁交回所属项目继续，其他 10 处跟踪改动和工作区状态逐字保持。[可转交说明](review/stockwiki-identity-history-handoff-20261129.md)。
- Dashboard 正式 Windows 和 Linux [CI](https://github.com/zhengcb81/investment-dashboard/actions/runs/46283869583) 均绿，`bfee1417210c656f28f458666940af7d55f4a85e` 已经快进远端 main，[PR #6](https://github.com/zhengcb81/investment-dashboard/pull/6) 已并入。另有真实相对私有导入扫描和 Windows 异常启动所有权补偿未入主线。
- FF 总控在独立工区把目录用例接到语义 port。已核对原作者提交及最终 handoff，208 个 Windows 用例和 38 个子用例通过，含固定 CWP 的真实公开 CLI。洁净 wheel 三入口在 7 个回环场景一致。精确候选 `7d70f63cf43bd3f0e266773d04a269d6f9c21c78` 已提交并推 [PR #6](https://github.com/zhengcb81/filing-fetch/pull/6)，[对应 CI](https://github.com/zhengcb81/filing-fetch/actions/runs/46285902273)在验收。本卡发布后仍需补后续 P3-07 打包全入口与生产 T3 工具。

### FF A 卡发布

- FF [PR #6](https://github.com/zhengcb81/filing-fetch/pull/6) 已验收并线，远端 main 已读回 `7d70f63cf43bd3f0e266773d04a269d6f9c21c78`。精确候选的三分片 Windows、Linux 和覆盖聚合共七项均绿。正式准入包括真实固定 CWP、可替换目录和纯应用测试、空目录 wheel 的三入口。P3-07 仍有完整包与生产 T3。四张独立派发的 A 卡均已并线。[同版 CI](https://github.com/zhengcb81/filing-fetch/actions/runs/46285902273)
- CWP 在当前主线隔离组合完成的真实旧版到新版复验，历史摘要共一次回环请求，新版按同一 AUTO 取回原工件，新增预留为零。模型职责相关 [PR #15](https://github.com/zhengcb81/company-wiki/pull/15) 的精确候选 `4d9c5c330ae7d94ff016e0b4a89cef1fea467cf9` 等待托管验证。外部未迁移 v5–v7 账本的原读端口单独修复。

### 远端 PR 回归和旧协议费用恢复

- CWP PR #10 源码 `788ea06` 的正式双平台 CI 中，4 个分片失败，涉及两个相同用例。反馈宿主测试替换旧模块的进程启动函数，拆分后未到达真正启动者。官方文件捕获的两个生产文件直接引用了存储私有模块，已有架构测试正确拦住。跨仓公开链另行通过。隔离工作树复现两条失败并修复，5 条定向测试、Ruff、mypy、23 项原推送前检查通过。已推候选 `7d1a007e96add5fe641fec3eaeeb9da02f0d2932`，该精确 SHA 的 27 项双平台 CI 和公开跨仓组合均已通过。原先失败的四个分片全部转绿。经核对发布产物与被验候选逐字节一致，合入 `master` 的产品提交为 `352cd4739c63d12745e0a128914c1dc6c5997fdb`。P3-02 其它切片继续实施。[原 CI](https://github.com/zhengcb81/company-wiki/actions/runs/46261832172) · [修后 CI](https://github.com/zhengcb81/company-wiki/actions/runs/46264247503) · [跨仓](https://github.com/zhengcb81/company-wiki/actions/runs/46264247513)。
- 复核最新已并线的 RF、FF、Dashboard、IQS、StockQA PR 的精确源码工作流，均为绿。CWP 前两张已并线 PR #8/#9 的整仓和跨仓也是绿。历史失败可用于追根因，不作为当前主线状态。今后各切片先运行受影响的公开接口合同与调用方测试，完整矩阵留给可合并候选。
- 独审发现旧摘要协议只有启用响应落盘时才查原作业账本。真实 SQLite 领取同一作业的两次租约，旧版在本地测试服务收到请求并返回 503 后再次发送，收到 2 次 POST。修正后无论有无响应存档，都先读原作业账本。成交未知且响应不可用时只保留原账并记录诊断，已证实没有发送的零成本尝试仍按原路径重试。原生定向 26 项通过。使用本地 HTTP 的真实 CLI 强停测试证明原回执、原费用和诊断可以冷读，同作业和另一个数据库入口恢复均维持 1 次 POST。已有响应字节可复用的 2 个用例也通过。原测试曾明确要求中断后发 2 次请求，现以用户的 S6 不重发要求验收，并分别验证已保存与未保存响应的两条路径。单作业变更提交于 `85ab56605`，候选仍待完整并线。跨软件版本等效新作业复用另测。无生产请求或费用。
- 进一步用真实普通 503 复现旧行为会清除原账指针，让新的隐式作业再次 POST。`801b68cb849d958de9141cbe15d839101177a146` 由同一所属账本保留精确材料的候选指针，隐式恢复不重发，原作业真正结束后的显式刷新和正式摘要复用仍可用，2 条真实恢复、37 条所有权/计量和 2 条旧入口复验通过。独审又复现可见的旧摘要会误清后来强停的刷新指针，已随下面的 PR #11 修正，原作业、显式刷新和正常摘要复用均有定向回归。



### 远端再验与分包进度

- 公司资料主线 `87daaf2` 在内容与已通过 PR #10 相同的情况下，另一次 Windows 测试命中了单调时钟的浮点边界。确定性地设起点为 500.2 秒，旧方案把 25 秒算成 25.000000000000057。预算创建时以一个起点向请求限额内舍入。独审和实际限额回归 17 项通过，修复已推主线 `ab24a72df8e5c3088c9cb0139f105e7abb09cf4c`。[正式整仓 27 项](https://github.com/zhengcb81/company-wiki/actions/runs/46269285122)和[跨仓测试](https://github.com/zhengcb81/company-wiki/actions/runs/46269285140)均通过。[发布后发现的失败](https://github.com/zhengcb81/company-wiki/actions/runs/46266025212)。
- 防重复模型请求 [PR #11](https://github.com/zhengcb81/company-wiki/pull/11) 的精确候选 `890ba41a818b1e26e70257dfaa04d8fcf4eefa0e` 已经独审、通过[正式双平台 27 项](https://github.com/zhengcb81/company-wiki/actions/runs/46269507358)及[跨仓组合](https://github.com/zhengcb81/company-wiki/actions/runs/46269507381)。对历史账、同次恢复和原故障诊断的 91 条本机聚焦复验通过。已合入 master `fa23b3fa6d0627ffc64e5955a47b362d4431a6f2`，合并后的源码和测试与验收候选相同。跨实现版本的同内容缓存复用另有真实反例，在独立分支推进。[初版红灯](https://github.com/zhengcb81/company-wiki/actions/runs/46267590295)。
- CWP F4 底层拆出 native action ledger，冷读不会初始化库。两种账本共享在真实 Windows 深层中文路径上验证过的编码。精确候选 `642610bc5444b7c24e9f28ed386dac2bf958decb` 已独审，Windows 完整反馈宿主组 79 项通过及两条本机符号链接权限导致的平台既有跳过，另有真实强停恢复证据。相同 F4 源码叠到 PR #11 主线后 13 项深路径、历史回执和强停组合通过。待当前公开跨仓测试状态冻结后安排正式发布。
- StockWiki P3-03A 已验收并线。作者最终 `c97b47610cc6bb2a3a950d9d7bdf002cf77f58a0` 的追加交接已纳入隔离候选 `201cd6f221a84c28e5d005b4e7d82c21ffad0944`。相对此前已验 `d14d2ab` 只改交接文档，191 项定向和 14 次真实 CLI 证据继续适用。按用户要求以正常快进推进本地 master，并已读回。候选 11 个路径与原改动无交叉，原 11 个跟踪改动整体差异哈希及完整未提交状态一致。StockWiki 没有远端。P3-03 剩余退出项继续独立推进。
- Dashboard P3-05A 初版双平台 CI 因浅检出跳过同一个字节兼容用例。保留旧版实际命令生成的 13 项固定输出，同一浅检出的 34 项全部执行，AT-12 无遗漏。修订 `6f466e75f4f06c9e20e66c3d803c0210b6177ded` 的[两平台正式 CI](https://github.com/zhengcb81/investment-dashboard/actions/runs/46271018438)均通过，[PR #5](https://github.com/zhengcb81/investment-dashboard/pull/5)已合并。远端 main `48d3b83da64d9ffb0ae74a8561550089d508a6dc` 仅在验收候选上另加本仓 PWF，已读回。
- IQS P3-06A 的洁净环境证明旧离线构建缺后端，旧清理会删三份已有构建资料。修复只在独立源码快照构建，并为现有 CI 安装步骤补测试构建依赖。68 项定向及[远端 Windows、Linux、覆盖汇总](https://github.com/zhengcb81/invest-quick-scan/actions/runs/46269157959)均绿。[PR #5](https://github.com/zhengcb81/invest-quick-scan/pull/5)合并，精确运行版 `18773f08f8cf6e7ce67a508443db2cc1f6936c28`，本仓 PWF 版 `9b956d83739d8ace43777e4c97e3922fa0a6c040` 已确认在远端 master。
- RF P3-04 初版有 48 条本机失败，根因包括旧入口、测试替身和稀疏检出缺测试材料。修订 `a97c7f5a54eaa859d93a0944d0e70c427804b9e1` 的[正式双平台 CI](https://github.com/zhengcb81/revenue-forecast/actions/runs/46270168795)均绿，[PR #5](https://github.com/zhengcb81/revenue-forecast/pull/5)已合并。本仓 PWF 已推 `5f9ec8ea7e98073d38a2a0d86684d6a6eb845c57`。实装 wheel 每个平台 18 次命令，保留原 B34 和原作业，零额外下载或付费。后续独审复现仅查询报告谱系仍会隐式加载发布写侧。候选 `7d1ee89e9ca24079f614ebbae2fda71a1e3b5dee` 直读已有契约哈希接口，去掉依赖反转，134 项包括实际隔离子进程均通过。[PR #6](https://github.com/zhengcb81/revenue-forecast/pull/6) 的[双平台正式 CI](https://github.com/zhengcb81/revenue-forecast/actions/runs/46272284479)全绿。并线前在 Linux 使用 CWP 5c1c37a8b 和新版 RF 7d1ee89e 连同 FF a2c2fc5 与 ET f4edcb85 实跑 32 项全过，隔离临时根已清。远端 main 已读回 `764ce491404ab4ff0097b5ce52dc422847a1a40a`。该段记录此前发布，整卡最终验收见下。


### 2026-11-29　跨仓发布顺序与 CI 回归

- 原 CWP PR #11 的整仓和公开跨仓检查都绿。原跨仓运行使用 RF `732e871d`。RF 完成打包后已发布 `5f9ec8ea`，FF `a2c2fc5` 和 ET `f4edcb85` 未变化。CWP 合并后重复运行同样的工作流，RF 主线取到新版，两条用例在收集时引用已移走的 RF 内部文件。[首次失败](https://github.com/zhengcb81/company-wiki/actions/runs/46272102060)。合并后独立的[整仓检查 27 项](https://github.com/zhengcb81/company-wiki/actions/runs/46272102079)均通过。
- 通过真实 RF 来源准备、摘要读取和预测验证命令替换公开跨仓套件对内部文件的引用。保留原件 SHA、同长度篡改拒绝、已下载文档复用、可切换的资料 reader、当前和历史冻结 wire 的正负例。测试统一隔离运行者的日志目录和回告坐标。早期两组临时测试未隔离 RF 用户日志，确认 9 条测试专属诊断，原日志保持，后续使用隔离目录。
- 精确候选 `5c1c37a8b4c02882ea342d83af11c4f960022b31` 与 RF `5f9ec8ea`、FF `a2c2fc5`、ET `f4edcb85` 的[正式跨仓矩阵](https://github.com/zhengcb81/company-wiki/actions/runs/46274494245) 32 项通过，临时根已回收。Windows 定向 12+1 项及测试配置隔离 1 项通过，现有推送前检查 23 通过。仅测试和该测试启动器变更，已快进 CWP 主线。候选的[独立整仓检查](https://github.com/zhengcb81/company-wiki/actions/runs/46274494221) 27 项全部通过。[PR #12](https://github.com/zhengcb81/company-wiki/pull/12)已合并，远端 master `43d1e4869945d2d4a179b0f08ccd5767c2508ebe` 的[独立跨仓复验](https://github.com/zhengcb81/company-wiki/actions/runs/46274897158)与[主线 Windows、Linux 整仓复验 27 项](https://github.com/zhengcb81/company-wiki/actions/runs/46274897133)均已通过。
- 后续修改公开入口和打包时，在所属仓候选发布前复用现有跨仓 runner，明确传入待发布版本作为对应模块根，记录参与提交与收据。FF 保留本仓的故障记录，因此整链验证选临时 FF 克隆。持续检查仍跟各仓正式发布线。快钩子继续执行原定向职责。

### 各仓交付记录

- P3-02 改造 AUTO 的持久化所有权。真实 SQLite 先复现旧事务未通过明确的生命周期端口执行结算。新增用例确认监听器写入后失败会回滚作业、尝试和自身改动，同一租约可重试。事件 SQL 和连接事务已各自迁入唯一 owner，付费重排及回执压缩由叙述仓储负责。重复压缩读取原先仍打开写连接，已由真实测试复现，修正版改走只读快照。精确源码和回归在隔离工区验证。
- AUTO 仓储拆分后公开门面由 2,011 行降到 641 行。独审指出构造器原型不应让外部替换强制结算，现由本仓私有组合固定生命周期。独立检查确认真实只读入口在 BEGIN 内读回，实际写语句被 SQLite 拒绝。无窗原生组合 238 项通过，独审修正另有 4 条定向和一次只读事务复验通过。真实原生 worker 的构造和批次隔离已运行。旧注入用例已接到实际新所属者，保留原拒绝和回滚断言。若远端尚未通过，候选不得记为发布。
- 本轮实际生产图扫描 581 个模块，仍有 16 个循环组件。这是继续施工的清单，不是退出验收。后续按图处理 AUTO 之外的读取、采集及文档理解边界。
- P3-08、P3-10、P3-12 并行验证既有真实入口，分别处理包安装和电话会进程边界、审计核心和角色执行、会议转换安装及回告职责。各模块使用独立工区，原在途工作保留。
- P3-12 正式完成。MeetingConverter 源码 `3e3135ab309387d7905d30e3ad9c0ae66dde2971` 经独审与双平台托管全绿，已快进至远端 `master`。Windows 本机全组 423 项通过。独立空目录由真实 wheel 运行四条命令，无转录、翻译或远端供应商请求。完整架构扫描覆盖 54 文件，零运行环、私有穿透、动态加载或测试依赖。回告使用当前调用的会话，SQLite 只由回告仓储持有。最长文件 480 行。源码相同的本仓 PWF 记录已推到 `0cb9861f`。[同版 CI](https://github.com/zhengcb81/MeetingConverter/actions/runs/46249545345)。
- CWP 首轮 AUTO 的远端候选 `859751e0` 暴露三种补测缺口。旧测试在已迁走的私有方法处改写行为。现在用实际 SQLite 中止后续作业状态更新，以及在写连接主入口验证只读。静态 SQL 检查已指向当前实际仓储，基线原记录未改。新增明确的模型运行身份参数，从上层分派传给两个协议。隔离子进程禁止协议加载上层分派器时仍能生成完整指纹。候选待完整重新验收。[首轮 CI](https://github.com/zhengcb81/company-wiki/actions/runs/46249565443)。
- CWP 第二轮远端候选 `5de885d8` 旧的三类断言均通过。Windows shard 3 又复现超时后临时文件仍被后代进程持有。以前等到了启动进程退出和管道关闭，便拆临时目录。现从所属 Job 保存实际成员的同步句柄，等待进程结束以后才返回。原生 Windows Miniconda 和真实 venv 入口分别 6 项通过，待新 SHA 托管与独审。[该轮 CI](https://github.com/zhengcb81/company-wiki/actions/runs/46251049108)。
- 两版 CWP 回放证明同一旧作业按原已付收据恢复。模型分派文件搬迁改变了整文件实现指纹，等效新请求未复用原产物。AUTO 与这项模型协议迁移拆开发布。候选保留已发布版本的模型指纹，模型协议的依赖反转和可复现用例留独立工区。下一版要验证真实等效输入、当前输出契约和零新增调用，不能把实现文件哈希变动直接等同于业务输入变化。
- 2026-11-29 约 10:18 UTC 用户报告弹窗。停止本机有风险的启动后，桌面会话连续观察 160 秒和 180 秒均为零可见控制台。两条曾出现的启动链分别为 ChatGPT NodeService 直接调用 Git，以及 StockQA 提交钩子反复派发子 Git，已关闭窗口无法逐个归因。实际无窗探针验证子进程继承同一私有控制台，原 stdout、stderr 和 exit 7 完整保留。
- StockQA 的原生离线探针已确认提交失败的根因是 pre-commit 退出 Python 钩子环境时清空再恢复整个环境。Windows 进程块中原本存在的空值被删掉，Python 自身的映射仍显示该值。Git 因键和值位置不齐，内部操作退出 128。当前最新版源码仍有这一恢复路径。隔离复验保留实际 Git 配置及全部钩子，原主目录、系统环境、正在运行的任务均未切换。[上游实现](https://github.com/pre-commit/pre-commit/blob/main/pre_commit/envcontext.py)。
- CWP 文档语言判别从来源采样移至可独立使用的纯文档模型。同一原 DOCX 在阻断来源包的进程中能分类，实际规范化和表格测量用例及费用恢复合计本机 235 项通过，仍在独立工区。
- P3-10 正式完成。Audit 运行源码 `ac7d80fb741d283e7f79f19084ff17826ca0d164`，Windows、Linux 均在该 Git 版本跑六分片 917 项，另有 26 项参考及 7 个子例。独立 wheel 用空目录验证四个正式入口、123 个模块、183 个技能文件。实际 Exit 17 两次从原作业冷读，原费用 unknown，只有原始一次派发。独审 GO。本地 `main` 读回 `7c37e5f0f8ac71996f5ace0b136d7be683349082`，三份其他在途文档字节一致。Audit 无远端。四个全局副本推迟到部署节点。独审回执 `C:/Temp/s6a/aud3-proof/p3-ac7-independent-review.json`。
- CWP `59d8aa7cc83d64cfded586ca30a512a18a2df9e3` 同版 27 个正式 CI 作业与公开组合全部通过，按同一已验源码发布。两版真实本机回环比较确认原作业和等效新请求均复用原产物，只有去程首个 POST，恢复新增 tokens 为 0。涉及相邻回归 67 项通过，真实 venv 和正常解释器各 6 项，普通提交、预推 23 项通过。[同版 CI](https://github.com/zhengcb81/company-wiki/actions/runs/46253686257) · [公开组合](https://github.com/zhengcb81/company-wiki/actions/runs/46253686258)。
- StockQA `478bfeff30099b4be7ad93332831ef7256853fd3` 在同一隔离工区通过原标准钩子，仍是候选。通过合成仓反例验证大小写冲突会继续阻断。10:38:08–10:42:08 第三段窗口事件监听覆盖实际提交，零可见控制台。旧全量早于最终候选启动，遇到 18 红，未作为正式收据。继续费用、冷读、调度边界与实际安装验收。
- P3-08 正式完成。电话会源码 `ff0c3b23f29c0fe85eea1e543e9fdc84a2feddf3` 拆开三个实际大模块，保持公开调用，应用单独绑定工作者。Windows 和 Linux 各通过 873 项，零失败或跳过。同版六分片与覆盖检查全通过。两种干净安装验证七个命令、原文 HTTP、实际工作者零用量、原作业冷读和原文 SHA。独立核对后正常快进 `main` 到 `f4edcb854e8fddba15ece1eeb6cf050a1a0d7dd7`，末提交仅含 PWF。[同版 CI](https://github.com/zhengcb81/earnings-transcripts/actions/runs/46255475783)。
- P3-11 正式完成。行业研究 `72e4e38112ab635c8d55dec0ca6aa7c3b727956a` 经总控独立核对与同版私有 CI 两个平台全绿，已快进远端 `main`。本地离线两平台各通过 361 项及 118 个子例，另两项属于原有场景标记。最终排版改动两平台各通过 71 项。两种空目录安装均执行四个命令、原失败冷读、零供应商请求。54 个源文件实际扫描，运行依赖无环。唯一组合根先记录原运行号，再装载固定入口，原模块装载失败可冷读。 [同版 CI](https://github.com/zhengcb81/industry-research/actions/runs/46256459310)。
- P3-08、P3-10、P3-11、P3-12 已验收并线。其余 8 张在实施、验收或排队。P3-04 RF 与 P3-09 StockInfoDLSimple 已分仓开工，正式作业、原作者工区及全局安装状态均保留。

- 根据当前工作分工冻结四份 Phase 3 可派发的独立范围。通过本仓未提交路径、近期候选和实际发布版本交叉核对，四个自有短工区均已创建并读回。仅派可开工的 A 切片，公开接口与其它在途工作保持归属；P3 整卡状态仍按完整验收记账。 [四卡与范围](task_plan.md#phase-3-可独立派发项)。

- CWP 目录封装候选 `c0f9b0a6` 触发完整 CI，发现真实并发连接竞争与三类测试依赖残留。旧 CN 证明测试替换了已迁出的查证函数，现用最小只读断言端口。超时测试驱动实际预算 owner。冻结旧生产者仅在测试进程中部署其历史导入，现生产代码不复活兼容路径。定向 53 项及真实已付 v3 恢复通过，原合成模型重发次数为零。
- CWP 的正式跨仓回归从 ET 发布前的私有测试参数改为实际公开命令与 127.0.0.1 合成 HTTPS。测试只向指定回环地址连接，核对实际请求，逐字校验原文、原 SHA，复读同一来源，没有再次启动 ET。独审通过。真实 SQLite 针对同一读连接的 6,400 次并发查询复现 2,510 次错读或空读、1,200 次异常，其中 1,045 次与 CI 同形。存储 owner 串行化一个连接的绑定和消费结果，保留不同连接的并发和 WAL 快照；原生 37 项并发、读写边界及静态测试通过。修复候选 `486a99859c3b6d25ccfb230a165e064eb79cb4db` 在同一评审分支验收；目录候选和 P3-02 整卡都仍开放。 [并线前检查](https://github.com/zhengcb81/company-wiki/pull/9) · [Python sqlite3 上游记录](https://github.com/python/cpython/issues/118172)。

- 用户确认四张卡均已发给独立 harness。StockWiki、Dashboard、IQS、filing-fetch 的指定工区各自保留，总控继续处理 CWP、RF、StockQA、StockInfoDLSimple，组合测试读取各仓公开发布版本。

- CWP 来源目录封装正式发布。精确源码 `486a99859c3b6d25ccfb230a165e064eb79cb4db` 的全量 27 个正式作业与跨仓公开组合绿，已并入 `master` 并读回 `960b5f0d77f3af863ff4bbce92b92c6c1b39d994`。合并内容与通过的候选在 PWF 之外逐字一致，预推 23 项通过。当前 P3-02 仍在推进，不按目录切片提前关卡。 [同版 CI](https://github.com/zhengcb81/company-wiki/actions/runs/46259080813) · [公开组合](https://github.com/zhengcb81/company-wiki/actions/runs/46259080805)。
- CWP 下一片 `f023f201732ce23f30e22109b5525c51a4ff618e` 完成官方捕获的纯验证、持久存储和导入编排拆分。真实新进程先复现纯 JSON 合同反向加载写入流程，后在禁止写入包时走通相同合同及反例。原文、捕获回执与发布原子写的失败和冷读取正常，独审 GO。当前扫描 590 个实际模块、11 个循环组件，官方捕获环已清零。试验范围固定，保留全量、同版和其余 P3-02 要求。11 个本轮自有测试目录已删除，JUnit 和诊断归档完整。

- CWP 官方捕获与 F4 宿主组合候选 `788ea06ed6b49a6a43f9ff9033c802f214775e2c` 已送同版 CI。实际 CLI 保留原命令，原作业执行只暴露完成通知，收信与原日志各自持有接口。先以实际生产静态图复现三节点环，拆分后通过 7 项定向与 2 个真实强停/离开原调用者后继续回告用例，原号恢复、无重发。两段独审 GO。 [CWP 候选](https://github.com/zhengcb81/company-wiki/pull/10)。
- P3-09 StockInfoDLSimple 的精确实施 `51a43770e2d51482e424ce95aaa983e40afd8e33` 在实际发布线 `v2-clean-rewrite` 评审。Windows owner 588 加参考 26，Linux 原生选定集合 608，覆盖无遗漏。两种实体 wheel 的三个命令和原失败冷读通过，CWP 回环 18 项。最终收据的文档提交 `fa2bf873e0efdc049638d39f7e76cb245a0796c7` 不改变源码。同版远端 Windows/Linux 全部通过。总控核对运行包、真实 wheel、离线边界和原号恢复，两提交只有 PWF 差异，已快进实际发布线至 `fa2bf873e0efdc049638d39f7e76cb245a0796c7` 并读回，P3-09 收口。Phase 3 已完成 5 张。 [精确 CI](https://github.com/zhengcb81/StockInfoDownloader/actions/runs/46261637445)。 [SID 候选](https://github.com/zhengcb81/StockInfoDownloader/pull/6)。
- RF 作业和目录冻结 `cfb7e734d571ed85347484cf597aafd7dbb8fde8`。13 项原生按原号恢复和目录隔离通过，实际 136 个模块扫描零环和生产替身。安装与旧 SYSTEM 脚本兼容、私有/延迟导入仍在施工。StockQA 组装、迁移与恢复已提交到 `b40e4176730e3f36cd8e1779357f8d3385a8d7e3`，最近 125 通过和 3 项既有宿主选项未选。实际单口最大 13，尚有 SQL 和跨边界实施。两仓仍 OPEN。

## 2026-11-28　发布后严查失败复现

验证由实际入口的失败开始，用新的进程按原相关号查回准确的失败阶段、原因链和副作用。备用日志或诊断旁路仍有一份完整证据时，需要实际能读回。强制终止后记录确实观察到的中断和最后作业状态，保留未知的副作用及原费用。验证原调用身份、退出码与机器输出，区分业务失败和投递失败，并确认冷读不会再次派发。

- CWP 已定位可写旁路有完整失败、诊断时间线双落点失败时按原号返回空的问题。也专门核查错误发生在入口导入期间的路径。
- StockWiki 复现三类漏记。可选 stream 目录受阻会阻断首次执行，强杀后的过期恢复会改业务状态但不写原作业的失败证据，损坏的旁路文件会拦截仍可读的原日志。
- filing-fetch 复现原 owner 强止后，`reoffer-job` 和 `flush-observations` 能保留未知状态，却都缺少原进程退出原因的冷读引用。
- Dashboard 需核对常规错误响应发送失败的第二条因果链。IQS 需核对后台线程启动失败和原持久作业的绑定。
- Windows 重新按实际可见窗口和进程链联合采样。首两段共 8 分 55 秒未捕获新的可见控制台窗口，期间直接由桌面 NodeService 启动的 Git 分别为 250 和 273 个。Windows S6 套件里另有历史未隐藏的子进程调用，修复后的定向原生测试使用每个实际子进程的无窗参数；正式全量优先使用已有托管矩阵。最新报告的 64 个窗口暂无法逐一绑定。

- 19:08 UTC 的观测首次直接捕获可见终端。对应 `ruff.exe` 建立了 `PseudoConsoleWindow`。进程链回到隔离 CWP 的标准提交钩子。现有外层无窗属性未覆盖该子进程。CWP `4a6f53a3` 在 Ruff 的实际创建入口设置无窗标志，保留原输出和退出码。异常样本仍返回 1，标准 Ruff 钩子通过。修正版观测 3 分 05 秒未捕获可见窗口。独立的桌面 Git 自动启动仍按进程链观察，未经验证的窗口不归给它。
- FF `7159e680` 相同原生反例修前 2 个缺诊断引用，修后 6 项通过。原进程已死与作业、费用未知同时保留，冷读两种恢复入口都不会再派发。独审通过，[托管候选](https://github.com/zhengcb81/filing-fetch/pull/4)。
- Dashboard `58c9f79c` 验证原拒绝已记录后传输异常仍单独留痕，保留原状态码。8 项定向通过，[托管候选](https://github.com/zhengcb81/investment-dashboard/pull/3)。IQS `7c828808` 验证线程无法开启留原作业失败，实际回环断开诊断可按原号回读，分别通过 50 项与 15 项定向。
- StockWiki 后续候选三处原生反例已由红转绿，49 项相邻用例及 10 项实际无窗启动相关检查通过。独审指出需修正坏旁路验证与日志冲突识别，当前已发布的 Phase 2 基线仍是 `c8ff3bc5`。
- CWP 已有双落点失效可冷读与 `source-read` 装载依赖失败的原生修复证据，共 19 项定向通过。独审要求补齐日志引用的身份约束与深嵌套坏数据的隔离，其他入口在装载边界还有待检查。

### 当前验收与发布

下面的发布 SHA 是本轮追加日志修复的准确版本。各仓已有启动、运行、落盘、冷读等不同路径，统一验收看原作业和尝试能否找回真实原因。先用同一入口证明漏记或错误归属，再用新进程按原号查回。费用无法确认时保留原未知状态。验证夹具单次派发，恢复增量为零。主线源码已发布和部署宿主已切换需要分别取证。

| 模块 | 复现到的漏记或漏读 | 同版状态 |
|---|---|---|
| company-wiki | 装载前失败绕过观测，两个持久落点任一失效会遮住另一份可读原证据。真实旧记录需按原作业、尝试和业务步骤归位。 | c070ea8f 已推 master。原 11 项失败复验和独审通过，[27 个托管作业](https://github.com/zhengcb81/company-wiki/actions/runs/46187713097)、[公开组合](https://github.com/zhengcb81/company-wiki/actions/runs/46187713104)通过。 |
| filing-fetch | 原进程死后恢复作业与刷新诊断缺原退出原因。 | 7159e680 已推 main。恢复仍保留原费用未知，两条公开路径都查回原失败。后续并发回告隔离 a2c2fc5 也已推入。 |
| earnings-transcripts | 真实入口缺配置和期次非法时先退出，原作业无法冷读。 | f9710873 已推 main。 |
| StockInfoDLSimple | 损坏头遮住可读事件，旧 run/attempt 拼接命名可碰撞。 | 6c12c1cc 已推实际 v2-clean-rewrite 分支。 |
| revenue-forecast | 五条入口装载前漏记。历史数据库、归档与原原因的不同字段可能互相遮住。 | 7e030569 已推 main。旧 W20 墙钟测速受并发环境影响，现按真实字段访问次数判断增长，保留原资源上限。确定性反例复现二次方增长，真实 Linux 四并发 42 项及[完整 Windows/Linux](https://github.com/zhengcb81/revenue-forecast/actions/runs/46189856296)通过。 |
| revenue-forecast-audit | 子进程启动前异常被当成已发送但状态未知。 | 0f2eaa76 已入本地 main，保留真实原异常与费用不适用。后续角色日志修复 7bf1035 也已并入。 |
| StockWiki | 旁路被阻、强停以及损坏旁路遮挡原日志。 | 615dcc51 已入本地 master。当前 master 含两批只读和诊断改造，版本为 e458bea。 |
| invest-quick-scan | 宿主 session 与不同重试混用。旁路失效时还漏读仍完整的持久日志。 | 788f8d0e 已推 master。 |
| investment-dashboard | 业务拒绝后的传输发送失败被遗漏。ASGI 取消异常可能将未脱敏参数送框架日志。 | 73c06879 已推 main。 |
| StockQAbyLLM | 两条 LLM 入口在装载实际依赖之前没有作用域，无法按原作业恢复。 | 639b2446 已推 master，[双平台 CI](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/46187377960)通过。 |
| industry-research | 同时写不进两份反馈时原子进程 stderr 丢失，装载依赖断点没有落在所属入口作用域。 | 55071cd8 已推 main。 |
| MeetingConverter | 真实入口在导入转录模块失败时不会留下原作业原因。 | 72a5feda 已推 master。 |

已关联到实际可见窗口的启动源是 CWP 的 Windows Ruff 提交钩子。正式主线的无窗修复已在原钩子用反例验证，静态错误仍返回原退出码。20:33:56–20:38:06 与 20:52:18–20:56:23 两段各约四分钟的只读采样均为零可见窗口。该后段桌面 app 仍直启 167 次 Git。21:02:14–21:06:19 和 21:08:08–21:12:13 的观测也没有发现可见窗口。21:20:24–21:24:29、21:34:58–21:39:03、21:43:20–21:47:25 的采样也均无可见窗口。21:58:35–22:02:40、22:06:16–22:10:21 的两段采样继续为零。22:15:54–22:19:59 和 22:28:57–22:33:02 两段只读采样继续为零可见窗口。22:47:29 有一次可见终端事件，原观察器在父进程查询时被 Windows 拒绝，只有窗口宿主号。已换为同机原生进程快照和窗口事件联合记录。22:52:00–22:56:05 的 3094 次进程采样未捕获可见窗口。22:57:23–23:01:28 捕获两组 14 次显示事件，窗口宿主短暂出现并退出。马上停止了总控本地可能触发弹窗的测试，后续观察可读实际进程父链。事件与 Git 或 Python 的归属以直接证据为准。两批终端时间均紧邻对应 pytest 会话启动。隔离启动跟踪复现 pytest-benchmark 的选项注册在收集前启动六个 Git 进程，每个原始创建标志为 0。六次调用在采样时间窗和重复节奏上与两批事件相符。CWP 默认配置停止自动加载这项未使用的插件；同一个测试条目继续收集，启动 Git 归零。另在真实 pre-push 的 Git 范围探测边界添加无窗和显式空输入。已有测试保持并新增一条红转绿，31 项全过。目前实际工作区已用同一字节生效，未改原暂存区。23:02:41–23:06:46 与 23:10:51–23:12:56 两段观察未捕获可见终端。23:16:46–23:18:51 覆盖 CWP 实际正常提交和预推送的 1368 次进程采样，也没有捕获可见终端。较早 64 个窗口没有完整取证，无法逐一归因。

### 当前架构与部署进度

- FF P3-07。通过原公开入口复现两个并行回告互相串写。由当前调用显式持有目的地，作业、直接调用、定时槽三个既有 owner 都沿用本次路由。a2c2fc5cb70d40f95cbd563f57efe74521d6bf50 已推 main，18 项 Windows、独立复核及[托管 7 个作业](https://github.com/zhengcb81/filing-fetch/actions/runs/46189747465)通过。
- CWP P3-02。只读存储切片 cfcbf49668057453b4370e9aa9a2942505d82bf3 已快进 master。真实 WAL 快照 136 项、实际 SQLite 超时和公有层边界 111 项、27 个完整托管作业和公开来源组合均通过。独立审查及发布引用均核对。
- StockQA P3-01。正式 master 为 b66f3eff0549200d2c668096473ebb98ad7430b9。只读租约对父能力做全链校验，避免子游标绕过关闭。真实 SQLite 阴性、44 项原生、20 项兼容回归、独审和[完整 Windows/Linux](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/46192313178)通过。
- RF P3-04。正式包不再安装测试替身，原作业索引从同一个 JSONL owner 读写。之前遗留半行时，下一任务虽成功返回，冷读列表却漏掉它。按实际记录分帧，保留断行原字节、已有任务顺序、原费用和重复派发的原约束。88 项安装和原行为组合、索引 57 项与独审、[双平台最终](https://github.com/zhengcb81/revenue-forecast/actions/runs/46191144348)通过，732e871d2ba5494046fbee65acc74e92b529bbfb 已推 main。
- StockWiki P3-03。真实 CLI 按原号和尝试保留损坏资格收据以及底层 DatabaseError，健康评估证据仍可用。真实只读、坏数据、应属拒绝、正常缺库控制共 14 项通过，已独审并快进本地 master e458beaac0b039bed743f82e90e56f190e6c716c，11 个并行修改的字节复核一致。
- [T3 安装态和实际宿主](review/t3-installed-binding-20261128.md)。已发布的 CWP wheel 和 FF 完成四个零派发开关、第二次关闭无新工作区、原选择器历史缺失仍为缺失。正式调用绑定仍未切换，保留现用调度。
- ET P3-08 正式 main 为 9d16cf5c。真实 Windows HTTP 复现正文截断与无头原件误判，统一原文元信息和正文解析。87 项原生，独审与[托管 7 项](https://github.com/zhengcb81/earnings-transcripts/actions/runs/46193075319)均通过。
- SID P3-09 正式 v2-clean-rewrite 为 e9c93d6。两条公开冷读曾接受另一个动作的完整旧回执，现由 SQLite owner 核对原动作身份。排版不同的历史回执仍可用，原费用和重复调用保护不变。24 项原生、独审与[双平台 CI](https://github.com/zhengcb81/StockInfoDownloader/actions/runs/46193079549)均通过。
- IQS P3-06 正式 master 为 773dd5f。两种无邻仓进程通过公开 foundation.api 读取 C04 规则。首轮未在推送前运行原能力边界测试，完整 CI 正确拦下直接调用内部实现。修后 109 项原生、16 组 Linux 参考值、独审以及[两系统完整 CI 与覆盖](https://github.com/zhengcb81/invest-quick-scan/actions/runs/46194278895)通过，已核对远端主线。
- IR P3-11 正式 main 为 f1adeb17。离线读模型 139 项及 15 子例保留为原证据。启动前分别验证日志根、回执和待投递同一配对目录。真实来源重叠时无写入、错根刷新为零、按原作业从正确目录刷新一次，同原失败在冷读中一致。最终 77 项及 6 子例和[私有双平台 CI](https://github.com/zhengcb81/industry-research/actions/runs/46195286270)通过。安装与来源共根且引导模块缺失为单列未验情形。
- MC P3-12 正式 master 为 305c3d5。真原生并行启动复现故障归错恢复根，现每个调用持有原独立回告。绑定同一原号的启动终态可冷读，缺事实或仅接受时保留未确认和费用未知。两批原生 60、24 项、独审及[两系统托管](https://github.com/zhengcb81/MeetingConverter/actions/runs/46194632829)通过。
- Phase 3 需要完成各自产物中的其余架构约束，Phase 4 和 Phase 5 退出项仍待完成。W12 保留原检查点。日志修复源码已进各自主线，正式宿主逐一复验的工作保持登记。

### 本轮远端失败的实际原因

| 仓 | 失败所暴露的机制 | 修复与复验 |
|---|---|---|
| RF | W20 以墙钟耗时比判定复杂度。托管并发足以让正常索引工作超出硬阈值。 | 用真实字段读次数验证增长，在同样输出的故意二次方扫描中确实报错；原限制与执行覆盖保留。当前 RF main 732e871 同版双平台通过。 |
| CWP | 目录状态测试只看到直接执行的超时 SQL，新 SQLite owner 用原生连接参数设置。 | 从实际唯一的只读连接读取生效的 30,000 毫秒。111 项原生用例和独审通过。已推 master。[修复版 27 个作业](https://github.com/zhengcb81/company-wiki/actions/runs/46191531255) 与[公开组合](https://github.com/zhengcb81/company-wiki/actions/runs/46191531131)均通过。 |
| StockQA | 两个坏控制/世代用例仍修改写入类，迁出的只读路径从未收到被篡改的数据。 | 从真实只读类注入并断言只命中确切后继，保持错误拒绝和 4 组普通/对照。[修复版 Windows/Linux](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/46192313178)通过，已推 master。 |
| Dashboard | Windows 结束子进程时，stderr 读取把协议队列拒绝继续入队当成结束读取，造成尾部和 EOF 遗失。 | 两个 Windows 原生管道反例确认读者过早退出及持锁管道关闭。修正版维持现有上限，18 项通过，精确 1fc3aad3 的 Windows 套件已通过原 stderr 用例；唯一新红灯来自另一条浏览器用例。[该轮托管](https://github.com/zhengcb81/investment-dashboard/actions/runs/46193019477)。 |

Dashboard 新的浏览器反例在 FF 已保存原修订 4 后，实际状态 GET 仍在进行时触发。真实 Windows 无头浏览器暂停这一 GET，复现原断言抢跑。16afd3fc 校验原 PUT 持久化、真实 GET 和页面确认，重启仍保持停用，四次配置、零调度。3 条真实浏览器端到端均通过，已推同一 PR 再验。

Dashboard 16afd3fc 的 Linux 已绿，Windows 原日志与浏览器反例均通过。其唯一新红灯为旧 B32 句柄预热的断言。宿主真实顺序 153、157、159、159，进入业务前即失败。使用真 Windows 文件句柄构造 123、128、130、130 的合法晚初始化，并保留持续增长反例。c25c899b 等待稳定的已完成预热周期，保留实际业务超时和最多一个句柄增长的原要求。12 项定向通过，慢响应头实测 0.358 秒、126 到 126 个句柄，已推同一 PR 验收。

Dashboard c25c899b 的 Windows 旧业务和真实慢头测例通过。两条新预热对照自身在托管环境失败，原因是把进程句柄的每次取样差值视为每个 Python 文件的固定句柄数。本机这一假定未暴露。对照应核对独立持有的真实资源，同时继续用进程句柄观察稳定和持续增长。托管旧证据保留，Dashboard 初始切片仍在同一 PR 等待验收。

Dashboard 5891d8fe 在 Windows 原生复现文件对象持有第二个句柄的实际差异。对照用真实描述符核对各自持有的 Win32 句柄，平台的进程句柄采样仍负责比较稳定和持续增长。12 项原生复验通过。[同版 Windows 全套](https://github.com/zhengcb81/investment-dashboard/actions/runs/46196707976/job/141139436588)已通过。[Linux](https://github.com/zhengcb81/investment-dashboard/actions/runs/46196707976/job/141139436330)有三项失败及 1857 项通过。一个管道测试把同类其他实例的关闭信号当成当前传输已终止。另两项浏览器测试分别在提取请求完成和输入 AST 渲染前读取页面。按当前传输生命周期和实际页面状态独立复验，保留全量托管验收。

Dashboard a9a4598f 将三条原用例统一改为观测真实生命周期。管道测试核对本次传输终止和队列实满。文档测试等待所选版本自身的提取，保留原冷读与固定版本。不用固定秒数读取公式页面，并额外修复真实用户输入被初次名单返回清空的问题。仅初始未知名单显示读取状态，已知名单、原快照和保存视图契约保留。Windows 独立原文流 32 项及真实浏览器 13 项，Linux 浏览器 14 项、前端 12 项、空名单或上游 503 后原视图重跑 2 项，独审通过。[同版完整托管](https://github.com/zhengcb81/investment-dashboard/actions/runs/46198831184)已通过，Linux 1861 项、Windows 1869 项，两侧均有 383 子例。已快进远端 main 并核对准确版本。

维护同一模拟故障，先确认真实入口确实收到它，再确认业务拒绝、恢复或结果。行为检查核对实际状态与执行事实，省掉对某条私有调用或某种设置语句的依赖。短提交钩子维持原静态用途。远端仍按原工作流运行，未删任何失败用例。

Audit 角色日志原生测试发现，先前截断行会吞掉下一次真实捕获的开始。存储追加复用原诊断日志的二进制分帧，使用同一作用域文件锁，保留残留行与原错误退出码。四个原生并行写入在原号冷读全部齐全。36 项、19 子例、原静态检查与独审通过，7bf1035e4bc0f20f18da855f5d581f5c25415aa5 已合并本地 main。3 个在途修改的字节保持。

### P3-02 下一处真实边界

以已发布的 CWP 源码 cfcbf496 检查现行层扫描，剩余 5 个旧例外。优先处理已有 PDF 单元格整理。旧公开入口只消费已经冻结的源页布局、引用和预算，却加载了更高的文档理解流程。把单元格投影和共用表行识别放到 document_model 的各自纯值模块，两条历史公开入口及实际 native_table_bridge 使用同一 owner。保持调用协议，并从层扫描删除 PDF 这一条例外。

先用真实 PDF 夹具冻结布局，再在新进程中禁止导入 document_understanding，从旧公开入口读取同一数据，核对跨期重复值、负值、空值、原位置和预算。已有非 PDF 反例继续从实际新属主注入，防止误调 PDF 路径。按实际依赖更新 PDF 投影的阅读指纹。沿既有缓存重放验收，证明 PDF 实现发生变化时相关产物失效，同时纯文本不受 PDF 专用实现影响。公告和读取决策仍分别按采集、来源层处理。

真实 PDF 已将这一层跨层依赖复现并移除，精确候选 a9bdfdff12ed0a58853e4963e5aa68cb649b75d3。投影和共用行识别是两个独立依赖，历史公开入口转发同一实现。338 项受影响 Windows 原生、23 项推送 smoke 和独审通过。用旧版本完整产生一份 PDF 摘要后切换候选，旧决策指纹确实过期。同一个作业复用原发布与作业账目，等价新请求仍读同一产物，未预留新额度或消耗新 token。全过程本地模型替身仅一次 POST，已清空测试资料根。[工程交接](https://github.com/zhengcb81/company-wiki/pull/7)已进入[原全 CI](https://github.com/zhengcb81/company-wiki/actions/runs/46199340458)和[公开接口组合](https://github.com/zhengcb81/company-wiki/actions/runs/46199340482)。

CWP 的首次完整托管在 Linux 和 Windows 各两块分片暴露同样四条失败。原因是两个测试仍在旧兼容转发路径注入，实际调用已迁到文档模型。修正版记录投影被当前入口调用、真实 binder 收到原材料及非法来源原样拒绝，明确验证耗尽预算后不遍历槽位。Windows 相邻组合 1070 项、预推送 31 项和独审均通过。已推同一 PR 的精确候选 13023f0707735c788475f41aaeb2d4d1cfee7a7f，[完整托管](https://github.com/zhengcb81/company-wiki/actions/runs/46200837151)与[公开组合](https://github.com/zhengcb81/company-wiki/actions/runs/46200837147)均通过。完整矩阵 27 个作业全绿，含双平台覆盖汇总。该源码随此 PWF 更新快进远端 master。

### 施工和返工历史

| 所属仓 | 可复现的问题与验收状态 |
|---|---|
| StockWiki | 本地 master 已快进 **615dcc5110a14d1fe1699e35ef8fa6769ecec651**。查回原作业时校验作业、尝试及阶段，旁路损坏仍读原持久日志。两份完整原因冲突时显示冲突。最终 10 项原入口及独审通过，标准静态钩子通过。11 处在途文件的字节与暂存状态经核对一致。无 Git 远端。 |
| filing-fetch | **7159e68063a754ab2d1519ea7187f32334c1512a** 已推 main。强停两种正式恢复入口都可读回原有作业号和进程退出原因。真实隔离进程仅派发一次，副作用和费用未知保持原态。定向 6 项、独审及 [Windows/Linux 全量和分片覆盖](https://github.com/zhengcb81/filing-fetch/actions/runs/46180171392)通过。 |
| Audit | 本地 main 已快进 **0f2eaa761a62445105670491556aad233c7edd2c**。进程启动前报错保留实际原异常，公开恢复返回费用不适用。17 项定向及独审通过，原 3 份在途规划文件保留。无 Git 远端。 |
| ET | **f971087324849bb1b6bf7c178f970866f01ba05f** 已推 main，记录原入口缺配置与非法期次的真实异常。沿用准确退出码和原号冷读，无供应商请求。两例先失败，修后 12 项通过。独审及[精确托管 CI](https://github.com/zhengcb81/earnings-transcripts/actions/runs/46181963060)通过。 |
| Dashboard | 首个修复 58c9f79c 在原拒绝和传输失败时分别留痕，[双平台 CI](https://github.com/zhengcb81/investment-dashboard/actions/runs/46180138083)通过。独审发现 Uvicorn 会渲染原取消参数。补测复现后，在 ASGI 边界保留取消类型、由本仓记录脱敏原因，同一请求只发一次响应。27 项无窗定向通过，补丁续跑[原 CI 核对](https://github.com/zhengcb81/investment-dashboard/pull/3)。 |
| IQS | 两次不同失败以前共用宿主 session，导致原重试异常互相遮蔽。以原业务 job 和每次持久 attempt 分别标识，父 F4 号固定也能还原各次。三个红例，89 项相邻测试通过。独审另发现旁路缺损时作业查询漏读原日志，基础层补了五个红例，合计 80 项定向通过，继续组合验收。 |
| CWP | 中间修复 e591386c 可从存活日志恢复原原因。真实安装命令入口与 -m 调查又发现七处加载依赖时尚未绑定 owner。按 P3-02 建薄 app 组合根，具体处理函数仍在所属模块。层边界与正常输出 177 项通过，装载失败及精确日志绑定继续验收。 |
| SID | 真实适配器请求的 header 缺损时遗漏独立 JSONL，已在隔离环境复现并保存。新版保持真实检查点，缺终态就报告未知。实际发布支线为 StockInfoDownloader 的 v2-clean-rewrite，旧 main 属退役下载器。继续核对旧标识拼接碰撞并完善原号回读。 |

19:26:15–19:31:05 UTC 的采样持续 4 分 50 秒，捕获可见窗口 0 个，含实际静态钩子和回归时段。桌面 app 在本段直启 Git 52 次，无对应可见窗口。CWP 当前实际工作区的 Ruff 调用已按验证过的字节切换为无窗，暂存区保持原样。

下一步先完成新反例的同版独审、托管验收与发布，再执行各架构卡及跨仓验收。其他 Phase 3 卡、Phase 4、Phase 5、P0-12 与正式 T3 按现有计划验收。W12 保留原作业和费用，等待 S6。

#### 最新正式发布和候选

- SID **6c12c1cc62e4ca2ff8a97fc9d2bdbc2ba8ed0dc1** 在实际 v2 发布线。新记录以完整 run 和 attempt 独立存储，旧合存记录按其可验证字段归属。历史重复副本合成单一作业，两个不一致的终态保留未确认。定向 27 项及原启动/强停文件 12 项通过。原 CI 夹具从固定旧文件名改为读取实际持久作业，继续验证子进程等待 stdin 前已记录且强停后两次冷读相同。[正式双平台](https://github.com/zhengcb81/StockInfoDownloader/actions/runs/46184258298)。
- Dashboard **73c06879655082fa2f96134bc8db0ab0e257aea4** 已推 main。原始取消通过本仓记录，服务器只收到退出原异常作用域后抛出的安全取消对象。修正同时通过原静态检查、28 项本机验证、独审及[完整双平台](https://github.com/zhengcb81/investment-dashboard/actions/runs/46183490279)。
- 行业研究 **55071cd8458507fe0f2d2ae4545e132b10700b2d** 已推 main。公开采集工具的上游子进程错误独立留在本地，即使两个投递落点失败。报告和采集两个工具的直接脚本及模块启动方式共四个原生反例，依赖缺失已由所属入口记录。22 项含子例、独审与[正式双平台](https://github.com/zhengcb81/industry-research/actions/runs/46184720299)通过。
- IQS **788f8d0ec8abff0a3f68af40bfd0960ce940991b** 在[正式候选](https://github.com/zhengcb81/invest-quick-scan/pull/3)。135 项原生组合与最后 42 项定向通过，核对现行 156 个测试文件均精确分配。上一版完整 CI 报告新增回归未配置入套件、同一基础诊断重复延迟导入。最新提交使用稳定公开导入并把真实用例纳入原清单，沿用同一审查规则。
- RF **7de6f47d6eeb8693f6c04ded14a772bd1a0bafb3** 在[候选](https://github.com/zhengcb81/revenue-forecast/pull/3)，真实原生 16 项通过。五条入口缺安装依赖时已能保留原故障。独审又发现能解析但属于不同尝试的 SQLite 记录仍遮住健康归档，正在补原发生位置核对。正式 SYSTEM 任务版本仍按既有回执，不能以主线候选代替实际部署验证。
- StockQA **fee2ba149cba5ec5239ee3299493dc055bb4fba5** 在[候选](https://github.com/zhengcb81/StockQAbyLLM/pull/4)。两个真实 LLM 启动入口的依赖加载错误在原作业记录，基础模式帮助不依赖 LLM 组件。12 项 Windows、标准钩子及独审通过。
- MeetingConverter **61979880597e6a6b6f2d655567506b4249a8252f** 已推专用候选。真实缺少批处理模块时只建立一次已有作业，保留原生异常，不进入音频处理。6 项定向、原静态检查及独审通过。
- CWP 首次组合 **29acd1ed** [来源公开组合通过](https://github.com/zhengcb81/company-wiki/actions/runs/46183055031)。[完整托管 CI](https://github.com/zhengcb81/company-wiki/actions/runs/46183055096) 揭示安装清单路径、启动的实际静态依赖、旧原文 CLI 的故障注入位置及历史冷读需要保留。旧记录 **7ba079ab3** 已按原业务步骤、原尝试和脱敏关联值精确接回，4 项实跑与独审通过。额外 13 个已用入口和两种观察存储故障补齐，其中反向本地错误日志回读 41 项通过。组合根重审按原门槛进行。P3-02 同时复现 pipeline status 绕过统一 SQLite 启动、旧 TEXT 解码漂移，待启动修复验收后继续同仓处理。

19:35:25–19:39:45、19:43:29–19:48:04、19:54:04–19:58:14、20:05:28–20:09:18 UTC 的后续样本都未捕获可见窗口。桌面进程仍有独立 Git 活动，运行日志按可见窗口和创建者分开记录。历史 64 个窗口没有完整的启动取证，保留已有确定的 Ruff 钩子案例。
#### 后续真实发布及第一批架构切片

- IQS **788f8d0ec8abff0a3f68af40bfd0960ce940991b** 已推 master。正式 Windows、Linux 及原覆盖聚合全绿。真实隔离作业按自己的尝试核对不同失败，一份完整原始运行日志能替代损坏的单条诊断。 [CI](https://github.com/zhengcb81/invest-quick-scan/actions/runs/46185296023)
- MeetingConverter **72a5feda7fd5cd6238fde399cc2ab5641b6ea78c** 已推 master。实际主入口先登记所属作业再加载依赖。启动失败没有转录，按原作业找回真实缺依赖原因。消除 CLI 双向依赖后原扫描和 30 项相邻原生回归通过。 [CI](https://github.com/zhengcb81/MeetingConverter/actions/runs/46186979817)
- StockWiki P3-03 第一切片 **51816f59e06ecdfd5e67252ab2b136971507a426** 已快进本地 master。两个 Dashboard 收据查询复用一个实际 SQLite 查询所有者，按原先各自的超时、状态码与祖先规则读取。空根目录没有写入口。真实 CLI、原状态、实际 SQLite 及既有边界组合 39 项通过，原 11 个并行修改逐字节不变。其它存储职责继续按 P3-03 实施。
- CWP 只读 storage 独立候选 **890bbedd93151fbab650c272ff75a54a239ca7c5**。增量独审发现一次状态查询会混读两个 WAL 世代，已用真实中途并发提交先红后绿。只对状态查询使用短读事务，实际下一读可见新提交，长生命周期 reader 和 WAL 检查点验证正常。136 项、现有静态边界和独立复核通过。待组装到已发布日志版再进行同版 CI。
- RF P3-04 安装与作业测试边界切片 **5ba4824080549348ace66802fed3725cf2f48113** 已提交隔离候选。将两个测试替身移出正式安装包，保留真实入口和替身注入协议。实际安装、派发及恢复 46 项通过。精确候选独审通过，待日志版验收后组装，余下架构工作按原卡继续。
- StockQA P3-01 实证两类缺陷，一个冻结问题包读入口会尝试打开写事务，另一个被借用的连接允许结束原 writer 的事务。隔离候选 0524ac7d 已拆出真实只读查询和连接拥有者约束，独审中。日志修复候选 **639b2446b2e39c20a6ddc05cf4fba641810322dd** 已通过源码独立复核及实际入口小组，在等[同版托管](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/46187377960)。
- CWP 正式 CI 剩余 11 项针对实际 handler 与真实故障路径更新测试，**c070ea8f10a9a764165f47c5b87999a4bcae998d** 不含生产变更。已独审，同一正式组合通过，完整验收继续。RF c03e9480 修复旧候选的复杂度增长及误将未知附注当冲突。真实原生 28 项与独审通过，包含原复杂度检查和无第二次派发。保留同版 CI。
- [P0-12 只读工作区盘点](review/worktree-inventory-20261128.md)。已有只读盘点和实际发布基线，独有提交及使用归属仍逐工区处理。
## 2026-11-28　早期 Phase 2 验收记录

- 用户指定完成当前 Phase 2 后暂停，Phase 3 尚未启动。ET、SID 保留已验收发布状态，其余模块按原蓝图、实际测试和独立审查验收。W12 仍停在原检查点。
- CWP `5f5e883b` 的托管验收最终有 10 个失败分片，归于已公开 CLI 符号被替换、两处旧测试替身未注入实际调用、T3 诊断越过隔离工作区四类。原入口与原断言保留，补充 T3 原因和冷读验证。
- FF `5e7984f7` 的同版 CI 已绿，独立原生复验仍发现已声明 bundle 的 observations 与实际不符时，FF 误判为已投递、固定版 CWP 拒收。已交 FF owner 按原公开协议修复；旧 marker 与原作业费用 `unknown` 保留。
- RF `49244a1b` 的同版 CI 已绿，独立原生复验发现确认丢失后投影键会重写已经收件的包和 marker，冲突 marker 也会被覆盖。已交 RF owner 统一新旧投递完成判定；原作业与账本不改变。
- Audit 同一工区恢复原生验收，25 项定向通过。完整双平台、独审与发布仍待，分别记录。

### Phase 2 验收与发布

- FF `19a031b35e18bf88f468a5b6d586e0ad547a0e1c` 已快进远端 `main`。声明的包条数、步骤、摘要和必要明细缺失属于未交付，补发恰好一次；旧 marker、已消费的包及可选旧明细不重复投递。原生独立 9 组、owner 合成复验 8 组及[双平台原执行矩阵和覆盖](https://github.com/zhengcb81/filing-fetch/actions/runs/46138153602)通过，零真实供应方，原费用仍 unknown。
- RF `ac3b9a45c5fd5ec4e33a884de0f650b752d4842d` 已快进远端 `main`。一个投递入口统一原键与脱敏键，原生独立 10 个确认丢失和半写情况用实际固定版 CWP 接收器证明只接收一次，冲突原样留待处理。[精确双平台](https://github.com/zhengcb81/revenue-forecast/actions/runs/46138367114)通过。发布不改变现有 RF SYSTEM 任务。
- CWP 精确 `ddcd41a566e252950d619b5f9c57407f9c05af67` 已快进远端 `master`，正常 push smoke 23 项。定向 16/16、独立源码棘轮 531 文件及原生 T3 来源、子进程、关闭后冷读通过。沿用唯一调用作用域，显式 owner 缺配置保留原错误，日志全失保留原 stdout、退出码并报告一次 stderr。 [双平台](https://github.com/zhengcb81/company-wiki/actions/runs/46139835201) · [公开组合](https://github.com/zhengcb81/company-wiki/actions/runs/46139835204)。
- Audit 运行源码 `18b176ad0e0b2ad52df80a4366a706135dd73d86`，本地 `main` 已快进验收文档 tip `242de27774d94b7beabf765b2fda664c1e94971b`。同版 Windows、Ubuntu 各 909 项，加参考 26 项和 7 子项。真实 CWP 接收器 23 态复验，无假 ACK 和误搁置，拒收不删原 pending，已持久提交不重发，凭据、长路径清理和四个无窗进程均验证。原三份并行文档 diff 保持字节一致。
- StockWiki 候选 `496c090c`：从 20 项原生 RED（含 HTTP 泄漏和真实强停后重派）实现相同 owner 诊断边界，Windows 定向 86 项与源码棘轮通过，精确原生两平台及 C06 已启动。IQS 原 Port 0 复现四个启动诊断缺口及 HTTP 坏正文无原因，正在同仓修复。MC `8cc6ccb8`：库复用、跨进程轮转、普通反馈 CLI 缺日志已修，19 项实跑通过，[草稿验收](https://github.com/zhengcb81/MeetingConverter/pull/3) 双平台、独审进行中。IR 从正式 `208d6a1` 启动 P2-11，隔离原生 RED。Dashboard、StockQA 正式基线和并行改动已盘点。


### Phase 2 后续候选和组合证据

**发布基线**　12 仓通过 Phase 2 同版双平台测试及独立审查并并线。远端发布 10 仓，Audit 与 StockWiki 发布到本地主线。StockWiki 于 18:58 UTC 从 `ec6297b096` 快进到 `c8ff3bc5`。其 `dashboard_identity_bridge_cli.py` 的四处 `history` 改动经独审叠加，仍经过合并后的诊断入口。另十个未提交文件的 SHA-256 保持一致，暂存区为空。正式 T3 运行绑定按原计划另列。

- CWP `26c392edfe376af52c5310e63df2df5be70616f1` 已快进远端 `master`。[同版 Windows、Ubuntu、覆盖与契约 27 项](https://github.com/zhengcb81/company-wiki/actions/runs/46144978237)及正常 push smoke 23 项通过。宿主消费旧完整原请求或同一完整请求的紧凑指纹，并用冻结请求保证两种收据都指向原作业。真实组合用上一版 MC 找回已保存原件，新版提交后宿主真实丢回包，公开 recover 和 lookup 均回到同一结果。派发计数 1，音频与旁路文件 SHA 未变，零外部调用和新增费用。只把旧 1 微秒测试改为确定的截止时刻，实际退休和失败理由继续由同一业务路径验证。
- MC `f1d90c4f774343247c71de47142f93ae55004c69` 已快进远端 `master`。[精确双平台](https://github.com/zhengcb81/MeetingConverter/actions/runs/46145658229)及独立原生 7 案通过。同版组合见 `C:/Temp/s6a/mc-cwp-p2-proof/compose-final.stdout.log`，三个自有夹具目录已清理。保留旧回执与原始资料字节。
- 行业研究 `244bf4009f38261adad96999b54307fa721f52d0` 已快进远端 `main`。用公开 CLI 复现双落点不可用、历史残件和轮转，固定参数本体与 `--参数=值` 是同一个解析入口。诊断保留原错误选项、引号和退出码，折行的合成凭据均隐藏。最后定向 20 项及 7 子例，增量独审和[同版 Windows、Ubuntu](https://github.com/zhengcb81/industry-research/actions/runs/46147681380)通过。
- StockWiki 正式运行源码 `334980aa3af745877dda5cd4fd6d2a6cc5c47fd1` 原生 Windows 2,426、Ubuntu 2,420 项全过，真实 CWP 接收器独审 16 案。Windows C06 在完整互补两组中 513/513 通过。Ubuntu 初轮四个历史发布夹具在 IQS 原 SHA 核验处失败，历史 Git blob 保存 LF，信任根绑定原 Windows CRLF 输出。测试提交 `c8ff3bc514c5e4fd81c2fa76f3758ddf54b7b1dc` 仅显式保存历史导出元数据，保留固定旧提交、正式校验和所有用例。独立核对两套 Windows 原归档与新归档逐字节相同，已发布的新 IQS 的 48 项封存文件原 SHA 不受 Git 配置影响。Ubuntu 完整 C06 510 项通过，原有 3 个 Windows junction 用例按平台跳过，所有分组退出码为零。StockWiki 无远端，同一候选已经快进本地 `master`，保留主目录并行改动。
- IQS `325c02d7e3770d1d2ab60bfa1047eddb8164abaf` 已快进远端 `master`，正式 Windows、Ubuntu 和覆盖聚合均通过。Basic、Bearer 首行只有类型、实际值在后续行的情况已由同一个本仓诊断渲染器覆盖。独立 4 个实际 CLI 场景和对应原文字节形态通过，原错误、退出码和可冷读异常不丢；新旧持有轮转日志路径均实跑。 [同版全矩阵](https://github.com/zhengcb81/invest-quick-scan/actions/runs/46148341265)。
- Dashboard 最终源码 `bbea76a47086b626bb26cfc55dc12a73fb8b7305` 独立 7 个 ASGI 发送/完成态和本机同连接真实 Uvicorn 测试通过。正文完整后后台失败单独留痕，不再伪作断流；首个发送失败不会再发送第二次响应头。真 Chromium 3 项、前端 371 项、类型检查和构建通过。最终 `69678ed3ae4c4d8078aff8b389f7931fad63110b` 只修 3 个全量旧夹具，保留 503 原错误、真实冷读确实不存在及两种队列状态的真进程唤醒和回收，定向 Windows、Ubuntu 各 57 项与独审通过。[精确正式全量 CI](https://github.com/zhengcb81/investment-dashboard/actions/runs/46149242044) Windows 1,857 项、Ubuntu 1,851 项和每平台 383 个子例均通过，前端 29 个测试文件全过。已用同一提交快进远端 `main`。
- StockQA `52296988042bd076a7987d376b354440227ba9ee` 已快进远端 `master`。历史包沿实际接收器的已发布名称与完整内容绑定原作业。旧已付工作按原账本取回，未重复请求。增量独审 6 项原生定向与[同版双平台全量](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/46147732074)通过。

#### 早期候选记录（后续状态以上方为准）

- CWP 宿主读取紧凑的 `request_sha256`，与冻结的完整原请求绑定，历史完整收据沿原规则。组合用发布旧 MC 制造已保存原件，新 MC 接收，真实宿主丢回包后通过公开 recover 找回。发送一次、回查一致、原本两文件 SHA 不变、零外部调用和费用。此前完整双平台只有一个旧 CWP 测试以现实 1 微秒赌超时。在边界时钟确定超过截止时间后，实际退休状态、错误理由、计量阈值保留，相关定向 Windows 89 项通过。最后 26c392ed 的生产源码与组合版本 4d7beb47 相同，等待最终同版 CI。 [最终 CI](https://github.com/zhengcb81/company-wiki/actions/runs/46144978237)。
- StockWiki 初版全量 Windows 2413 项和 Ubuntu 2407 项已过，但独审不得据此通过。真实 CWP 已拒绝的截尾、重复键、活动保留或错误编码不能结算原 pending。最终 334980aa 已通过 68 项定向，原包范围复验含原生两个编码对照。旧 C06 的 15 分钟包装运行没有最终验收，已将 Ubuntu 失败组定位到 qualified pool，先跑最小原生对照。
- IQS 已验证原生 Port 0 的启动和 HTTP 诊断、实际 Windows 文件轮转、provider 读断流。本仓 323 文件 AT-11 为零。测试同时安排真实 POSIX 开句柄。因此仍须按原集合证明验证最新 1f221751。 [草稿](https://github.com/zhengcb81/invest-quick-scan/pull/2)。
- Dashboard 7d573cc 原生 Windows 93 项、浏览器两个真实场景和前端 41 项通过；随后发现已配置的次级 F4 读取入口未接相同日志边界，继续补原入口后冻结最终候选。 [草稿](https://github.com/zhengcb81/investment-dashboard/pull/2)。
- StockQA 9577d9f 的真实 GET/POST 强停、原费用、双历史号与原账不变已确认。独审发现 argparse 渲染折行与旧 ready-only 的错误原号绑定，当前在同仓短路径隔离返修。原业务与保持可信的历史登记路径照旧。
- IR 初版独审发现渲染折行和损坏原 pending 的静默丢失。15bb7fd 定向 23 项通过，保留普通事件、完整原包和既有机器协议，失败的旧 pending 留在本地。 [草稿](https://github.com/zhengcb81/industry-research/pull/2)。
- MC 最终 f1d90c4 双平台正式 CI 通过，独审 7 个真实原生入口对照通过。普通收据仍返回原请求，含敏感旧请求只返回同一完整原请求指纹，旧证据字节不改。待 CWP 读取端发布后正式快进。 [双平台 CI](https://github.com/zhengcb81/MeetingConverter/actions/runs/46145658229)。

## 2026-11-27 22:54 UTC — P0-01 至 P0-11 分批派工

用户要求总控直接派 agent 执行 11 张止血卡。会话同时可运行 3 个子 agent，各卡使用独立 agent，空出席位后即派下一张。11 张卡已全部启动，使用 `C:/Temp/s6a/` 下的独立候选工区。当前记录按候选独审和发布进度更新。原 `C:/Temp/s6/` 工区及作者未提交内容仍作为只读参考。若原作者先交付，从同一发布目标核对两套候选并接受一套，保留已有测试与独审。

| 卡 | 新候选工区 | 候选 SHA / 当前状态 | 实施者的定向证据 |
|---|---|---|---|
| P0-01 | `C:/Temp/s6a/audit` | `c41db5ddc78506b3f665983fdae715626ff04581`，独审通过，本地 `main` 已快进（无远端） | 原 CLI 复现 `NameError`；Windows 6 项通过，审计三类回执从新进程查读，同一动作各执行一次 |
| P0-02 | `C:/Temp/s6a/et` | `2f7e03db01c9aed817811e07b7e83acddeac4ba0`，远端 `main` 已核对，[CI 通过](https://github.com/zhengcb81/earnings-transcripts/actions/runs/46082021743) | Windows 37 项定向通过，另在实际 console-subsystem Python 验证无新控制台及进程树回收 |
| P0-03 | `C:/Temp/s6a/ir` | `5edb9fb561f077d828af00b921dfbdc0926eb412`，远端 `main` 已核对，私有 CI 待查 | Windows 104 项及 11 个子测试通过；最终再验 3 项，覆盖依据渲染、模型透传、裸输出路径和独立安装 |
| P0-04 | `C:/Temp/s6a/stockwiki` | `6c75adf45c1ed76735d64f561268e951cb92c862`，独审通过，本地 `master` 已快进（无远端） | Windows 8 项定向通过，邻近回归 208 项通过，覆盖 SQLite 特殊路径、回滚和 HTTP 请求框架 |
| P0-05 | `C:/Temp/s6a/iqs` | `b4aee7fb05671b162ef7f6d8e270ef3cb2692e52`，远端 `master` 已核对，[CI 通过](https://github.com/zhengcb81/invest-quick-scan/actions/runs/46082564988) | 邻近定向 136 项通过，最终 55 项通过；实测锁竞争、冷读、并发成功不可覆盖和无窗启动 |
| P0-06 | `C:/Temp/s6a/cwp` | 远端 `master@d1987560eafe97e71753cf3e5d7e6712d661bbdd`，[CI 通过](https://github.com/zhengcb81/company-wiki/actions/runs/46083438812) | Windows 定向与独审通过。实测判定已发布的原件后再停进程，部分写入继续；合并版推送钩子 23 项通过 |
| P0-07 | `C:/Temp/s6a/ff` | watchdog `035d415b81268d1192721cfdc7b743238f674d32` 已入远端 `main`，[CI 通过](https://github.com/zhengcb81/filing-fetch/actions/runs/46083923728)。T3 `82c749464b494cf8dc9ec9e694c433adb02717e5` 也已入远端 `main` | watchdog 28 项通过，已有输出不触发新的尺寸拒绝。T3 最终 18 项与跨仓四案通过；正式绑定待验 |
| P0-08 | `C:/Temp/s6a/sid` | `8bc6e93b55142e0eff464c14adc08ebc93fb59c3`，远端 `v2-clean-rewrite` 已核对，[CI 通过](https://github.com/zhengcb81/StockInfoDownloader/actions/runs/46082044981) | Windows 102 项定向通过，实测 HTTP 截断、原 PDF 保留及占用后原子替换 |
| P0-09 | `C:/Temp/s6a/rf` | `5a28c0c88df1a8e8fb9b167dbd884eebef7d7894`，远端 `main` 已核对，[CI 通过](https://github.com/zhengcb81/revenue-forecast/actions/runs/46082671176) | Windows 170 项和 13 个子用例通过。另有 1 项既有跳过、1 项在基线也失败的历史 review 断言，交 Phase 1 更新 |
| P0-10 | `C:/Temp/s6a/mc` | `c0ec9c168d8f2c038405ab0c6cbab0438ff5ad87`，远端 `master` 已核对，[CI 通过](https://github.com/zhengcb81/MeetingConverter/actions/runs/46082052941) | Windows 137 项定向通过，真实 CLI 和 ffprobe 验证坏配置、坏音频及正常音频，新增供应商请求为零 |
| P0-11 | `C:/Temp/s6a/dash` | `de62760090c6380914b5c30c4726afe85c5234d7`，远端 `main` 已核对，私有 CI 待查 | Windows 7 项启动测试通过；邻近 55 项通过，另 1 项 M8 过期断言在 `666e2426` 同现。保留已有 RF 配置和 48766 运行 |
| P1-00 | `C:/Temp/s6a/spec` | 候选 `b11d45f457a60203bbc7ecb6e598704e4904013b` 已独审；同一工具文件发布于 CWP `7320c52a2a6daf2d424c35216fa6ed3cad88f063` | 25 项通过，实际 pytest 验证子集选择、收窄配置、合法输出选项、缺失项和合法包导入。CWP P1-01、ET P1-03、RF P1-05 已按正式基线开工；各自旧测试差异按根因处理 |

RF 的一次隔离测试把过长请求放在 Windows 命令行，启动失败后 pytest 把继承变量带进本地工具输出。现已将请求改由 stdin 传入，并在启动测试进程前白名单化测试环境。后续施工沿用环境隔离，保留 Windows 和临时夹具所必需的变量。凭据值不抄录到计划或受版本控制的证据中。

## 2026-11-28　T3 组合与 Phase 1 首批

- **P0-07 组合证据**　用真实 FF 和 CWP 进程、CN/HK/US 本地采集替身和一个损坏原件执行四案，四案通过。三个市场各 discover/fetch 一次，损坏原件零采集。同一 run 冷读与再执行的回执相同，新调用为零。CWP 提供方已发布 `1a62edf1d0d89567a5a552709d7027880ea3b857`。第一轮复验发现 FF 短请求将探针诊断落入默认目录。已用 `--jobs-dir` 接入原 DirectRun 回执及 outbox，FF 候选 `82c749464b494cf8dc9ec9e694c433adb02717e5` 经独审，18 项回归通过。固化脚本的最终组合四案再次通过，安装根 `.ff_jobs` 零残留，临时目录已回收。复跑用 [replay_t3_composition.py](review/replay_t3_composition.py)。
- **P1-01 CWP**　`C:/Temp/s6a/cwp-p1` 从发布工具版开始。Windows 31 项定向通过；全目录收集涉及历史外部依赖，在处理真实收集和运行清单。保持开发者快测。
- **P1-03 ET**　`C:/Temp/s6a/et-p1` 真实 Windows 收集 831 项，旧 CI 从未覆盖的退出及回告断言已逐一追踪。完整单跑超过 610 秒，按适用平台分片并核对执行并集。旧退出码、原作业、输出协议和本地脱敏留痕保留。Windows 收集 833 项，分为 251/297/285，六项 F4 回归通过。候选 `93c522e68917c8540138585a47200cba5d369333` 修正 GitHub 的 job/step 环境与同 SHA 采证。已推送 [ET 草案 PR](https://github.com/zhengcb81/earnings-transcripts/pull/1) 等真实双平台组合验收。
- **P1-04 SID**　`C:/Temp/s6a/sid-p1` 已按正式 `8bc6e93b` 开工，补齐真实离线测试发现以及 Windows 原生执行。
- **P1-05 RF**　`C:/Temp/s6a/rf-p1` 定向 82 项通过。移除过时的缺 review 拒绝期待，保留实际 SHA 错拒绝；查清被旧硬编码测试列表遗漏的四个收集故障，正在核对完整离线执行。

## 2026-11-28　Phase 1 首次 CI 反馈

- **CWP ↔ FF T3**　[FF 正式 CI](https://github.com/zhengcb81/filing-fetch/actions/runs/46086264095) 通过，实际 CWP 配置用四份隔离夹具完成 `open/close`，采集派发为零且临时目录清空。CWP 首次 [精确 CI](https://github.com/zhengcb81/company-wiki/actions/runs/46085744052) 的架构测试暴露按字符串动态导入。候选 `ac9ba2b3d176ddb7fe01c5a41c24d5b1bd3b6288` 只用显式 CWP 公开入口，保留原测试红转绿。独立 Windows 复验两项通过，已保留在途的暂存与未暂存差异并快进、推送 `master`。 [修复版精确 CI](https://github.com/zhengcb81/company-wiki/actions/runs/46088694086) 通过。原 FF 版本组合再跑四案均通过，冷读后重复同作业回执一致、三市场派发计数无增量。正式绑定保持独立待证。
- **P1-03 ET**　[首次双平台 CI](https://github.com/zhengcb81/earnings-transcripts/actions/runs/46086664981) 识别三类实际问题。Windows 原文比较改用文件身份，Linux 不解析 Windows 原生绑定，强停后以原作业的持久事件区分已知中断和尚未确认，费用保持 `unknown`。Windows 上六项针对用例通过，Ruff 与双平台 mypy 通过。`b0d8394ea0983d0c0c6ebc39d5be1da0151c3ffb` 已推到原草案，[六个执行分片与覆盖归集](https://github.com/zhengcb81/earnings-transcripts/actions/runs/46088338831) 全绿，独审核实所有原作业与零重发断言后已快进 `main`；[主线同版 CI](https://github.com/zhengcb81/earnings-transcripts/actions/runs/46089171631) 也通过。ET 用 CI 直接运行 `quality/source_checks.py` 达到本仓架构基线检查，后续保持这一个检查入口。
- **P1-02 FF**　从已发布 `82c749464b494cf8dc9ec9e694c433adb02717e5` 创建 `C:/Temp/s6a/ff-p1` 开工，Windows 收集基线 1,885 个节点。只在该工区改工程检查和隔离测试。主工区的财报报表施工归原 owner。
- **P1-04 SID**　把实际旧提交的 HTTP 断流和原件替换缺陷作为红证据。Windows 首次完整运行还找出请求夹具身份歧义、安全作业号的旧断言和参考工具自测的进程污染，正在消除根因。候选 `7c34f34c4be4c76f2363097b9be58ab84a3089db` 保留作定位依据，待接受版本另记。
- **P1-05 RF**　旧 CI 漏跑的身份夹具和原子写用例已按公开契约修正。候选 `fed82030b640be3633ea683f0e21377d17806677` 的 87 项 Windows 针对复验通过，完整 Windows 执行进行中。日常 12 项快测继续保留。

## 2026-11-28　共同根因与新候选

- **P1-00 公用路径归一**　[SID 首次双平台 CI](https://github.com/zhengcb81/StockInfoDownloader/actions/runs/46088974903) Ubuntu 通过，Windows 543 个 SID 用例通过及 11 个真正联网用例被隔离。参考工具把 Windows 短路径与长路径视为不同目录，误拒两项参考自测。已在公用实现统一规范化两侧路径，保留越界拒绝及原收集对照。两项复现红转绿，Windows 自测 26 项加 7 子项通过，独审通过。新参考候选 `66dc8881bc441c89918c8c306457572160d3e772`，树 `33ca2b5d7c77786416e5d436f589948785fb494b`。SID [草案](https://github.com/zhengcb81/StockInfoDownloader/pull/1) 的精确候选 `31fbefc6e75ad2f6cd80c255c19e3fcba5421432` 用同一份修复重验。其余采用者在各自候选冻结前核对同树。
- **P1-02 发现的 CWP 旧资料期次缺口**　干净目录和独立 `ac9ba2b3d` 证实，带可信标题与披露日期但缺结构化财年的旧 HK sidecar 被来源查询 `found`，路径无关候选却返回 `fiscal_year=null`。明确期次的对照返回 2024。FF 保留真实不符拒绝。总控追踪到本地匹配走标题年、公开清单只投影显式期次的语义分叉，后续由 CWP owner 先统一期次证据，不从查询输入补写，也不做公司特判。
- **P1-06 Audit**　隔离工作树 `C:/Temp/s6a/audit-p1`，候选 `17728e785c5dd0865c102985ac16f8f52c4034ff`，同一参考树。Windows 无默认 HOME 的旧收集在导入时失败，红测定位到显式安装也读取默认目录，现只在选择默认目的地时解析 HOME。强停池状态复验入测试发现，三类 F4 回告、显式安装和架构回归 15 项通过。Ruff、Python 3.12 工具 mypy 通过，完整 Windows 收集及运行在本仓执行，无远端发布。

## 2026-11-28　Phase 1 发布与托管验收

| 卡 | 正式状态 | 证据或待办 |
|---|---|---|
| P1-01 CWP | [草案 #2](https://github.com/zhengcb81/company-wiki/pull/2) | 初次汇总在 Windows 完整 Git 检出阶段遇到历史文件超过 260 字符。Linux 收集通过。Windows 本机收集 16,760 项，16,628 项适用，其余 132 项逐项有原因。正式组合测试另暴露采集替身未声明证券身份。按实际日志修托管环境和夹具后再复验。 |
| P1-02 FF | [草案 #1](https://github.com/zhengcb81/filing-fetch/pull/1) | 52 项及 7 子项、5 个采集用例、10 个电话会用例通过。首轮全 CI 暴露 Windows 缺 IANA 依赖、旧测试依赖路径拼写与生产布局，逐项由 FF 负责。 |
| P1-03 ET | 主线已发布 | `b0d8394ea0983d0c0c6ebc39d5be1da0151c3ffb`，双平台及原作业冷读独审通过。 |
| P1-04 SID | 实际发布线已发布 | `v2-clean-rewrite@9c25b42f27027a88ee2c67fe95887fbff1876e10` [双平台主线 CI](https://github.com/zhengcb81/StockInfoDownloader/actions/runs/46092801247) 全绿。统一微秒、毫秒粒度的旧预算夹具到可控时钟，三个过期时序用例无需等实钟，断流与原件保护仍用真实 HTTP 和文件系统。 |
| P1-05 RF | [草案 #1](https://github.com/zhengcb81/revenue-forecast/pull/1) | 首轮 [完整双平台 CI](https://github.com/zhengcb81/revenue-forecast/actions/runs/46091629871) Linux 27 红、Windows 28 红，各实际运行约 4,000 项。逐项归因，最快 12 项日常验证已经保留。 |
| P1-06 Audit | 本仓隔离整改 | 861 项原生 Windows 收集已证。完整串行超时且没有执行凭据。独审要求逐片实时保留结果，并补齐完整审查链、旧技能文件漂移和机器输出检查。在真实回放中另发现 finding 可用篡改过的部分字段重放，owner 正在修复。 |
| P1-07 StockWiki | 本仓隔离整改 | `d8eca90a307ef425ccb64e913204ac8b1de30d70` 收集 2,389 项，冻结的 CWP/IQS 组合 32 项通过。原生全量和 C06 独立执行仍待回执。 |
| P1-08 至 P1-12 | 按 owner 顺序接续 | 已独立核对 IQS 正式远端基线。保留正在运行的用户工区。 |

总控通过 CWP 隔离源工区复现正式查询和下载前复用的两条期次分叉。独审证实标题中的刊载日期会被旧复用解析错当财年。同步用可信披露标题统一两条入口，日期和跨年范围保持未知，可疑本地文件保留补证线索。已为旧读取指纹、旧原文 SHA 及错期复用加红绿回归。该项仍在独立接线验收，暂不记发布。

## 2026-11-28　Phase 1 执行与并线接续

- **FF P1-02**　首轮绿灯后独审发现目录锁用例借助拦截器构造 busy 结果。改为独立进程持有 CWP 实际 `SourceCatalog.operation_lock`，验证扫描得到可重试的 `catalog_locked`、原文 SHA 不变且 FF 复用零下载，释放后真实扫描成功。Windows 用例 17.17 秒通过。[精确候选 `85945fee` 的七项双平台作业](https://github.com/zhengcb81/filing-fetch/actions/runs/46095840063) 全绿，已使用常规 pre-push 的 11 项快测推入远端 `main`。[发布线同版回执](https://github.com/zhengcb81/filing-fetch/actions/runs/46096589886) 也已通过。公开 `open` 回包丢失时，原 FF CLI 实证会留下隔离 CWP 目录。已由 FF 在同一 run＋case 触发 CWP 公开幂等清理，受影响 19 项通过，独审验证清理同时失败时两个异常仍可冷读，同号返回原收据、四案零派发。`c72c3a12995dec3b5acd462d805ab344f35f2712` 已快进正式 `main`，[正式双平台及聚合](https://github.com/zhengcb81/filing-fetch/actions/runs/46105280791) 均通过。最终两仓脚本离线四案再次通过，每个市场一次下载替身，坏原件零，清理及同号冷读通过。已通过 FF 的公开连接用真实 CWP 配置尝试四次开关，全部成功且零派发；生产正式绑定和实际 T3 回执仍待验。
- **CWP P1-01**　Windows hosted 检出修正后，US、CN 的真实 RF→FF→CWP 使用 loopback 采集与复用。[组合 CI](https://github.com/zhengcb81/company-wiki/actions/runs/46095233076) 已通过。两个配置入口曾无条件解析默认用户目录，已由同一 owner 解析器仅在出现变量时读取，显式隔离配置可无 HOME 正常工作。历史期次从已捕获的披露证据解析，发布日期或跨年范围不能冒充财报期次。完整矩阵仍发现正文构造器导入冲突、Windows 依赖注册表的 MIME 推断，以及实际来源资格和原件恢复等问题，按共同根因对照失败节点逐项修复。已复现原件遗失后同 SHA 重取因可变披露日期触发 immutable provenance 冲突。源码改为在恢复原件前验证并保留既有捕获绑定，异质或畸形绑定不会产生孤立原文；新上游观测按既有日期规则处理。Windows 来源资格与采集 94 项通过。随后修复 Windows 同根路径别名和零秒读取到期，原件读取及入库边界分别 68、86 项通过。用真实中断、原身份冷读和已存回填验证缓存复原且不再付费。共享 AST 指纹先红后绿，保留已发布 3.13 指纹，独审核对及 27 个共享检查通过，IQS 已在真实 CPython 3.12.12 通过同一棵树 `c090b6e4601bd5343e25de5f108f97c0c54454b6` 的全仓基准。CWP 最新候选 `277d5326733ea1da050dab3637adf5bf900f2318` 的 [公开组合](https://github.com/zhengcb81/company-wiki/actions/runs/46103963612) 已通过，[第三轮全量](https://github.com/zhengcb81/company-wiki/actions/runs/46103963604) 验到历史 activation CLI 早已退休、运行用的 console 选项已迁到本仓启动层，以及 Linux 在强杀时空闲 Worker 可先退出而漏终态。独审在隔离 Windows Junction 验出原文会先越出根再拒绝。已改为解析并校验原件与 sidecar 路径后才写入，48 项写入回归通过；共享父进程活性判定使 Worker 停止新领取，由 watchdog 唯一写强停终态，真实冷读每个 attempt 恰一条，现存账与派发不增。默认 wiki 根跟随配置，删旧用户目录猜测。历史激活事务仍测试，退休 CLI 检验真实零写。复用了同一个测试 SQLite 生命周期修正释放，48 项版本类回归通过。已跟当前主线文档对齐，精确 `e3f7dc743f58f1629bd72a9a4cd735d1ff960625` 的 [全量双平台](https://github.com/zhengcb81/company-wiki/actions/runs/46105564129) 正在执行。
- **RF P1-05**　首轮 Windows 仅余一个并发失败时，根因落到测试共享发布登记文件。新版每个用例使用独立登记，仍走真实 CLI；stdin 替代 Windows 超长参数，子进程按所需环境构造，快测 Ruff 使用无缓存运行。Windows 55 项定向复验后，[双平台首次通过](https://github.com/zhengcb81/revenue-forecast/actions/runs/46095931282)。独审发现 Windows 路径守卫漏检并用四个反例红转绿，新稀有并发失败又证明单文件反馈的查重加追加未持同一文件锁。复用本仓 OwnerFileLock 后不同事件不丢、相同事件只写一次，冷进程可补投且再次 flush 为零，五组实际回归通过。[候选 `d147758b` 双平台](https://github.com/zhengcb81/revenue-forecast/actions/runs/46099650739) 全绿，已用 12 项快测推远端 `main`，[精确发布版 Windows 与 Ubuntu 工作流](https://github.com/zhengcb81/revenue-forecast/actions/runs/46100063790) 也已通过。
- **Audit P1-06**　独审发现共享可写源码被临时测试夹具修改、随后还原时可能污染另一分片。真实双分片红测复现已污染值，改为收集、各分片及参考测试从同一个 Git blob 集合生成各自物理副本和独立状态根。负控红转绿，恢复复用确切的已有成功回执。`f4a2d5d5f75c140bcf5bc5d6a67adbae6c93ab17` Windows 六片 869 项实跑全部通过，参考工具 26 项加 7 子例，独立复审通过并快进本地 `main`。原并行 PWF 字节未变。无远端，Linux 已配置，未实跑。
- **StockWiki P1-07**　`6cd6d7ef5ad706c1e4581e91f2c87107be112572`，Windows 精确清单和执行各 2,390 节点，零跳过，历史 C06 另 513 项原生实跑通过。独审核对测试与执行节点集合、C06 冻结依赖及测试启动器相同，确认事务回滚、SQLite URI、Windows 长路径与实际反馈。已快进本地 `master`，原 PWF 三处未提交差异逐字节保留。无远端，Linux 工作流已配置，仍未实跑。
- **IQS P1-08**　基于 `b4aee7fb` 的独立工区完成首轮收集调查，发现数个组合直接导入只存在于本机的实验仓或私有测试工具。将可移植的行为在公开协议上运行，真正依赖 owner 资产的组合仍保留精确版本及实测待办。候选 2,309 个 Windows 自足节点已收集，实际 HTTP 半截响应、冷读、锁竞争和无窗行为定向通过。[草案 #1](https://github.com/zhengcb81/invest-quick-scan/pull/1) 的 Linux 首次运行因旧发布基准的 CRLF 字节仅由 Windows 检出配置生成出现成批拒绝，基准真实发行字节已由 Git 保持且原 SHA 不变。修复 Windows CI 日志输出编码与证据上传目录，使用步骤作用域的 runner 临时目录。精确 `08a17bc` 的组合在 Windows 有 135 项失败，Ubuntu 有 264 项失败和 19 项错误。已从实际 CI 定位题库内其他发行字节与进程级反馈身份污染，IQS owner 已修复反馈调用修改进程级环境导致后续作业串号，保留 188 份发行原始字节，对历史重放按业务臂稳定排序。边界 174 项、原件和回放 236 项、事实 CLI 23 项，6 项此前依赖专用 owner 资产的代表测试实跑。[同版初次双平台](https://github.com/zhengcb81/invest-quick-scan/actions/runs/46104084859) 业务执行均绿，聚合准确识别漏标的跨仓 temporal owner 节点，已以实际 StockWiki 精确版本另跑通过。开发快测已通过 1,068 项及 391 子例。[新候选双平台](https://github.com/zhengcb81/invest-quick-scan/actions/runs/46105293396) 待验；跨仓 C06 的剩余问题由 QA 历史 fixture 转换为公开 membership 端口，保留委托流程。

- **MC P1-12**　原生 CLI 的 `--config` 以真实 WAV、实际 ffprobe、随机端口回环 HTTP 红转绿。CLI 覆盖配置选择，坏显式配置不退回或派发，200 响应断流只 POST 一次并可从新的 owner 进程按原号查回，费用未知保持。原 404 项 Windows 执行中 45 项共用失效继承句柄，汇集测试启动器后同一真实反馈集合 67 项通过。精确候选 `6955b49ad8b5ec327a2260d65401b6ed2e570c88` 的 [Windows 与 Ubuntu CI](https://github.com/zhengcb81/MeetingConverter/actions/runs/46099708180) 全绿。独审追加 21 项无窗复跑及真实含空格配置路径验证，通过后以相同 SHA 快进远端 `master`。[发布版双平台回执](https://github.com/zhengcb81/MeetingConverter/actions/runs/46101904058) 已绿。P2 仍需改进坏显式配置的错误归属文案。
- **Dashboard、StockQA、IR**　分别在本仓短路径隔离开工。Dashboard 修收集冲突和 React 真实竞态；StockQA 已用 IQS 公开导出替代私有测试导入，并用 SQLite 坏 checkpoint 复原历史回归；IR 在真实 CLI 通过本地 HTTP 研测推荐依据与报告，Dashboard 首轮 Windows 1,803 项通过、14 项失败、26 项 CWP 夹具错误，并发现 M8 路由组合根把能回取整个 catalog 的绑定方法传给了窄路由。StockQA 本机串行 900 秒触发期限，先执行 716 项、出现 68 项实际失败，证据指向旧夹具子进程入口和诊断读取方式，继续检查实际日志的可复现性。IR 精确业务 `a81cfdd` Windows 327 项及 102 子例通过，另跑 owner 比较 2 项及 14 子例；私有 PR `ef5c791` 已成功触发 [原生双平台运行](https://github.com/zhengcb81/industry-research/actions/runs/46102140560)，Ubuntu 通过，Windows 四项失败都比较了同一物理目录的 8.3 别名与长名称，改测试夹具统一根后再验。修复后的 IR `208d6a1b10bcc06e3a0ed404d5b9ddb8dd88169e` [私有精确双平台](https://github.com/zhengcb81/industry-research/actions/runs/46102700730) 全绿，Windows 327 项及 102 子例。独审用三个本地端口复验配置顺序、实际模型、完整报告和 200 截断请求只派发一次，快进远端 `main`。Dashboard 继续修 [真实双平台运行](https://github.com/zhengcb81/investment-dashboard/actions/runs/46104428365) 暴露的 OS 路径、句柄和浏览器重现问题。StockQA 独审用 13 个原生用例确认已改善部分冷恢复，发现正式快速扫描调用仍会把坏 checkpoint 当作缺失，还缺真 HTTP 搜索与重收据端到端。最新真实 CLI 已复现损坏成员让同批健康成员也得不到结果，在 StockQA 独立工区从 owner 读取契约修复。

## 2026-11-28　四路待收口与 SID 第二次发布

- **SID P1-04**　新的原生强停组合发现无 Windows 用户根时，默认状态在显式反馈路径之前解析。采用既有配置优先级，从 OUT/DIR 得到隔离状态位置，无可用用户配置时才选择系统临时根。独审用实际 CLI 验证 OUT、DIR 与临时态各只 POST 一次，DIR 硬停后按原 run/attempt 冷读，原收据字节不变。独立 12 项通过。精确版本 `33377928b928cfcb92457c2e49a57eacd8391201` 已发布至实际 `v2-clean-rewrite`，[发布 CI](https://github.com/zhengcb81/StockInfoDownloader/actions/runs/46107181725)双平台通过。
- **CWP P1-01**　旧进程内清理在 pytest 已执行完成但仍持有真实 SQLite 句柄时以 WinError 32 改写成功退出。CI 启动器拥有独占临时根，在子进程退出后统一回收，输出证据留在原目录。原生子进程用 0 和 1 两条路径验证退出码和临时数据，真实 Windows 目录联接夹具不使用慢 PowerShell。独审通过；历史直接 pytest 的回退仍沿用原生命周期，托管 CI 复现的问题已覆盖。父进程根的命名进入现有 Git 临时文件模式，完整 P4 Windows 34 项通过。候选 `f334cf33e65c9f11eeff7ce5c130f9007a87ad6c` [全量](https://github.com/zhengcb81/company-wiki/actions/runs/46108246973) 27 项和[公开组合](https://github.com/zhengcb81/company-wiki/actions/runs/46108246971)均绿。覆盖聚合核对两平台完整收集与实际执行。以精确 SHA 快进远端和本地 `master`，底层原件与目录均不在范围，所有本地暂存和未暂存差异保持原样。精确发布 [Windows、Ubuntu 完整 27 项及执行聚合](https://github.com/zhengcb81/company-wiki/actions/runs/46109776696) 和[公开联调](https://github.com/zhengcb81/company-wiki/actions/runs/46109776718)均通过。收集并核对实际执行的适用节点为 Windows 16,628、Linux 16,573。
- **IQS P1-08**　[上一版同 SHA CI](https://github.com/zhengcb81/invest-quick-scan/actions/runs/46106295054) Ubuntu 2,295 项、Windows 2,308 项及执行清单对齐。独审复现畸形公开回放错误串入外层作业，已将各解析后路径绑定显式调用上下文。准备作业在锁占用时可读已提交终态，放弃等待后仍能收录原调用的迟到结果，不重新开始。84 项定向及独审通过，`6da5e0f7e21f9e0cb84a0724707c23f55c5b2027` [精确在线矩阵](https://github.com/zhengcb81/invest-quick-scan/actions/runs/46108302262) 两平台与覆盖聚合通过。旧 C06 四案使用过时的私有 membership fixture，owner 正接新公开接口。第 5 案旧夹具手组多工具请求，首轮入参在发送前测得 259,925 超出 240,000 的预算，未进入模拟强停。保持原超限保护，按正式 owner 冻结分包重做了真实强停。Windows 正式注册与合成回环只 POST 一次，原检查点落盘后退出 86。无当前凭据或额度配置的冷进程封存全部十二题，原文件和账本不变，新增请求及费用为零。超额反例也通过。独审核对运行记录与 Git 归档字节，测试和回执纳入 `18811363957b3cc5014c21f7f79f85fe797ef71a`，[精确 CI](https://github.com/zhengcb81/invest-quick-scan/actions/runs/46111195318) Windows、Ubuntu 与覆盖聚合通过。其余四个 C06 用例也经 Windows 分批原生实跑通过，覆盖真实授权、原响应封存、全量不重发、部分题包和原模型作业硬停。较低进程优先级令初始化超过原时限，切回正常优先级后通过，原时限和限额不变。独审核对公开会员夹具及各用例收据，同一个 IQS 提交以精确 SHA 快进 `master`。[发布版 CI](https://github.com/zhengcb81/invest-quick-scan/actions/runs/46112107953) Windows、Ubuntu 与覆盖聚合均通过。
- **Dashboard P1-09**　[精确私有 CI](https://github.com/zhengcb81/investment-dashboard/actions/runs/46106571261) Ubuntu 通过。Windows 复现超过断言的句柄计数和剩余时间浮点精度。独立用原生 CPython 3.12 保存一次真实错误，确认 CLI 异常保留已结束线程和事件，HTTP 异常原因还保留已关闭流的内部上下文。已在拥有 CLI 和 HTTP 资源的调用边界生成脱敏异常链和代码位置，释放活动对象后向上抛错。实际 Windows CPython 3.12 定向 65 项通过，四种慢 HTTP 错误无句柄增长。故意留两个管道句柄的对照仍触发原限额。候选 `bdcd292d931603d73007acc3b7834fa84b17cd23` 的独审确认实测句柄与诊断正常，但[同版双平台](https://github.com/zhengcb81/investment-dashboard/actions/runs/46108967380) 暴露公开值多出内部诊断字段。现将原五个公开字段保持原样，脱敏链由 F4 私有持有。`d0f5f1331c0902a286410f01476d00e89d4f5da6` 原生 Windows 74 项通过，独立 5 项复验通过，[私有精确双平台](https://github.com/zhengcb81/investment-dashboard/actions/runs/46110656593)均绿。同一候选已快进远端 `main`。以 CWP `f334cf33` 实际打包、安装 wheel，在空 cwd 用 Dashboard `d0f5f13` 与 StockWiki `6cd6d7e` 走公开入口验证原件 SHA、摘要、证据、页/段落定位；Windows 1 项通过，172.40 秒。正式 Dashboard 服务未重启。
- **StockQA P1-10**　真 TCP 与坏原检查点两例通过独审，精确 [3871a75 双平台](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/46106479728)另外发现九项。把所有校验都包成统一读取错误，丢了既有直接读取的错误，又把 owner 原绑定拒绝误作损坏。现共享同一个实际读取校验，直接读取保留原错误，恢复保留可定位的原工作和尝试号，owner 拒绝保持精确原因且不会当缺失重新派发。309 项 Windows 原生回归通过。候选 `d547e1735beabaa3baf21dc79bd35c184367d8ef` [同版双平台](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/46108509964)均绿。独审另实测原作业的已存上下文或标准答案坏 JSON 仍会中止整批。归到原尝试号，由存量附件边界统一捕获，保留原字节、主检查点、原因链与明确的策略拒绝。`603a56e9102885fa9ffdff8550c48ec71b674e2e` Windows 定向 125 项和独立 10 项通过，[精确双平台](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/46110536413)均绿。同一 SHA 已快进 `master`，[发布版 CI](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/46112387858)双平台通过。C06 四个历史 IQS 用例已有同一冻结 `d547e17` 源码与公开 membership 夹具的原生通过证据。StockQA 委托回归也走正式 budget-managed 路径，真实本地 POST 后超时记录原费用未知；撤销后不可二次发送且回写未发送记录，独审核对测试字节。已将测试限定为三份文件收入 `75da3590522a806f09cb34c9db07161abad8a7f7`，[最终精确双平台](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/46112910355)通过，以同一 SHA 快进远端 `master`，[正式发布 CI](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/46114909472)两平台也通过。两个既有准入对照按原时限单独运行，JUnit 2/2 通过，单次启动包装在测试后格式化输出时报错，因此仅采用 JUnit 作补充见证。发布的运行代码与 `603a56e` 相同。
- **StockWiki P1-07 原生 Ubuntu 补验**　实际 3.13 完整执行 2,371 项通过、1 项跳过、2 项失败及 11 项同因浏览器错误。浏览器已装在隔离根，但正式测试启动器清理了浏览器位置设置。黄金样本 Linux 检出文本换行与原密封 SHA 不符，Windows 工作文件与冻结哈希匹配。只允许保留原冻结字节，不能更新预期哈希。真实 SourceExport 组合也因子 CWP 入口未收到所选源码环境返回 `receipt_missing`，继续核对真实输出与传递范围。修复在独立工区进行。六份样本核回同一套冻结哈希，实际 CWP 转发明确使用原始标准流和选定的 producer，Ubuntu 真 Chromium 11 项与 Node 调度验证均通过。`9605faec234c9b2798b4d1df4ef5f16dbfb42f25` 的 Ubuntu 全量 2,385/2,385，执行覆盖证明无差异。独审核对原字节和进程边界并同意候选设计。原生 Windows 同版 2,389 项通过、1 项失败，已用真实独立子进程复现为父进程退出后测试孙进程未持有预期管道。修正夹具实际句柄继承并保留原时限、预期失败、进程树和旁路进程断言。原 StockWiki 在途工作保持原样。

- **Audit P1-06**　Ubuntu 原生验证发现 mypy 不支持在平台类型中直接引用 Windows 标志，收敛到一个可移植入口。原系统测试按全局第 2 次 fsync 注入时误命中 POSIX 的冻结库目录，改为命中实际工作副本描述符。故障后子进程仍未启动，重启清除指定副本，冻结原内容保存。精确 `e0e2b0feb65d3c8650ff05afba7d7f6cebff24ea` Windows、Ubuntu 均 869/869 项通过，另每侧参考工具 26 项及 7 个子项，独审通过，已快进无远端的本地 `main`。本仓发布记录 `9a6d4a8f`。

StockWiki 最终候选 `dfbb399c08b80965507e504abc5d4e91aef29ab6` 仅改原生进程树夹具。真实 Windows 对照中，未指定句柄的孙进程启动但未持有管道，0.267 秒返回；显式交接 stdin/stdout/stderr 后在原 2 秒边界触发 `reader_timeout`。独审确认生产树、样本、C06 和收集政策字节一致。首次最终 Windows 全量被总控临时启动器外层 12 分钟上限截断，无完整收据。随后同一候选的 Ubuntu 官方离线全量执行 2,385/2,385 项，零跳过，覆盖核对无缺项。再单独运行原生 Windows 全量，保留实时输出和业务、测试原有时限。

Windows 串行版记录了完整失败证据。原进程树夹具已通过。14 项 CWP 组合在解析配置时因总控隔离环境不含用户根退出，2 项 StockWiki 费用冷读在启动子进程前复制无效 stderr 句柄失败。前者补显式隔离用户根并复验真实组合，同时将 CWP 显式配置对无关用户根的 eager 依赖纳入 Phase 4。后者让冷读和对账夹具显式使用原生标准流，保持原协议、时限及费用和证据断言。原冻结 CWP 与 IQS 依赖未变。隔离用户目录下，两条真实 CWP 组合复验退出 0，接通原件与公开查询。同一红灯环境的 StockWiki 冷读原基线 2/2 失败，修复后 8/8 通过。独审确认 `ec6297b096418c79743c8e318ed6a27dfda7fb61` 相对 Ubuntu 全量通过的 `dfbb399` 仅变更该费用夹具，保留双冷读内容、失败堆栈、预算不重记、超时和无数据库写入等断言。变更后的 Ubuntu 定向 8/8 通过。StockWiki 无远端，最终原生 Windows `ec6297b` 执行 2,390/2,390 项、零跳过，Inventory 和执行集合一致。快进本地 `master` 后，原分支三份并行 PWF 差异逐字节未变。

## 2026-11-28　Phase 2 开工

Phase 1 的最后本地发布为 StockWiki `ec6297b`，完整 Windows 2,390 项、覆盖证明及独审通过。原故障按下方记录保留。测试所用 CWP/IQS 独立冻结，过程中未调整任何原业务超时、价格或输出断言。总控先做 CWP，三名独立执行者并行做 FF、ET、SID。其它仓先用已有盘点，无需相互等待在本仓改同一文件。

| 卡 | 本仓实施工区 | 已冻结起点 |
|---|---|---|
| P2-01 | `C:/Temp/s6a/c2` | CWP 运行源码 `f334cf33`，所在主线含独立 PWF 后续提交。 |
| P2-02 | `C:/Temp/s6a/ff-p1` | `c72c3a12995dec3b5acd462d805ab344f35f2712` |
| P2-03 | `C:/Temp/s6a/et-p1` | `b0d8394ea0983d0c0c6ebc39d5be1da0151c3ffb` |
| P2-04 | `C:/Temp/s6a/sid-p1` | `33377928b928cfcb92457c2e49a57eacd8391201` |

首批各仓正在执行原生 TDD 和验收。当前尚无一仓宣布 P2 交付。

- **CWP**　原生先复现 T3 漏记、全落点故障无提示、进程内重复日志、折行和凭据型字段泄露。恢复入口、金融成员失败、冷读与旧运维入口另作真实进程验证。现有测试发现一个二进制来源错误协议多出 stderr 文本，已将供人阅读的诊断与既有机器通道明确分开。前三批组合包含 96、36 和 102 项通过，原套件中两项按现有条件跳过。洁净安装与全部指定入口一组 30 项通过，原 CLI 名保留。根据坏 PDF、HTML 实际反例恢复代码中被抑制的 97 个已捕获异常 cause，原业务拒绝、Dayu 本仓适配器、原字节读取和 AUTO 强停恢复一组 120 项通过。通过 Git hooks 后落成隔离候选检查点 `3f712906d737ffa92ef1f3ccb5352bd5abbac880`。源树例行 AT 比较在前一候选通过，当前还在清剩余真实吞错。所有变更仍在隔离工区。
- **FF**　候选 `375eddd7` 的原生 106 项和定向 23 项通过，已推独立分支并启动[正式托管候选](https://github.com/zhengcb81/filing-fetch/pull/3)。独审用真实本地进程复现普通失败在双日志目录失效时静默、坏可选诊断让已提交的取消返回失败、具凭据形状的原作业号无法从原调用坐标冷读三项，判定该候选不可合并。该仓用原候选固化了六条红灯，修复版 `313d032f` 的 48 项定向及 AT-11 已过，原三项独审问题确实关闭。但版本切换后补送旧作业最终回执会形成同一作业的两份终态观察，旧调度槽也需同类核对，仍不可并线。
- **ET**　`187b58f3` 被推到[独立托管候选](https://github.com/zhengcb81/earnings-transcripts/pull/2)。Ubuntu 原生同版定向 25 项通过，Windows 原生全量 851 项通过并发现一项原拒绝记录唯一性回归。另在真实文件系统发现审计可选回执的写失败缺原异常链，凭据形状的名称会进入 F4 引用。修复后 `d730ac9` 的 Windows 定向 46 项、强停组合 17 项和 Ubuntu 定向 45 项通过，已更新原候选。独审又复现 Windows 占用旧代日志时删除另一代、旧原作业号失去冷读、折行凭据后半段漏脱敏，以及缩写参数污染机器 stderr 四项，继续返修。
- **SID**　修复普通批处理即使已给公司名也提前查名，以及测试夹具未隔离查询两个根因。较早的一轮 Windows 出现过与公开名称服务一致的访问迹象，仅见原公开夹具代码，无付费、文档写入或仍存相关进程的证据，精确调用量无法确认；该轮不用于验收。以实际 socket 限制验证本机回环可用、公网 DNS 和直连被拒，再执行 `61192c4` Windows 583 项、Ubuntu 581 项，正式套件均无额外出站，AT-11/12 通过。同一提交已进入[独立托管候选](https://github.com/zhengcb81/StockInfoDownloader/pull/3)和独审。原作业回执、费用未知与同一作业的零重发均保留。本仓 PWF 证据独立提交 `d4b8d59`。独审另复现凭据形状的原编号会被每次替换成不同 UUID，以及可选实现指纹失效阻断四入口。返修 `038b4e0` 的五个原红例和定向 6 项通过，已更新原候选，等待独审和托管双平台。

### Phase 2 Step 0 入口与失败盘点

入口盘点以 Phase 1 的已发布运行源码为起点。以下保留原始观察，供实现、定向复验与独审核对。

P0-07 的 T3 正式接线与离线工程回执分开核销。FF 负责专用配置，按同一工作区协议调用已发布的 CWP 解释器，只显式设置本仓和 CWP 已登记的位置。部署绑定通过公开 open/close 验证，查询原任务时使用 `get`，二次关闭确认零新工作区、零下载、零新费用。当前没有已启用的 FF 确切配置，已有零派发组合证据留用。正式 CWP 绑定不能靠源目录注入 `PYTHONPATH`，供给方须能在受控部署环境直接导入。历史 RF 周跑的 `owner_receipt_missing` 继续按原作业保留。新正式 FF 收据若将来产生，有自己的作业号，不能用离线夹具代填，也不把读证变成 `run-live`。

| 所属模块 | 已定位的入口与写入边界 | 第一批真实回归 |
| --- | --- | --- |
| FF | `scripts/ff_job_store.py:348` 作业事件绕过 `ff_runtime_log.py:98` 的跨进程轮转锁。两条落盘路径均失败时缺告警。Scheduled Windows 的规范化和部分参数错误发生在记录器外。真实 FF 回执 CLI 同为退出 2、机器 stdout 为空，未知参数会按原作业记录 argument_error，解析完才发现非法引用则零落盘。未接外部服务。 | 两个真实子进程向同一隔离作业记录并冷读，逐条验证原作业号。让日志及旁路均不可写，保持原 JSON 与退出码，留下安全警告。 |
| IR | `tools/feedback_owner.py:261` 的解析和 `tools/install_reporting_tools.py:45` 缺启动记录。`tools/native_feedback.py:221`、`:253` 没有同一跨进程锁，后者绕过已选日志目标。 | 从现有真实 HTTP 200 断体用例接通发布端，验证一次请求、折行凭据与 URL 用户信息脱敏、完整尾栈。两个原生进程争同一轮转文件。 |
| MC | `feedback_owner.py:319` 缺解析与冷读日志。库调用在没有 CLI handler 时直接丢事件。`transcribe.py:126` 将通用诊断送 stdout，显式配置出错文案仍固定为 config.json。 | owner 非法 stdin、阻塞双根及两个并行库调用绑定不同作业。实做 Windows 不允许删除旧日志的轮转降级，保证原回执输出和媒体账不变。 |
| IQS | `process_logs.redacted_output_lines` 实证漏了折行 Bearer / Basic、ghp_、tvly- 和 AIza。`open_dashboard` 很早的参数或配置错误发生在持久日志初始化前。 | 让真实无窗入口产生上述合成值并触发原失败，按同一身份从文件和 F4 冷读。验证配置失败时原退出码、无新增派发和日志尾栈。 |

各仓由组合根在参数解析前绑定本仓调用上下文，持久化运行轨迹和错误，沿用原业务账与原外付记录。序列化脱敏后在同一文件锁内轮转与写入。普通诊断保留在诊断通道，现有机器 stdout/stderr 不追加散文。F4 继续读取本仓公开接口。纯值计算沿用调用方上下文，无需新日志入口或许可。

Step 0 入口盘点从实际发布的安装声明、CLI 分派、HTTP 路由和调度入口求并集，再区分正式入口、兼容别名和仅测试工具。FF 当前发布树可见七个脚本入口（常规采集、财务报表、作业、反馈、定时刷新、Windows 定时、T3 回执），各入口还要核对解析后子命令是否共用调用上下文。CWP 当前 `pyproject.toml` 声明十一条控制台脚本，包内还有独立公开模块、Worker、计划任务及 F4 入口。逐条核对实际绑定与最早失败点后冻结清单，避免把同一函数的别名重复当入口覆盖，或把没有 `__main__` 的正式宿主漏掉。Audit 安装层实际有十五个按文件调用的正式 CLI 候选，待与技能和任务配置逐条匹配。已完成 CWP、FF、ET、SID 的发布树入口盘点，后续在各自实施记录引用具体入口和用例。其它仓继续逐仓核对。

- CWP `f334cf33` 的 32 个可执行模块和其他实际宿主见下方 P2-01 入口盘点。先补外层组合启动、原异常链和三表退出 0 的成员失败。Windows F4 定时任务用 `pythonw`，当前没有明确的诊断目的地。测试保留原文流、浏览和叙述的机器 stdout 或 stderr 字节。
- FF `c72c3a1` 的 7 个入口有独立直接作业、异步作业、定时槽和 T3 收据。冷读遇到损坏不能当正常缺失。4 个解析后拒绝接回同一个调用边界。原作业日志与原反馈身份保留，复用所属锁和轮转；冷读、刷新和控制错误用本地诊断，不自触发新的 F4 事项。
- ET `b0d8394e` 的 6 个主要入口加反馈和 retrieval worker。复用 `runtime_scope`、`runtime_logging` 与 `retrieval_diagnostics`，覆盖配置前失败、本机 Reader HTTP、两进程轮转和双写失败。保持原动作默认无翻译、冷读只读及既有机器输出。
- SID `33377928` 的普通下载与独立无浏览器执行器、反馈与投递是不同适配面。收敛到已有作业步骤、文件锁和诊断作用域，区分发前拒绝、身份、文档下载及已派发后状态未知，保留原 SHA、预算与错误码。错误 JSON、原生 stderr、失败下载日志都须走相同脱敏边界。
- RF `d147758b` 的 20 个 `scripts/` 可执行文件包含废弃过渡入口与探针，4 个主要回调已有失败记录。定时日跑、周跑、发布、报表、三表和 F4 逐类核对。保留原 ledger 和费用未知，优先补失败记录与部分落盘后的冷读，无需多一套发布许可。
- Audit `e0e2b0f` 的安装树有 15 个可执行脚本。角色作业、进度协调、F4 重放分别受各自原记录约束，派工和定时由外部宿主负责。统一参数解析与异常脱敏，轮转降级和失效 outbox 可诊断，维持 CLI JSON/JSONL。
- StockWiki `6cd6d7e` 的统一应用 CLI、Dashboard owner 路由、本地 HTTP 和周调度归属分别确认。保留既有限额 16 MiB 及真实错误区分。调度恢复判断要依据原子进程是否可能派发，不能仅按经过时间把费用未知作业重排。
- Dashboard `d0f5f13` 的公开 HTTP、所有者进程适配、浏览器、启动脚本及 F4 冷读各自确认。前端只有冷读能返回作者的诊断时才展示可查引用。中途截断的原文流从第一次进程调用持久化结果，保留原五字段公开错误与当前端口。启动参数和运行态配置的错误从实际 Windows 启动入口记起，测例只用隔离端口。
- StockQA `75da3590` 有 15 个业务进程入口。4 个主入口为 `main.py`、`main_with_llm.py`、`src.runners.{basic_runner,llm_runner}`。另外 11 个为 `src.utils.quick_scan_` 前缀下的 `continuation_bank_cli`、`delivery_control_cli`、`delivery_scope_cli`、`execution_inspect_cli`、`model_policy_cli`、`refresh_admission_cli`、`refresh_inspect_cli`、`registered_permissions_cli`、`work_decision_apply_cli`、`work_decision_inspect_cli` 和 `feedback_owner`。仅 `main_with_llm` 和 `llm_runner` 当前完整记录生命周期。F4 五种动作使用同一正式宿主代码 `86f633d8`，该文件字节与 `75da3590` 相同，解决缺口后再按发布步骤推进实际宿主。当前代码未发现 StockQA 自有 HTTP 服务或任务调度。CLI 和真实进程回传保留诊断尾栈与既有机器协议，复用实际轮转锁，按原账判断费用未知而不重新派发。
- IR `208d6a1b` 的单公司、分批与快筛脚本已有普通入口包装，分层核对报告读写、LLM 调用和 F4 owner 冷读。统一脱敏日志可以替换直接写文件的旁路。真实发出请求后的读取超时保留未知费用，不得按未开始处理。保留真实请求前可重试的分支，分别使用回环确认调用次数与旧结果来源。
- MeetingConverter `6955b49a` 覆盖转写、公司工具、引擎对照和 F4 owner，另有库模式。实际两个同进程调用同时进入诊断作用域时，两份日志各收到两次的同一组阶段，证实共享 logger handler 将另一调用写进本作业。改为按调用持有归属与输出，复用既有记录器和原费用。补临时目录的两个调用并发及两个独立进程争同轮转文件。

### P2-01 · CWP 入口盘点（发布源码 `f334cf33`）

| 实际入口 | 调用归属及最早失败点 |
|---|---|
| 安装声明中的 11 个控制台入口 | `source_contract.cli` 以及 `source_catalog.{announcement_cli,cli,source_reader_cli,source_query_cli,company_source_index_cli,source_export_v2_cli,identity_cli,transcript_import_cli}`、`automation.{narrative_transport_cli,narrative_batch_cli}`。均已有外层作用域。具体检查参数错误、适配器调用和已捕获异常的结案分支，重点保留 source-export、identity、transcript-import 转换前的类型和尾栈。 |
| 其他 15 个独立模块 | `automation.cli`、`runtime_trace`、`source_catalog.{dayu_sdk_cli,financial_statements.cli,local_prepare_cli,official_source_cli,processed_document_cli,public_canonical_browser_cli,public_legacy_source_link_cli,public_document_browser_cli,public_legacy_source_recovery_cli,public_source_citation_cli,public_source_readiness_cli,source_stream_cli,t3_workspace_cli}`。AUTO 现只在 plan 和 feedback-flush 内侧设作用域，status、doctor 及外层解析未覆盖。T3 工作区请求和绑定校验缺外层作用域。三表批次可能以退出 0 返回部分成员失败。trace 健康冷读保持只读，读取失败从本仓诊断恢复。 |
| 3 个兼容路径 | `source_contract.announcement_cli`、`source_catalog.narrative_transport_cli` 进入已安装入口。`source_catalog.incremental_cli` 和 catalog 的定时读命令均进入 `scheduled_reading.main`，在该组合根记录加载与解析失败，避免别名改变原作业号。 |
| 运维与子进程 | `source_catalog.{artifact_backfill,backfill_v2}` 直接调用时需要记录其配置及执行失败。`source_catalog._paragraph_worker` 由 PDF 增强父进程拉起，保留原子进程退出/协议/失败原因。AUTO Worker 的失败由原 attempt、冻结观察和 outbox 归属。 |
| F4 宿主与定时任务 | `tools.feedback_loop.{__main__,local_host,intake,hook,codex_cli,_background}`。按公开进程命令、原作业冷读和内部拉起区分。`local_host recover --save-result` 的 Windows 任务直接用 `pythonw`，现有换用 stderr 文本记录的包装依赖 `CWP_F4_ERROR_LOG`，而该任务未配置。用本仓状态路径记录已知的启动及入账错误。F4 自身故障可冷读，避免写进需要自己处理的观察队列。 |

基线原生探针在隔离目录直接调用 `python -m company_wiki.source_catalog.t3_workspace_cli`，以合成错误 schema 走真实 stdin。返回原协议 JSON、`invalid_request`、退出码 2，stderr 为空，原 run `s6-t3-malformed-fixture` 无日志。候选必须保留协议并新增同一 run/attempt 可冷读的原错误原因。

先通过真实进程锁定三类行为。第一类覆盖解析及已归类的运行失败，核对 UTF-8 事件、原因、调用位置和折行凭据脱敏。第二类覆盖一个日志目录失效、有其他归属路径时转写，以及所有落盘目的地不可写时的原退出码与合适诊断通道。第三类验证并发调用日志归属、原生跨进程轮转和 Windows 文件被读者持有时仍落盘。每条业务路径继续由所属协议决定是否拒绝，诊断不可用不改变业务结果。

独审设计确认。运行事件和 F4 观察沿用已有两种用途及各自存储，复用同一原生写入机制。日志写入先尝试本次调用显式指定的目的地，再尝试本仓持久路径。失败提示聚合到整个调用，一个可恢复目标成功便无需提示，全部失败时最多一条脱敏人读警告。已经用 stderr 传 JSON 的路径保持协议原样，使用既有相关号或宿主诊断。无存活诊断通道时如实保留降级状态。进程内日志筛选按运行上下文，跨进程锁只包写入和轮转。轮转先尝试原子替换，不因旧文件被读者持有而先删上一份备份。可追加时保住本次事件，实际无法保持目标时才走现有诊断回退。健康冷读无写入，F4 宿主自己的错误只写本地诊断，不进入自己的待处理队列。主动恢复使用隔离空宿主测试，通过原入口核对原回执与零派发。

### 首批迁移复验

- **CWP P2-01 精确独审发现启动缺口。** [隔离候选 `9a3d4ea`](https://github.com/zhengcb81/company-wiki/pull/3) 的正常 pre-push 23 项及独立定向 12 项通过。独审另用实际无窗子进程运行一个含合成凭据的 `sitecustomize`，发现项目接管 stderr 之前的启动异常会写入原始启动文件。候选暂不并线。正在同仓收敛解释器启动与诊断流的所有权，回归须保留真实 site hook、父请求及时回告、子进程原退出及一份脱敏诊断。
- **CWP 后台与旧记录验收候选。** 启动修复 `d91420e` 用真实 Windows 执行 site hook，在正常退出和强停两路保留诊断，原生定向 15 项通过。首次入账旧观察的实际 RPC 原来会将原编号复制到新 SQLite 行。修复后保留外部原请求摘要和原有行，新写入本仓用一份安全身份，按原号和安全号都返回同一结果，Windows 定向 8 项通过。合并候选 `82663d2afdd4432469971754712924be23060c21` 进入同版组合与独审，未发布。
- **CWP 旧账簿双向复验。** `82663d2` 的独审核对真实 site hook、异常退出限时回告、启动脱敏及并发只唤醒一次，发现已入账的旧行按安全号查找仍会漏。统一在本仓持久化入口查回原行，旧记录不迁移，精确候选 `5f5e883b71c3400827a32628c4aeb6807fc000ef` 已推审核分支。Windows 定向 14 项通过，同场复验两项之前超时的 AUTO 强停，原断言和限时保留。以已发布 `f334cf33` 的公开 RPC 实际入账，新版两种号查询和提交始终只保留一条记录，旧 SQLite 文件、原请求摘要全部不变。原主目录另有并行三表 provider 实现，唯一源码重叠是 `financial_statements/cli.py`，发布时保留该工区代码，不将其带入 S6。
- **CWP↔FF 旧记录组合。** FF 用 `c72c3a1` 真实强停样本保留旧启动包，候选仅出一份脱敏终态。CWP 本仓先用公开 RPC 复现旧号和脱敏号无法关联，也复现只读计划回显旧号。隔离提交 `c7a94ef2c3bd6826dca3b5b0fb68cca125873be1` 按原作业、期次、证据与同一规范化坐标匹配，保留台账键和原字节，Windows 原生组合 104 项通过、2 项按原条件跳过。隔离公开 F4 plan、RPC 到 FF reconcile 实际用同一原作业按旧号和安全号都返回未知成本，十个历史文件逐字节不变，原合成派发一次、本次零新增。

- **ET P2-03 已发布。** 独审在 `8001a415` 用真实日志复现并关闭四项阻断，核对 Windows 锁定活动日志和两代文件时旧记录完整，临时归档可冷读一次。历史原号和脱敏别名读回同一记录，折行权限值不外露，缩写用法输出仍为原机器 JSON。[`8001a415` 托管 Windows、Ubuntu 和覆盖聚合](https://github.com/zhengcb81/earnings-transcripts/actions/runs/46123252666)均通过。本地与远端 `main` 已快进，原主目录的并行 PWF 与暂存字节校验一致。
- **CWP P2-01 历史迁移完成原生复验。** Phase 1 已发布源码 `f334cf33` 的实际身份 CLI 在空快照夹具生成一次原生失败。候选版按原号、脱敏号两次冷读，三条事件和原拒绝一致，七个历史文件读取前后字节不变，未刷新快照。Windows 另有 41 项历史冷读与 Worker 回归全通过。当前在完成 detached 宿主的真实双写失败验证。

- **CWP P2-01**　较早一组覆盖日志全失但已有 F4 回执的告警、坏派生记录的原异常链、恢复和调度。原生 Windows 129 项收集，127 项通过，两项按原条件跳过。随后实际组合复现了直接继承 stderr 会让后台 worker 持有上游 RPC 管道，原请求需等子任务结束。改用本仓诊断文件和隔离的启动错误通道，原作业仍立即回告。新一组原生 Windows 107 项通过、2 项原条件跳过，覆盖真实断轮转、后台启动、控制回告、全日志落点失效及严格 AT-11，等待整仓候选的独审和精确 CI。
- **FF P2-02**　`127ae2e` 精确双平台与覆盖聚合全过，独审进一步复现旧终态缺少可选明细时重复发送，以及强停后旧启动无法和安全终态匹配。新候选 `189032ceb95c022cc121d599404bb842c94ddd52` 在原事件定位可选明细，保留不可用但已存在的字节，无第二终态。真实旧启动包保留，安全终态沿同一作业、尝试和证据。本机 Windows 52 项通过、1 项按原条件跳过，WSL 组合 33 项通过、1 项 Windows 专属跳过。已更新审核分支等待独审和精确双平台。[前候选 CI](https://github.com/zhengcb81/filing-fetch/actions/runs/46124151249) · [最新候选](https://github.com/zhengcb81/filing-fetch/pull/3)
- **FF 一次独审补验。** `189032c` 的四项原缺口通过。独审在实际旧工单的副本上复现三个被误当成已发送的结果，分别缺少业务终态、证据错配及重复 JSON 键。FF 在本仓统一已投递终态的识别与恢复，保留有效的旧包，也允许正常的可选明细损坏继续读取。
- **ET P2-03 原生补充证据**　发布版 `8001a41528768d32cb61f17a36e27b41b1b0bea0` 的原生 Windows 精确 8 项及聚焦组合 66 项通过，Ubuntu 精确 53 项通过，AT-11 零项。
- **SID P2-04 已发布。** 原生 Windows 先复现四项折行 Authorization 泄露。源码 `142306d` 的真实入口聚焦 42 项及独审通过，保留下一条诊断、机器协议和旧作业，二次冷读无出站。文档交接头 [`65f5870` 精确双平台全量 CI](https://github.com/zhengcb81/StockInfoDownloader/actions/runs/46124151216) 通过。已快进本地和远端 `v2-clean-rewrite`，原 PWF 与其他工作区保留。
- **RF P2-05**　从发布基线 `d147758b` 原生复现 31 个入口与日志断点。候选 `2c1e71132cd654f71637e8ba96d1cd72cc72ef7d` 的 Windows 精确 44 项通过，覆盖真实强停和原作业冷读。同一来源错误由 FF 适配边界保留异常，由 RF 来源工作步骤统一发布。候选已推审核分支，等待同版双平台和独审。原 SYSTEM 作业与在途 RF 主目录继续各自的版本。[RF 审核分支](https://github.com/zhengcb81/revenue-forecast/pull/2)
- **RF 一次独审补验。** 原生 Ubuntu 精确 38 项通过，Windows 精确 44 项通过。独审实际用基线 CLI 写旧待投递队列，候选补送会将旧凭据形状值重新写入 JSONL。另在真实 owner 和普通错误入口重现日志断尾把下一条记录吞进残行。本仓修复历史投递与新投递的同一保存边界，并在已有并发锁下保住旧尾和新事件。
- **RF 双平台托管诊断。** 旧候选的完整 CI 两侧复现相同六项失败。E2/E4 在隔离实际入口缺 RF 诊断依赖闭包，复杂度有效检查另指出五处新增职责堆叠。修复同一个安装装配边界并按职责拆分，保留原复杂度基线，复测实际 E2/E4 和两项历史故障。[双平台精确记录](https://github.com/zhengcb81/revenue-forecast/actions/runs/46125931043)
- **Audit P2-06**　独立工区 `C:/Temp/s6a/aud2` 从本地实际发布头 `9a6d4a8f` 开工。该提交相对于发布源码 `e0e2b0f` 仅改 PWF。原生 Windows 确认 18 项真实反例，覆盖 15 个入口的启动证据缺失、旧队列补送或冷读明文、真实 reconcile 追加断尾后无法冷读。主目录和全局技能保留。
- **RF 修复候选。** `49244a1b928566c64f7d9ef69b51fb6fee243132` 已更新独立审核分支。真实旧版在两种队列目的地的正常新发、发送后未确认、目标受阻六种场景通过，变更保留原冻队列字节和已写正式包。本仓收敛五处职责后恢复原复杂度检查，隔离 E2 和 AT-11 已通过，继续原生 E4、独审和同版托管全量。
- **已发布版本复验**　ET 和 SID 两仓的实际发布分支 CI 均通过。[ET main](https://github.com/zhengcb81/earnings-transcripts/actions/runs/46123696284) · [SID v2-clean-rewrite](https://github.com/zhengcb81/StockInfoDownloader/actions/runs/46124589985)

### P2-02 · FF 入口盘点（发布源码 `c72c3a1`）

| 实际入口 | 归属、可复现缺口与协议条件 |
|---|---|
| `fetch_filing` | stdin / 文件直读用 `DirectRun` 记录，旧 v1 开关和 v2 分派意图保留。输入解析及事件初始化有漏记录，处理前失败应按原作业标注且不启动采集。 |
| `fetch_statements` | 独立三表请求和能力，使用原 `DirectRun`，审查异常正文是否经脱敏。机器回执保留已有 JSON 字段和生产者退出码，原始数据已发而终态未知时不重试。 |
| `ff_job` | `submit/run/get_status/allowed_actions/act/list_jobs`。记录原挑选和派发点，取消与对账不是新派发。当前 `JobStore.append_log` 缺进程锁及轮转，原作业交易锁不承担日志写入相互等待。 |
| `ff_job_feedback` | `get-diagnostic/get-statement-run/get-direct-run/reoffer-job/flush-observations/report/get-report/triage/get-triage/reconcile`。四处解析后早退实测漏记。原生拒绝及机器协议延续；缺失与不可读分别记录，F4 自身故障不进自循环。 |
| `ff_scheduled_refresh` | `status/configure/runs/tick`。状态和历史只读。实际 tick 从已登记到期槽出发，保留既有 `already_running`、未部署及原任务记录。 |
| `ff_scheduled_windows` | `preview/install/remove/run`。真实受管脚本经 `pythonw` 拉起有时限的 `ff_scheduled_refresh tick`。保留无窗、原超时码 124 与进程清理，测试不安装或重启生产 Windows 任务。 |
| `ff_t3_receipt` | `get --run-id/--latest` 仅读已存在收据，`run-live` 才创建新作业。诊断失效的冷读无需重新测试 T3 或覆盖旧收据。 |

使用现有无窗子进程测试，通过合成 stdin 的原始失败与四个已解析参数拒绝比对真实退出码及线协议。对两个写入根使用占位文件稳定模拟不可写，验证一条安全诊断、无新业务状态及原结果。独立运行两个子进程并发写日志与原侧车，另验 Windows 读者占用日志时的追加。已有孤儿作业恢复证据可引用，改动行为的路径须同版复验。

## Session: 2026-11-27

### 前置审查与规划（首批实施前的历史记录）
- **Status:** complete
- **Started:** 2026-11-27 19:43 UTC
- **Completed:** 2026-11-27 20:06 UTC
- **Actions taken:**
  - 读取 `planning-with-files` 规范及项目既有总控 PWF（`PLANNING_STATUS.md`、`README.md`、`du11-source-closure-2026-10-18/CURRENT_STATUS.md`、`HANDOFF.md`、`task_plan.md`、`module-boundaries-2026-11-11/*`、`feedback-loop-2026-11-17/*`），厘清 12 个自有模块职责、历史 S1–S5 演进及最新 2026-11-27 无窗/恢复基线。
  - 核对全部 12 个仓库的本地分支、远端分支与实际运行 worktree，定位并校正了 RF（`.worktrees/f4rd@782cfd9a`）、IQS（`.planning/wi26@3094c5f7`）、Dashboard（`release-de59feed@de59feed`）、StockQA（`.worktrees/f4-runtime@86f633d8`）、IR（`.worktrees/f4-runtime@77f3c7dd5`）的真实最新代码检出。
  - 运行全量只读 Python AST/正则/Git/测试扫描脚本（覆盖 2,039 个生产 Python 文件、524,419 LOC、约 20,000+ 条测试函数），量化统计全部 12 模块的 SCC 运行时环、延迟导入、私有导入/属性/反射、`sqlite3.connect`、`sys.path`/`sys.modules`、硬编码路径/URL/模型/端口、日志覆盖、无日志 `from None`、静默吞错、最近修复提交及测试结构。
  - 并行派发四路只读深度架构与质量审查员（Cluster A: CWP/FF/ET；Cluster B: SID/RF/Audit；Cluster C: StockWiki/IQS/Dashboard；Cluster D: StockQA/IR/MC），逐文件核查源码与测试，沉淀精确 `file:line` 证据与历史缺陷回归对照表。
  - 直接只读核验 IQS `quality.yml`、Dashboard `feedback-contracts.yml`、IR `owner-contracts.yml`、RF `origin/main:quality.yml`、StockQA `origin/master:ci.yml` 及 `scripts/checks.py`，消除隐藏目录与稀疏工作树盲区。
  - 将完整审查发现与 6 阶段实施方案（Phase 0–Phase 5）写入本 PWF 包，并同步在父级总控入口登记链接（`PLAN_ONLY`，未修改任何生产代码、测试或配置）。
- **Files created/modified:**
  - `docs/plans/ecosystem-quality-audit-2026-11-27/findings.md` (created — 全 12 模块定量总表、5 大系统性根因、9 类伪解耦技巧清单与逐仓 `file:line` 详录)
  - `docs/plans/ecosystem-quality-audit-2026-11-27/anti-trick-governance.md` (created — 四层反偷懒/反伪解耦治理机制：10 类技巧黑名单 AP-01..10、12 项静态 AST/Meta 门禁 AT-01..12、4 项运行时行为证明 B-01..04、对抗式独立审查与 3-Strike 熔断协议)
  - `docs/plans/ecosystem-quality-audit-2026-11-27/module-blueprints.md` (created — 全 12 模块逐仓目标包树、单向 DAG、公开 `Protocol`、日志接线、硬编码清退与七维 E2E 施工蓝图)
  - `docs/plans/ecosystem-quality-audit-2026-11-27/task_plan.md` (updated v2 — 纳入 P1-00 防偷懒门禁前置落地、单卡强制 6 步闭环流水线、全局依赖图与全部 Phase 0–5 精细施工卡)
  - `docs/plans/ecosystem-quality-audit-2026-11-27/progress.md` (updated — 审查与计划深化日志)
  - `docs/plans/du11-source-closure-2026-10-18/CURRENT_STATUS.md` & `CURRENT_STATUS.json` & `HANDOFF.md` (updated — 正式将本计划登记为主线 `S6` / `ecosystem-quality-audit-2026-11-27`，排在 `feedback-loop-2026-11-17` S5-10/F4 收尾线之后、W12 业务摘要接续之前，状态保持 `PLAN_ONLY_QUEUED_AWAITING_USER_START`)
  - `docs/plans/feedback-loop-2026-11-17/task_plan.md` & `docs/plans/module-boundaries-2026-11-11/task_plan.md` (updated — 增补主线直接后续交接指向 `ecosystem-quality-audit-2026-11-27`)

## Test Results

| Test | Input | Expected | Actual | Status |
|---|---|---|---|---|
| 只读定量扫描 (`audit_12_modules.py` + `summarize_audit.py`) | 12 仓最新正式代码树 | 全部 12 仓 AST/硬编码/日志/Git/测试完整产出 | 12/12 仓成功扫描，0 源码改动，产出 `audit_12_modules_result.json` | PASS |
| 四路并行深度源码审查 | 12 仓真实源码与测试文件 | 4 维度精确 `file:line` 证据 + 历史缺陷矩阵 | 4/4 路完成并交叉验证 5 仓 `.github/workflows/*.yml` | PASS |
| 生产代码与配置零修改核对 | `git status --short --untracked-files=no` | 零新增生产代码或生产配置变动 | 仅新增规划文档，生产源码与 `config/source_catalog.yaml` 零修改 | PASS |

## Error Log

| Timestamp | Error | Attempt | Resolution |
|---|---|---|---|
| 2026-11-27 19:44 | PowerShell 递归扫描 `.venv`/`.planning` 耗时过长 | 1 | 取消任务，改用跳过非源码目录的定向查询。 |
| 2026-11-27 19:48 | 临时脚本 `audit_12_modules.py` 局部变量 `full` 未初始化 | 1 | 初始化 `full = ""` 并优化 `ExceptHandler` 遍历，全 12 仓顺利完成。 |
| 2026-11-27 19:52 | 稀疏工作树（RF/StockQA）无 `tests/`/`.github/` 且 `skills/` 过滤导致 Audit 统计偏低 | 1 | 用 `summarize_audit.py` 放开 Audit `skills/` 并通过 `git ls-tree`/`git show` 读取远端完整测试与 CI。 |
| 2026-11-27 20:02 | 子代理未列出隐藏目录 `.github/workflows`（IQS/Dashboard/IR） | 1 | 直接 `read_file` 读取 3 仓 workflow 文件核正，避免误报“零 CI”。 |

## 5-Question Reboot Check

| Question | Answer |
|---|---|
| Where am I? | Phase 3 整卡完成 7/12，剩余五条并行推进。 |
| Where am I going? | 各仓完成 Phase 3 的边界和安装验收，再进入 Phase 4、Phase 5 与正式组合验收。 |
| What's the goal? | 让全部 12 个模块达到真正架构级松耦合与封装、无硬编码高质量代码、全入口可追溯日志+历史错误回归锁定、以及高置信度跨平台端到端测试覆盖。 |
| What have I learned? | 详见 [findings.md](findings.md)：12 仓存在 11 项实时 P0 级隐患（含 Audit/ET 实时 `NameError`、IR 推荐依据静默丢数据、StockWiki 未转义 SQLite URI、IQS 80ms 锁困死等）、9 类“小技巧伪解耦”、系统性日志/stderr/stdout 缺口及 9–10 仓 CI 樱桃采摘/零 Windows CI 盲区。 |
| What have I done? | 完成基线审查；实施、接收与发布状态分别记录在后续条目。 |

## 2026-11-27 21:02 UTC — 配额中断（BLOCKED: 外部配额，非技术问题）
- Wave 1/2 共 12 个 card-implementer 因 RESOURCE_EXHAUSTED (HTTP 429, Individual quota) 全部中止；约 3h41m 后重置（约 2026-11-28 00:43 UTC）。
- 中断时 C:\Temp\s6\* 的 13 个 worktree 均无任何提交（HEAD 仍为基线 SHA），仅 mc 有 1 个未提交改动；无半成品落入主 checkout，生产配置/主 checkout 未被触碰。
- 切换模型后 send_message 续跑 P1-00 仍返回 429，确认为账号级配额。
- 恢复动作：配额重置后重新派发 P1-00 与 P0-01..P0-11（先核对各 worktree git status，mc 的未提交改动需先审视），随后按 anti-trick-governance 流程独立对抗审查。


## 2026-11-27 21:04 UTC — 换模型后重新派发
- 旧实现者会话固定在原模型上，续跑仍 429；新建的 card-implementer（继承新模型）正常运行。已为 P1-00、P0-01..P0-11 共 12 张卡重新派发全新实现者（worktree 与基线 SHA 不变，均无历史提交）。
- 原派发记录。当前按候选到达顺序接收，见下方首批交接台账。

## 首批交接台账

2026-11-27 22:36 UTC。总控只读核对 13 个工区的 HEAD、状态及发布引用。首批 12 张卡均沿用原指派，未见高于下表基线的候选提交。Audit 有两处在编，其余工区当时干净。下表是已观察到的交接状态，不能用于推断作者进程是否在线。收到候选后在对应行登记候选 SHA、关键用例、独审和集成版本，复用 owner 原记录。

| 卡 | 工区（位于 `C:/Temp/s6/`） | 派工基线 | 总控接收状态 |
|---|---|---|---|
| P0-01 Audit | audit | `9e9e980` | 等候候选；实现与测试有未提交改动 |
| P0-02 ET | et | `672ed10` | 首页故障已隔离复现，等候修复与进程回收证据 |
| P0-03 IR | ir | `77f3c7d` | 等候候选 |
| P0-04 StockWiki | stockwiki | `0fbaf7c` | 等候候选 |
| P0-05 IQS | iqs | `3094c5f` | 等候候选，保留原运行工区 |
| P0-06 CWP | cwp-p0 | `35b8b250d` | 等候候选，只接收 CWP 适配器、CLI 和定向用例 |
| P0-07 FF | ff | `4dd4e13` | 等候候选 |
| P0-08 SID | sid | `5c65605` | 等候候选 |
| P0-09 RF | rf | `782cfd9a` | 等候候选，以已验 SYSTEM 版本为运行基线 |
| P0-10 MC | mc | `7b83fe6` | 等候候选 |
| P0-11 Dashboard | dash | `de59fee` | 等候候选；集成时核验后续发布改动，见下 |
| P1-00 工具 | cwp | `35b8b250d` | 等候工具和正反例，自身可单独验收 |

`stockqa@86f633d` 是第 13 个预留工区，当前批次未派该卡。P0-12 的首轮只读清点发现 12 仓共登记 188 个 Git 工区，IQS 有 1 个被 Git 标记为 prunable；IQS 唯一标为 prunable 的记录属于 Dashboard 的独立施工项目，实际叶目录和上层工区仍存在。目前保留，等该 owner 确认有效入口与独有产物。总控已回收本轮两个用于发布的空临时工区。

**发布目标复核。** 独立核验发现，9 张卡与本地已有发布引用同版。CWP 两张卡的基线到总控 `e90a16c59` 只有两个 F4 文档提交。Dashboard 的 48766 部署记录（Dashboard 本仓 `.runtime/dashboard-m7-666e242/live-release.json`） 记载 20:20 UTC 已发布 `666e2426`，相对施工基线多 5 个提交。本地 main 与已知 origin/main 分别另有 6 和 8 个提交。在候选到达时刷新发布头，只合并故障修复，验证 `backend/dashboard/main.py` 与 `adapters/factory.py` 仍把 `rf_verified_scope_root` 传给 RF，保留已发布的作业分页。组合验收使用隔离目录与随机本地端口。

**ET 首页基线实测。** 总控从 Git 对象 `672ed1012e27685b58e501377f2548a859ff20da` 读取 reader、真实模板及其依赖，在临时目录放入空公司表与本地配置。用真实 `ReaderHandler` 监听 `127.0.0.1:0`。先 GET `/api/data` 返回 200 和空数据，再 GET `/`，客户端收到 `RemoteDisconnected`，服务端是 `NameError: _TEMPLATE_FILE`。临时目录已回收。此记录可直接作为 P0-02 的 RED；候选需让同一配置下首页返回 200，并保留其余卡内用例。

### 标准化与回放共用解析器

- 新生产图测试确实复现旧门面与 replay 的双向依赖。格式分派和公开标准化入口移入同包所有者，回放只调用同一处已验证来源的包内解析。独审核对 HTML、DOCX、PPTX 与 OCR 版本和定位字段，要求保留内部解析为私有入口，已落实。最初广组 341 项通过，架构回归发现门面剩一处包自引用并已移除。最终私有接口的实际图、原文回放和 OCR 组 37 项，原 32 段官方来源一次解析和防绕行 3 项均通过。阶段仍需同版 CI 和并线。