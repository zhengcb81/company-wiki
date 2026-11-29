# P3-06A · IQS 时间规则去邻仓依赖与洁净安装

完成 C04 首批公开边界之后仍运行的旧时间规则旁路，并把它放入可验证的本仓安装路径。隔离范围限离线规则及打包的第一阶段。
## 开工入口

| 项目 | 值 |
|---|---|
| 本仓 | `C:/Users/郑曾波/Projects/invest-quick-scan` |
| 唯一写入工区 | `C:/Temp/s6a/iqs36` |
| 候选分支 | `codex/s6-p3-06-offline-temporal` |
| 核对的发布基线 | `origin/master` · `773dd5f0c577603f3ff199d0710d2490f54f0fee` |
| 本仓 PWF | `docs/plans/s6-p3-06-offline-temporal/` |
| 验收 owner | 本卡施工者实现，独立 agent 复审，S6 总控协调正式并线 |

第一步在指定工区核对 `git rev-parse HEAD`、分支和干净状态。若发布线已前进，先比较新提交的路径和公开合同。能无冲突更新时从新基线接续，记录旧、新 SHA，已验且同源码的证据继续使用。实质重叠的那一项退出本卡写入范围，将准确路径和版本报总控，其余可独立范围继续做。按本仓 PWF 路径创建计划、发现、进度文件，使用 `PLAN_ID=s6-p3-06-offline-temporal` 和 `PWF_PLAN_ROOT=docs/plans`。本卡和本仓 `AGENTS.md` 是施工入口。

用该工作区独立的临时根和本机回环样本。正式端口、定时任务、全局技能、真实原件和业务数据保持原位。Windows 的脚本、Git、Python 或 Node 启动沿用已验证的无窗方式。一切验证中的外部供应商请求及费用均为零。

## 写入范围

- `scripts/iqs_scan/workbench/iqs_temporal_vendor/` 与 `scripts/iqs_scan/workbench/dashboard_temporal.py` 的离线时间规则。复用现有 `foundation.api` 的已公开入口，如需要分出纯契约，禁止增加该入口的上层依赖。
- `pyproject.toml` 的规范安装元数据、时间规则所需资源及与这条安装入口相关的本仓测试（`tests/test_dashboard_temporal.py`、`tests/test_freshness_and_jobs_contract.py`、`tests/test_shared_public_boundaries.py` 的相关部分与新增测试）。可以保存官方允许的纯测试样本到当前仓 fixture。
- 正式扫描、中微已有作业恢复、StockQA 派发、历史名单投影、Dashboard 回跳、8766 和前端均沿原线路。保护 `scripts/dashboard_*` 入口及其它 workbench 生产文件。五个巨石和其余 145 个兼容垫片的退出工作仍由总控安排。若 `pyproject.toml` 已归新上线的在途改造，可以把时间规则先独立交付，报告规范 wheel 的实际阻塞，不建第二套包替代现有发布。

## 接口与施工

1. 固定真实 `foundation.api` 的时间字段、状态、`as_of`、有效期与现有 Dashboard 投影。以原样本建立正反例，含不同时区、跨月、未来/缺时点、过期边界、历史快照日期。用全新进程拒绝导入 `stockwiki` 或邻仓测试，触发实际 `assess.py` 路径得到 RED。
2. 删除 `legacy_oracle.py` 的运行旁路。检查在基线中 `assess.py` 对它的实际调用，统一接到 IQS 已有公开的纯规则。如果两个 owner 的领域语义确实不同，维持自有规则与明确的 wire fixture，避免复制 StockWiki 私有实现。用曾经通过的真实 golden 对照所有状态、排序和理由。旧外仓对照如保留，改为本仓固定版本测试素材或公开 subprocess 的离线契约。
3. 以 PEP 621 为单一源码包提供实际离线可运行入口。按 M08 的 `src/iqs_scan` 方向迁移本卡能安全收拢的纯代码，源码布局暂存若仍兼容旧实用脚本须明确唯一位置和下一步。洁净 wheel 从空目录读取实际规则与资源。禁止新建复制包、`sys.modules` 别名或额外 `sys.path`。每个新正式命令应跑真实逻辑与故障退出，单独 `--help` 不算验收。

## 测试

跑既有三套时间/作业契约/共享边界中涉及的分组和新增用例。对封存 JSON 的有效期/缺项就地读回，另外从干净安装进程比较旧发布入口和新入口。用主动阻断邻仓加载和一次真实缺资源测试证明无隐藏依赖、输出保持原状态并可查相同失败原因。
## 交付与独立复审

在候选分支正常提交。本仓 `docs/plans/s6-p3-06-offline-temporal/handoff.md` 汇总基线、验收源码 SHA 和 Git tree、实际改动路径、公开合同变化（如有）、失败复现命令、原始测试结果位置、隔离恢复和副作用计数，并列出仍属 Phase 3 的其他范围。只有计划文件后续变动时，另记文档提交。

候选冻结后请独立 agent 在该源码版本检查真实调用图、实际存储或传输所有权、旧公开入口兼容及冷读。用工区外的新进程至少复验一个正例和一个反例。列出发现、修复与复验。关键问题修完并对修复后的源码复审通过后才交接。本仓的现有回归和 CI 覆盖保持，测试修订须解释原规则怎样在新真实入口继续检验。由总控协调同版托管结果和快进发布。工区保留给验收，清理本卡创建的测试状态即可。
