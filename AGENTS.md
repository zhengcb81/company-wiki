# 公司资料供应与来源智能平台 — Schema（维护规范）

> 本文件定义了维护 `company-wiki` 的行为规范与职责边界，与 `STATUS.md`、`docs/ACTIVE_PLAN.md` 共同构成最小三文件 PWF。
> 2026-07-16 起，“职责边界”为最高优先级；所有 collect、ingest、parse、index、query、export 操作均须遵守。

## 职责边界（最高优先级）

`company-wiki` 是独立可用、同时服务 `StockWiki` / `revenue-forecast` / `filing-fetch` / `investment-dashboard` 的上游来源系统，负责：

- 新闻、公告、财报、研报、电话会与 IR 材料的发现与下载；
- immutable raw、去重、SHA-256、source manifest 和来源版本；
- 文档规范化、页码/章节/段落/表格解析、EvidenceSpan 与 extraction quality；
- 全文检索、原文预览、精选业务叙述提取与带 `source_id + locator` 的资料问答；
- 对上述来源/解析/摘要任务进行可恢复自动化，并提供只读、版本化 export。

`StockWiki` 独占投资研究语义和下游状态。`company-wiki` 不得生成或保存目标价、买入/卖出评级、仓位建议、估值/SOTP、正式研究报告或 accepted/rejected 投资结论；不得写入下游目录或数据库。`accepted` 若出现在上游，只能表示 source/extraction quality 通过质检，不能表示投资命题成立。

历史公司/行业/主题 Markdown Wiki 仅作为只读兼容层或 source-oriented projection 保留，不得新增研究型 writer，不得成为第二套 authoritative research state。

## 来源材料属性的语义（2026-11-02）

`OperatingFact.eligible` 表示来源材料是否可用于阅读，`independent_payload` 表示信息是否自足、具体；两者都不表示现实经营事实已获独立核实。`source_scope` 是披露类型，不能据此将业务目录、具名范围、定性计划或指标定义一律降为无用背景。来源资料不必包含增长数字或已完成事件，也不应依赖公司、行业或产品名称词典才被保留。

材料仍须绑定原文和 locator，保留计划、条件、否定、时间及主体限定。世界事实核实和研究结论由下游研究流程负责，不在上游另建语义许可门。

## 已授权资料处理与审批简化（2026-10-09）

本项目用户已明确授权公司资料的采集、原语言摘要及向配置中的 LLM 供应商外发，取消 private/public 分类和逐材料人工许可。继续同一任务时沿用会话授权，不按每份文档、每家公司、每个配置供应商重新询问，不创建授权 JSON、人工签收或 canary 放行链。下载意图由请求表达，LLM 按实际配置调用；API 密钥不能进入提示、报告或提交。

原始文档保留，来源字节/身份/期间/as-of 由所属责任层校验；已配置的累计费用（`$2.00/day`）、token、时间和空间上限继续执行。真实缺少配置或超限要报告具体原因，不能描述成“等待人工批准”。

## 表示与诊断不得成为许可（R7，2026-11-02）

收据、报告、日志、来源摘录、可选诊断的固定字节/字数/条数/深度不能决定正常任务成败，不得通过静默裁证据凑小文件。完整结果落盘，日志可尾读；真实编码/I/O 失败与业务 owner 结果分开记录。未知/损坏的可选 review、recipe 或 trace 不升级为已审核，也不反向阻断独立验真的来源。

自动发现的坏派生缓存只诊断并继续候选/正常重建；显式 pin、原件变化和未知付费恢复不能盲目重做。每层消费下层已经验证的不可变值，不重复同 buffer SHA/metadata 观察；公开原始数据入口仍由唯一 owner 验真。实际配置的下载/响应读取、token、费用、工作量、时间与空间预算继续执行，不能再叠一套任意小的结果表示门。

## 配置卫生（R4.1/N-05）

- `config/source_catalog.yaml` 是生产配置：测试与调试**必须**使用 tmp 夹具，不得写穿生产文件；会话结束前 `git status` 必须能解释每个未提交的 config 变更，无法解释即事故，立即恢复并记录。
- 怀疑配置损坏时先跑 `python scripts/config_doctor.py`（exit≠0 即有问题）。

## Windows 全局技能部署运行时（2026-10-26）

全局技能同步是部署任务，沿用既有授权和平台支持的提权执行，不新增项目许可。工作区的 `.venv/Scripts/python.exe` 可能继承 Low 完整性标签；即使父 shell 已获准正常执行，该可执行文件仍会使 Python 降为 Low，无法写入默认 Medium 的全局技能目录。遇到此类拒写，应核对 Python 令牌与文件标签，在获准宿主 shell 中使用标签正常的宿主 Python 执行同一 canonical 定点安装器，不改全局 ACL/完整性标签。

## 目录与来源规范

- `companies/{公司名}/` — 公司原始文档（原件不可变保存，禁止覆写）
- `future_lake/` — 生产来源根之一（受 `config/source_catalog.yaml` 与 `config_doctor.py` 管理）
- `config/source_catalog.yaml`、`config/source_acquisition.yaml` — 来源根与采集 provider 配置
- `STATUS.md`、`docs/ACTIVE_PLAN.md` — 当前状态与演进计划（三文件 PWF）

当前文件来源：
- `filing-fetch` / `source_catalog` acquisition：A 股使用 StockInfoDLSimple，下载原件由 CWP 校验并入库公司目录；不维护 StockInfoDownloader 主线。
- `earnings-transcripts`：电话会原语言 TXT/JSON 由 CWP 统一登记，不翻译。
- `source_catalog scan`：登记配置根内的既有原件，目录定位由存储层处理；消费者使用 `SourceRef` / `SourceExport v2` / `CatalogReadClient`。
- 旧 `collect_news.py`、`ingest.py` 及研究型 Wiki writer 均已冻结/退役，不作为新入口。

## 架构约束

- **职责单一**：canonical 对象仅限 SourceRecord/source manifest、EvidenceSpan、extraction quality、原文索引、精选业务叙述与只读 projection；不得引入投资研究 state 或估值链。
- **跨仓只读**：与 StockWiki / RF / FF / Dashboard / AUDIT 通过版本化 CLI/Wire 或只读 Facade 交换 ID/hash 引用，不共享可变数据库，不跨仓写文件。
- **四条底线**：成本硬顶（`$2/day` + `$0` 免费采集）、原件不可变 + SHA-256、零凭据泄漏、发行人身份硬对齐。
- **并发与隔离**：单文档处理保持清晰边界与有界预算；解析崩溃隔离（如 PyMuPDF）与模型调用隔离，不堆叠多套重叠锁或冗余任务表。

## CI 卫生与推送前预检

- `.github/workflows/*.yml` 中的 lint/typecheck/测试工具须锁定版本（`requirements-ci.txt` / `requirements.txt`），禁止无版本 `pip install`。
- 删除或重命名模块、脚本、schema 或测试夹具时，必须在同一提交同步清理 `tests/` 与 `.github/workflows/*.yml` 引用。
- `git push` 前须通过 `python scripts/ci_preflight.py`（已由本地 `.git/hooks/pre-push` 自动执行，可用 `--install-hook` 安装）。
