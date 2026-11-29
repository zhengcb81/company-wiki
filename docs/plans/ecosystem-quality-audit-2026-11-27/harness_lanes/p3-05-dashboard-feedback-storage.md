# P3-05A · Dashboard 回告账本与复验边界

把实际动作和证据账本移到 Dashboard 自己的存储层，固定冷读和幂等。以原失败发生号验证 F4 回告，独立于当前页面和指标施工。
## 开工入口

| 项目 | 值 |
|---|---|
| 本仓 | `C:/Users/郑曾波/Projects/investment-dashboard` |
| 唯一写入工区 | `C:/Temp/s6a/dash35` |
| 候选分支 | `codex/s6-p3-05-feedback-storage` |
| 核对的发布基线 | `origin/main` · `a9a4598fc2279e3d28b7c6c14dd8e32412d99628` |
| 本仓 PWF | `docs/plans/s6-p3-05-feedback-storage/` |
| 验收 owner | 本卡施工者实现，独立 agent 复审，S6 总控协调正式并线 |

第一步在指定工区核对 `git rev-parse HEAD`、分支和干净状态。若发布线已前进，先比较新提交的路径和公开合同。能无冲突更新时从新基线接续，记录旧、新 SHA，已验且同源码的证据继续使用。实质重叠的那一项退出本卡写入范围，将准确路径和版本报总控，其余可独立范围继续做。按本仓 PWF 路径创建计划、发现、进度文件，使用 `PLAN_ID=s6-p3-05-feedback-storage` 和 `PWF_PLAN_ROOT=docs/plans`。本卡和本仓 `AGENTS.md` 是施工入口。

用该工作区独立的临时根和本机回环样本。正式端口、定时任务、全局技能、真实原件和业务数据保持原位。Windows 的脚本、Git、Python 或 Node 启动沿用已验证的无窗方式。一切验证中的外部供应商请求及费用均为零。

## 写入范围

- `scripts/feedback_owner.py` 的存储操作与应用装配，新增本仓 `backend/dashboard/storage/` 内的回告账本 owner。与账本有关的窄输入输出类型，以及 `tests/unit/m6-feedback-runtime/test_feedback_owner.py` 与本卡新增隔离测试。
- 本卡 PWF 写在指定分支。M0–M9 业务 PWF、`apps/web/`、`backend/dashboard/composition.py`、HTTP 路由、适配器、正式启动配置和 IQS 8766 不在本卡范围。回告检测本次通过公开既有 API 的独立回环替身。M7 指标覆盖、M8 页游标、F4 已发布日志入口、身份链切片保留。DashboardService 与适配器拆分继续留 P3-05 后续。

## 接口与施工

1. 通过目前 `scripts/feedback_owner.py` 命令行确定 reconcile、triage、replay、report 和已持久证据读取的输入、返回、退出码、原发生号、原 version。先用真实 SQLite 新旧账本复现冷读依赖写连接或脚本直接掌管事务的边界问题。留一条正常请求及一条同原号但材料不一致反例。
2. 让本仓存储 owner 管理 `actions`、`evidence` 的模式、只读精确查询、事务、同请求幂等记录。领域代码只拿语义方法/DTO。继续核验依据内容和原 action key 的对应关系，保持未知费用、冲突请求和原证据。(原命令及 JSON wire 保持兼容。)
3. 新建干净 Python 进程通过原 CLI 正常回告，用实际 `mode=ro` 演示坏库与旧模式行为，重复同请求验证不重复写账。用回环 HTTP 计数区分三类操作：冷读增量零、已提交同请求重试增量零、真实需要复验时仍按原协议只调用一次。回告失败的原标识、干净机器输出和诊断保持可从原号读回。发生存储中断时保留未知状态，不把它报告为已核实或静默丢失。

## 测试

运行已有 `tests/unit/m6-feedback-runtime` 的实际切片，以及本卡新增 SQLite/真实 CLI/回环测试。独审复验一个旧账本和一个新建账本，核对只读命令不建目录、请求重复不重放副作用，架构测试拒绝脚本原始 SQL 或拿连接绕过仓储。该切片无需重启正式 Dashboard。
## 交付与独立复审

在候选分支正常提交。本仓 `docs/plans/s6-p3-05-feedback-storage/handoff.md` 汇总基线、验收源码 SHA 和 Git tree、实际改动路径、公开合同变化（如有）、失败复现命令、原始测试结果位置、隔离恢复和副作用计数，并列出仍属 Phase 3 的其他范围。只有计划文件后续变动时，另记文档提交。

候选冻结后请独立 agent 在该源码版本检查真实调用图、实际存储或传输所有权、旧公开入口兼容及冷读。用工区外的新进程至少复验一个正例和一个反例。列出发现、修复与复验。关键问题修完并对修复后的源码复审通过后才交接。本仓的现有回归和 CI 覆盖保持，测试修订须解释原规则怎样在新真实入口继续检验。由总控协调同版托管结果和快进发布。工区保留给验收，清理本卡创建的测试状态即可。
