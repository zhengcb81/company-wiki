# P3-03A · StockWiki 评估注册仓储

拆开评估登记、存储和读回，继续保留历史评估及既有下游查询契约。这是 P3-03 中可从其它业务独立施工的部分。
## 开工入口

| 项目 | 值 |
|---|---|
| 本仓 | `C:/Users/郑曾波/Projects/StockWiki` |
| 唯一写入工区 | `C:/Temp/s6a/sw34` |
| 候选分支 | `codex/s6-p3-03-assessment-registry` |
| 核对的发布基线 | `本地 master（无 remote）` · `e458beaac0b039bed743f82e90e56f190e6c716c` |
| 本仓 PWF | `docs/plans/s6-p3-03-assessment-registry/` |
| 验收 owner | 本卡施工者实现，独立 agent 复审，S6 总控协调正式并线 |

第一步在指定工区核对 `git rev-parse HEAD`、分支和干净状态。若发布线已前进，先比较新提交的路径和公开合同。能无冲突更新时从新基线接续，记录旧、新 SHA，已验且同源码的证据继续使用。实质重叠的那一项退出本卡写入范围，将准确路径和版本报总控，其余可独立范围继续做。按本仓 PWF 路径创建计划、发现、进度文件，使用 `PLAN_ID=s6-p3-03-assessment-registry` 和 `PWF_PLAN_ROOT=docs/plans`。本卡和本仓 `AGENTS.md` 是施工入口。

用该工作区独立的临时根和本机回环样本。正式端口、定时任务、全局技能、真实原件和业务数据保持原位。Windows 的脚本、Git、Python 或 Node 启动沿用已验证的无窗方式。一切验证中的外部供应商请求及费用均为零。

## 写入范围

- `stockwiki/public_company_assessments.py` 的注册表连接、迁移、登记与读取职责，以及它们向新 owner 的直接委派。
- `stockwiki/storage/` 下专属评估注册仓储，可新增纯评估 contract 或投影叶节点。已发布的 `assessment_observation_queries.py` 和只读回执 owner 继续复用。
- `tests/test_public_company_assessments.py` 和新增评估仓储/隔离测试，本仓专属 PWF。如实际旧 CLI 依赖需要变更，只在新目标仓储内部解决。

并行的身份变更、挂牌、Alphabet 指标 scope、研究框架、Dashboard 身份桥和真实 workspace 专项继续由原线路负责。旧 B03 候选曾改 `public_company_assessments.py` 以及面向 Dashboard 的 CLI。开工先核对 `586b2f7` 与基线的重叠函数，只迁出底层 registry 和事务并保持公开结果，保留 B03 的读出字段及判定。评估 CLI 文件、通用架构基线、根 PWF、全仓打包、Security ID Saga 和其它存储退出项由总控另行安排。

## 接口与施工

1. 固定现有 `register_company_assessment`、`read_company_result`、`list_company_history` 以及 release/import/authority 的公开输入、状态和排序。旧版和新版 manifest 都使用实际已有 fixture。记录首轮 RED：正常查询仍须通过承载写权限的代码、同一 DB 的注册事务穿透、或真实依赖方向失败三者之一。
2. 命名仓储提供评估登记、已发布版本、权威绑定和历史查询。SQLite 的 `mode=ro` 查询视图与事务写入分别由仓储构造。应用只消费窄方法与数据值；SQL、迁移和行结构留在所属模块。保存 ID、hash、空库返回语义、故障码和底层 DatabaseError 的原号留痕。复用现有 DB 版本与事务行为。
3. 用原 CLI 正常查结果和历史，并用实际写路径登记。禁止构造 writer 的新进程必须查到同样结果；一个已有、一个无库、一个损坏库、一次触发数据库失败与同 ID 重试。对已有 v1/v2 读写 verify payload、已存在的行和数据库变更。增加反例保护架构测试可捕获循环、原始 SQL 越层和借私有入口绕行。

## 测试

运行 `tests/test_public_company_assessments.py` 和新增测试，跟踪 P3 已有 39/14 用例的适用范围。复验原 CLI `dashboard_company_assessment_cli.py` 与 `dashboard_company_assessment_operator_cli.py` 所涵盖的读写合同。使用 `tests/test_f05_module_api_boundaries.py` 验证已受影响边界。打包和其它域的整卡验收仍归 P3-03 总控收尾。
## 交付与独立复审

在候选分支正常提交。本仓 `docs/plans/s6-p3-03-assessment-registry/handoff.md` 汇总基线、验收源码 SHA 和 Git tree、实际改动路径、公开合同变化（如有）、失败复现命令、原始测试结果位置、隔离恢复和副作用计数，并列出仍属 Phase 3 的其他范围。只有计划文件后续变动时，另记文档提交。

候选冻结后请独立 agent 在该源码版本检查真实调用图、实际存储或传输所有权、旧公开入口兼容及冷读。用工区外的新进程至少复验一个正例和一个反例。列出发现、修复与复验。关键问题修完并对修复后的源码复审通过后才交接。本仓的现有回归和 CI 覆盖保持，测试修订须解释原规则怎样在新真实入口继续检验。由总控协调同版托管结果和快进发布。工区保留给验收，清理本卡创建的测试状态即可。
