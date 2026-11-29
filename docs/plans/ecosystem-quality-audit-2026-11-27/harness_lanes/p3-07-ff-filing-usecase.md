# P3-07A · filing-fetch 财报查找与缺失处理分层

把 `scripts/fetch_filing.py` 的来源查询、解释回复和执行决策拆开，保留已发布命令和 v2 中的作业与电话会组合。这个范围与各市场三表补数分开交付。
## 开工入口

| 项目 | 值 |
|---|---|
| 本仓 | `C:/Users/郑曾波/Projects/filing-fetch` |
| 唯一写入工区 | `C:/Temp/s6a/ff37` |
| 候选分支 | `codex/s6-p3-07-filing-usecase` |
| 核对的发布基线 | `origin/main` · `a2c2fc5cb70d40f95cbd563f57efe74521d6bf50` |
| 本仓 PWF | `docs/plans/s6-p3-07-filing-usecase/` |
| 验收 owner | 本卡施工者实现，独立 agent 复审，S6 总控协调正式并线 |

第一步在指定工区核对 `git rev-parse HEAD`、分支和干净状态。若发布线已前进，先比较新提交的路径和公开合同。能无冲突更新时从新基线接续，记录旧、新 SHA，已验且同源码的证据继续使用。实质重叠的那一项退出本卡写入范围，将准确路径和版本报总控，其余可独立范围继续做。按本仓 PWF 路径创建计划、发现、进度文件，使用 `PLAN_ID=s6-p3-07-filing-usecase` 和 `PWF_PLAN_ROOT=docs/plans`。本卡和本仓 `AGENTS.md` 是施工入口。

用该工作区独立的临时根和本机回环样本。正式端口、定时任务、全局技能、真实原件和业务数据保持原位。Windows 的脚本、Git、Python 或 Node 启动沿用已验证的无窗方式。一切验证中的外部供应商请求及费用均为零。

## 写入范围

- `scripts/fetch_filing.py` 及本用例新增的 `src/filing_fetch/` 领域规则、用例、公开 CLI 组合、CWP 适配器。只在相关载入链需要时调整 `scripts/ff_company_wiki_connection.py` 与 `pyproject.toml` 的本用例安装声明。独立证据和 tests 归 FF。
- 保护 `scripts/fetch_statements.py`、`scripts/ff_financial_statements.py`、`tools/ff_*statements*`、`tests/financial_statements/`、有关 Dashboard 三表请求和在途手册。B34 的 `scripts/filing_contracts.py` 与 `scripts/ff_source_candidate.py` 保持公开调用，除非总控后续确认该线已收口。既有 `ff_job`、刷新、已发布 F4 路由和 ET 其他用例本卡只读消费。其余命令 PEP 621 迁移、T3 移出测试目录都留给后续 P3-07 收尾。

## 接口与施工

1. 从既有 `resolve_filing`、`complete_filing_v2`、`identify_company`、`filing_operation_deadline` 与 `main` 的真实入口捕获输入输出。用最小 Catalog 私有禁止的新进程证明旧逻辑无法无宿主导入或调用，再固定 reuse/miss/error 的公开 JSON、退出码与归因。
2. 保留 CWP 对身份、范围、原字节与 hash 的所有权。FF 用 typed CatalogPort 或同等显式能力消费发布的请求/结果，不查对方 SQLite、内部实现或部署位置。领域侧只做请求与状态解释；应用编排本地复用、明确的缺失尝试、可选电话会与错误映射；进程传输和诊断由 adapter 负责。复用现有 deadline、幂等、次数/字节预算和 per-invocation 路由。既有 Python API/旧文件 CLI 以真正转发保持，不把搬迁隐藏在动态载入。
3. 通过同一 PEP 621 package 构建实体 wheel，命令从空目录连向本机 fixture，且旧命令仍可启动。在无生产配置的新进程验证纯规则、reuse-only 零下载、明确缺失一条下载后复用、身份错期不误认、截断和超限使机器错误可解释、电话会链保持原 bounded 请求及相同原文 SHA。原作业强停后查询或 attach 使用原作业号，新增外部请求与费用为零。

## 测试

先跑 `tests/test_fetch_filing.py`，再按被影响路径跑 `tests/test_ff_job_cross_process.py`、`tests/test_p5_process_transport.py` 和现有 `tests/test_du11_transcript_reuse_e2e.py` 或等价真实 subprocess 回环。需要诊断时保存原 stderr 和 exit code，保留全部公开 wire 对照。开工基线先核对 CI 和各市场三表的现有用例；共享声明若和在途有重叠，将该声明留给后续，不改另线。
## 交付与独立复审

在候选分支正常提交。本仓 `docs/plans/s6-p3-07-filing-usecase/handoff.md` 汇总基线、验收源码 SHA 和 Git tree、实际改动路径、公开合同变化（如有）、失败复现命令、原始测试结果位置、隔离恢复和副作用计数，并列出仍属 Phase 3 的其他范围。只有计划文件后续变动时，另记文档提交。

候选冻结后请独立 agent 在该源码版本检查真实调用图、实际存储或传输所有权、旧公开入口兼容及冷读。用工区外的新进程至少复验一个正例和一个反例。列出发现、修复与复验。关键问题修完并对修复后的源码复审通过后才交接。本仓的现有回归和 CI 覆盖保持，测试修订须解释原规则怎样在新真实入口继续检验。由总控协调同版托管结果和快进发布。工区保留给验收，清理本卡创建的测试状态即可。
