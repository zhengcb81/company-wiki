# P3-01D · StockQA 单公司模型编排

**归属** P3-01。独立工区 `C:/Temp/s6a/qa-mb`，仓库 `C:/Users/郑曾波/Projects/StockQAbyLLM`，建议分支 `codex/s6-p3-stockqa-company-model-orchestration`。从已受理的只读候选 `5cef15848e9ff687f4736ce6ed686030dfd19962` 开工。这个版本可以从 GitHub 同名只读进度分支获取。分支完整提交发布由总控在独审和 CI 后安排。

## 第一件事

先读本仓 `docs/plans/s6-p3-01-stockqa/task_plan.md` 和 `progress.md`。在指定独立工区读取 `src/runners/llm_runner.py` 内约 600 行的 `LLMRunner._run_single_company`，以及 `src/runners/company_run_io.py` 和 `company_provider_setup.py`。列出已保存结果恢复、针对明确请求的首次执行、模型路由和输出整理分别需要的能力，以及现有入口真正调用哪条路径。把测试、结果和独审放在本仓该 PWF 目录。

## 范围和接口

- 写入限于单公司模型编排、相关 runner 子模块，以及直接覆盖这些路径的本仓测试。需要适配 `llm_runner.py` 时，将改动限定在 `LLMRunner._run_single_company`、其直接依赖的导入和调用点。
- 当前总控在验收原 SQLite 快照、回执接口与 F4。保持 `QuickScanWorkLifecycle.company_scan_progress`、存储、预算权限、F4、跨仓协议、全局技能以及发布配置由其原负责人维护。公开命令的参数、退出码、报告字段和模型配置来源保持兼容。
- 先写能在实际旧入口复现的边界测试。优先验证恢复原结果会加载发送端、有写入或错误分派记录的真实路径。若调查证实某项已隔离，换一个可复现的职责穿透，给出旧结果和证据。
- 把单公司请求和运行坐标作为显式值，将读取原证据、模型执行和报告写到各自公开的小能力上。按已有模块复用，禁止让第二个文件继续兼任整个 runner。恢复分支通过已保存记录和既有接口构造结果，保护原运行号、原费用和未确认的发送状态。

## 测试和交接

- 使用未改的公开命令、隔离工作目录和本机夹具做 RED/GREEN。加一个非继承替身的用例隔离测试，证明只注入所需能力即可运行。
- 至少覆盖原结果可读、发送结果未知需要等待原证据、合法新任务只派发一次，以及传统查询调用。保留问题包、搜索、拒绝回告和生成参数的原用例。定向运行 `tests/unit/test_llm_runner.py`、`tests/integration/test_quick_scan_question_pack_cli.py`、`tests/integration/test_work_lease_cli.py` 和本改动实际涉及的公开恢复用例。真实付费、真实下载和生产数据改写均超出本卡。
- 交接前调用独立 agent，从冻结 HEAD 逐点审查接口、故障恢复、原费用、现有兼容和实测结果。发现问题修好并复验。把 `handoff.md`、对应 JSON 和试验收据放进本仓 PWF 评审目录，写清基线和最终完整 SHA、有改动的文件、真正运行的用例和结果、独审结论、隔离目录清理及是否还有整卡出口，正常提交。
- 作者只在指定短工区实施，工作区可在交接后保留验证。总控负责与已经在跑的 StockQA PR 组合、正式 CI、并线和发布。
