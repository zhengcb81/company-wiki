# 全 12 模块深度审查发现报告（2026-11-27 实时源码基线）

## 2026-12-04 五张 G8 施工卡合并耗时复盘

### 计量口径

从 GitHub PR 事件及实际作业日志取时间，四舍五入到秒。正式 CI 时间从首个执行作业的第一条日志到最后执行作业的末条日志，包含作业间依赖等待。排队起点、外包作者施工及总控接收前的等待没有一致记录。runner 分钟是各作业耗时相加，可跨平台并行。旧对照选择同仓 12 月 2–3 日的小卡，另用发生重试的 CWP-G03 和前次 GR-01 对照。各卡变更规模不同。

### 本批与同仓旧卡

| 模块 | 旧卡 PR 开启至合并 / 正式 CI | 本批 PR 开启至合并 / 最终正式 CI | 本批正式绿后至合并 |
| --- | --- | --- | --- |
| ET | 5:00 / 2:39 [旧 CI](https://github.com/zhengcb81/earnings-transcripts/actions/runs/47019915865) | 沿用前一日的作者 PR / 2:39 [本批 CI](https://github.com/zhengcb81/earnings-transcripts/actions/runs/47444466479) | 1:39 |
| RF | 5:00 / 3:43 [旧 CI](https://github.com/zhengcb81/revenue-forecast/actions/runs/46987809684) | 沿用前一日的作者 PR / 0 次重跑，复用原 2:56 双平台结果 [复用 CI](https://github.com/zhengcb81/revenue-forecast/actions/runs/47224059539) | 原回执早于接收 |
| SID | 14:12 / 4:26 [旧 CI](https://github.com/zhengcb81/StockInfoDownloader/actions/runs/46984644621) | 27:01 / 3:28 [本批 CI](https://github.com/zhengcb81/StockInfoDownloader/actions/runs/47447151030) | 0:23 |
| IR | 3:43 / 2:38 [旧 CI](https://github.com/zhengcb81/industry-research/actions/runs/46983070539) | 12:02 / 3:03 [本批 CI](https://github.com/zhengcb81/industry-research/actions/runs/47444633152) | 0:50 |
| Dashboard | 9:11 / 8:43 [旧 CI](https://github.com/zhengcb81/investment-dashboard/actions/runs/46986530242) | 14:26 / 8:03 [本批 CI](https://github.com/zhengcb81/investment-dashboard/actions/runs/47443301440) | 0:22 |

首张卡 22:53:14 UTC 合并，末张 23:33:28 合并，跨度 40:14。总控 PWF 23:35:39 合并。PWF PR 自创建到合并仅 40 秒，只执行计划选择器。三张同仓新开 PR 的样本中，PR 到合并的中位数由旧卡 9:11 升至本批 14:26。正式绿后四仓在 22–99 秒合并，旧对照为 20–70 秒。末轮正式检查整体仍在旧卡量级。RF 回执复用和并行接收有实测收益，本批数据尚不足以证明整体吞吐提高。 [总控 PWF](https://github.com/zhengcb81/company-wiki/pull/56)

旧流程重试案例 CWP-G03 开 PR 至合并 45:44，末轮正式作业 17:57，首轮在开 PR 14:11 后才暴露第一组公开契约问题。GR-01 最终正式批次按相同日志口径为 17:12，普通 PR 在 Windows 的 pytest 仍跑到 27:04 才暴露编码差异。这两例说明大型或有返修的卡要分开看。 [CWP-G03 PR](https://github.com/zhengcb81/company-wiki/pull/33) · [CWP 首轮](https://github.com/zhengcb81/company-wiki/actions/runs/46987759143) · [CWP 末轮](https://github.com/zhengcb81/company-wiki/actions/runs/46992018213) · [GR-01 耗时复盘](#2026-12-04-gr-01-耗时复盘)

### 时间花在哪里

- 接收期间新增正式运行 8 次，依次为 ET 2、IR 2、SID 3、Dashboard 1。四个最终版本通过，四次早期运行失败，这四次失败运行的所有作业共约 26 runner 分钟。ET 的普通检查也捕获了同一个缺配置原异常问题。IR 的初轮正式运行暴露了等价测试使用实际生成时钟产生的跨秒波动。SID 初轮揭示旧组合夹具的 as-of 预期错位，随后才把错误总数、空页和共享预算归到同一个分页状态决策。中间版在独审收敛前就触发，随后又在原预算用例报错。SID 自首轮正式起跑至合并 28:02，其中三轮正式作业累计约 12:00，轮次间空档约 15:40，涵盖定位、修复、独审、复验和提交。 [ET 首轮](https://github.com/zhengcb81/earnings-transcripts/actions/runs/47443533535) · [IR 首轮](https://github.com/zhengcb81/industry-research/actions/runs/47443592767) · [SID 首轮](https://github.com/zhengcb81/StockInfoDownloader/actions/runs/47443811092) · [SID 中间批次](https://github.com/zhengcb81/StockInfoDownloader/actions/runs/47445229647)
- 四个发布版各自仍启动普通 PR，总共占约 23.6 runner 分钟，包含少量可能独有的检查。这是可进一步查重的上界。单测执行步骤约占其中 19 runner 分钟。最终四仓的 run 规划或回执查询作业约 3–5 秒，重复执行测试才是优化重点。最终 ET 每平台普通 791 项、正式 968 项，IR 为 290/388。Dashboard 两轮普通均跑 1,403 个 Python 用例，最终 Windows 正式跑 1,943 个。SID 合并时同版普通运行尚有约 30 秒才结束。用例数量比例可衡量选择器宽度，精确去重仍须核对执行项。现行选择器连续提交通常仍与 PR 目标基线比较整个差异。回执又按分支或事件查找，普通和正式的成功结果无法自然彼此复用。 [ET 普通 CI](https://github.com/zhengcb81/earnings-transcripts/actions/runs/47444415054) · [IR 普通 CI](https://github.com/zhengcb81/industry-research/actions/runs/47444358135) · [Dashboard 普通 CI](https://github.com/zhengcb81/investment-dashboard/actions/runs/47443459525) · [SID 普通 CI](https://github.com/zhengcb81/StockInfoDownloader/actions/runs/47447157943)

### 下一批可验证的优化

1. 先用已有的公开入口回归查全受影响状态，再用一个最终候选发布。SID 按分页状态表一次覆盖有无有效行、矛盾头、明确后页、期次和真实预算。ET 与 IR 等改动沿用同样的原则检查真实 CLI 错误和固定时间的公开 DTO。开发和独审继续在普通候选分支。独审收口后才推专用发布分支。正式失败先把各平台的失败归并，在本地或普通 CI 定向复验，再更新候选。
2. 后续提交从最近实际通过的候选算增量，把依赖、夹具、公开契约与上轮失败组并入。若基线无法对应、相关对端版本变动或动态加载范围尚未覆盖，跑实际受影响的更大范围。取消重复选中整份旧 PR 的默认行为。
3. 冻结候选在本仓使用一个发布验证入口。以实际受测树、平台、锁定依赖、工具链、直接对端版本和已执行检查范围复用成功回执。执行内容已覆盖时共用同一结果。正式入口仍应执行其中独有的静态、安装或浏览器检查，普通入口的独有步骤可以在同一批补齐。优先在 ET 或 SID 试一次，用现有 GitHub 运行号比较普通/正式的重叠、首次正式通过率和最后一张的关键耗时。指标仅供诊断，不增加签收或放行条件。

## 2026-12-04 GR-01 耗时复盘

普通 PR 与正式全量重复执行了大半整仓测试。对 `cc84502`，[普通 PR](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/47425551588) Ubuntu 实跑 3,434 项，14 分 24 秒，约占 [同版全量](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/47426817850) 的 80%。Windows 普通 PR 随新候选在 30 分 55 秒后取消。同版正式批次耗时 17 分 27 秒，两条工作流在 Ubuntu 均命中同一个公开 429 CLI 失败。旧流程在 [8d1e3b15](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/47223000066) 和 [34c1d518](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/47230996724) 各全跑一轮，分别耗时 15 分 58 秒和 15 分 07 秒。

最终候选 `af919270` 的 [普通 PR](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/47430634000) 在 Ubuntu 选了 156 个测试文件，3,448 项通过，pytest 耗时 15 分 23 秒。[正式双平台](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/47431173327) 共 17 分 19 秒，两条工作流运行时间部分重叠。选择器每次对整个 PR 与目标分支做差异，再在测试文件中按模块名匹配文本。只补一个缺陷后，长 PR 仍会带出过去改动的大部分用例。推送触发普通 PR 到正式批次启动先后相隔 7 分 30 秒、3 分 21 秒，间隔包含手动触发、连接恢复及候选核对。

本地首轮定向耗时约 115 秒，验证了传输与账本，遗漏了已有的公开 CLI 用例。已知 429 费用暂缓保留原错误却被当成终止结果，所以需要改第二版。用原公开用例和相邻正反例组成 19 项定向复验，约 13 秒。另一次本地提交重试来自 Windows 钩子子进程丢失空 Git 配置值，使用已验证的宿主适配后保留原检查并全部通过。

正式全量通过后，普通 PR 的 Windows 作业在 pytest 27 分 04 秒后报 1 项失败、3,448 项通过。失败原因是子进程已经按 UTF-8 写出 JSON，普通检查的父进程按 Windows 默认代码页解码。正式入口设置过 UTF-8，所以两条入口对同一源码给出不同结果。按 GitHub 的 cp1252 父进程条件复现同样的 0x8F 解码错误，给冷读测试的子进程通信指定 UTF-8 后，同一用例约 9 秒通过。调整的是测试读写边界，不改生产、收费逻辑或发布检查范围。 [普通 PR Windows 日志](https://github.com/zhengcb81/StockQAbyLLM/actions/runs/47430634000/job/145382840881)

优化方向按收益排序。第一，普通 PR 快速检查基于本次受影响的模块和明确的直接公开契约，连续返工以最近已验证候选为基线并带上历史失败组。全文匹配用于补充，不把选中数量当门禁。第二，冻结版的正式全量和同版普通检查由同一发布流程协调。正式全量覆盖且输入一致时直接引用回执，省去并行重复跑，任何真实范围差异仍按受影响范围验证。第三，把原始错误、CLI 状态、原作业 ID、请求次数及费用行放进小组公开流程回归，尽早捕捉跨层差异。复用已有 GitHub 授权和准确 ref 触发一次并记录运行号，有中断先查原运行。正式多平台和跨仓组合覆盖留在发布出口。本轮取证和记录改进方向，未调整 CI 代码。

2026-12-03　结构来源与摘要候选分职责

分部表和账务表都可能是定位明确的真实来源。原生 HTML 的栏头、栏范围和表题确定结构，缺少这些时继续保留已观测的 DOM 单元与范围，目的只作标注。PDF 另用明确对齐的列值发现，金山云样本的年份、币种、金额单位分行，验证了用重复对齐行识别的必要性。摘要仍可按用途和实际预算优先业务资料。RFA 文件证据遇到 CPython 实际递归深度和极端十进制指数，现由一个解码边界迭代处理深层、局部报告坏项。

2026-12-02 下一批阅读门禁已冻结初步基线。三份合成 A、港、美分部收入及毛利率表都被同一资格函数判为 `NO_OPERATING_TABLE_PURPOSE`；同一公开选择进程漏掉定性业务范围，保留一条可核实的收入确认条款和实际交付段落，也正确略过默认摘要里的纯数字损益。首批把该路的资料可读性、默认摘要排序和证据引用分开验收，随后换真实归档材料复核。

2026-12-02 G03 根因已拆开。原件身份、期次、字节和可用日期由 CWP 验真。缓存只参与原件定位和出处补足。若可选文件损坏、指错主件、丢失日期或声称同字节属于不同 accession，原有可核验证据保持有效。旧版可选读取与原件校验共用拒绝通道，另有发现与旧登记的双重缓存依赖。Dayu 目录的实际单份 HTML 加 XML/XSD 附件和坏属性对照均补入。首轮更宽本机验收触及限时，未计为通过，余留的单一测试目录已移除。一轮独审预检继承默认反馈目录产生两组合成事件，定点移除六个回执文件，保留只追加运行日志。最终独审公开入口关闭了该继承，全部运行数据置于临时根，结束核对已清。


2026-12-02 总控发布复验。已知收费来源在报价阶段获得当前剩余费用，可以在发生取件前拒绝；默认免费来源可以真实取件。用独立费用账和第二次原件读取区分了两种实际行为。Linux 峰值采样只忽略已经退出的进程，保留同批存活进程的观测。扫描器覆盖清单及字符编码夹具已从默认入口验证。各项链接见[本轮发布](progress.md#本轮总控发布)。

2026-12-02 下一项业务误拒已复现（CWP-G03）。在同一组已核验的 SEC 原文与身份上，普通查询为 found，单独破坏可选 meta.json 后，本地准备返回 blocked / local_metadata_gap；删除这份坏缓存、保留原文件的历史对照可以返回 ready。六个隔离样例使用 3d2428588 的 tests/integration/test_legacy_local_reconcile.py 中的 lake、imported、retire 和 business，分别从原生函数和正式命令 company_wiki.source_catalog.local_prepare_cli 重放。六个命令均正常退出，结果体有三个 ready、三个 blocked。覆盖正常登记、可修复的历史归档、坏 JSON、错缓存哈希及缺缓存，原文逐字一致，下载事件均为零。后续由 CWP 负责区分辅助缓存和原始证据；验证实际源身份、原文字节、发布日期和 as-of，再验已知坏原件不可冒用。此项只记旧版观察。

2026-12-02 复验补充。旧版开发工具能核对一份收据，却无法发现整仓台账少列一项；正式测试清单也没有收集验收工具自己的用例。FF 的文档验证器把否定观察当作成功，又把另一阶段的日期、命令借给当前阶段。CWP 普通 Windows 测试则在实际业务断言通过后暴露了未关的 SQLite 读连接。各问题的公开反例、源码和发布结果见 [本轮进度](progress.md)。

2026-12-02 发布口径。独立审计新增 187 条业务门禁台账与 12 仓补验。主仓现有 7/12 是历史已并线数，不能等同 G1–G8 通过数。MC 的远端生产分支实际为 master，SID 为 v2-clean-rewrite。StockQA 和 FF 的作者收据分别遗漏安装后查找位置和双落点失败原因，接收时已在公开入口复现。见 [进度与接收](progress.md)。

2026-12-01 收尾发现。StockQA 预付配置跨事务导致现金策略先变更，现由原账本同事务生效。CWP 真实两写者能让相同工作号但不同内容或标题被错认，原 CAS 校验也占用 SQLite 写锁。已在本地独立修复并通过并发回归，候选待合成。FF Windows 两例最小复现显示测试恢复整幅环境丢掉本机 Git 空值，改为恢复单独键。来源畸形结果和作业投影异常均要保留 owner 归因与已确认的原下载费用。IQS 远端一次套接字等待超时，查询规则复验按实际服务入口保留，真实 HTTP 用例亦继续覆盖。StockWiki 精确扫描无新增存储越层，但继承 save 的写入前校验职责仍缺。 [发布与接续](progress.md#2026-12-01-总控暂停检查点)

最新并行边界核对见 [Phase 3 派发卡](task_plan.md#phase-3-可独立派发项)。StockWiki 已在主线发布一部分评估只读能力，B03 历史候选接触到公开评估页，故新卡只收底层评估注册表并保留读出形状。Dashboard 指标与真实页面状态、IQS 正式恢复及名单、filing-fetch 在途市场三表与 B34 候选保持各自范围。所有并行卡基于当日实际发布线。

CWP 的模型和文档回放若干环路牵涉费用复用。隔离回放观察到等效新作业因整文件软件指纹变化，找不到已有摘要并会再次发送请求。旧账的请求摘要把模型输入摘要和实际 HTTP 字节摘要合并为一项，按原 `run_id + job_id` 查询。接下来先验证能否用已有付费回执的已核对来源、同一已配置模型/适配器与真实出站字节，区分需要本地重新解析和需要重新请求供应商两种情况。保持软件指纹用于本地产物复验，原费用在原作业中保留。验收覆盖等效新作业零调用、确有业务输入变化才允许新调用、缺失或结果不明沿原作业冷读。独审区分了两种普通失败。强停发生在回执落盘前时，原生成指针仍可冷读，真实测试证明恢复不重发。普通 HTTP 503 有完整的失败 JSON 和结算记录，执行终结可能释放指针，即使费用仍未知。下一条真实用例要检查关闭原进程后，新数据库的隐式请求仍指向原账。按准确来源与生成判定，原作业终态、可读产物和是否允许再次购买分开。证据未齐时继续保持当前已发布绑定，不分批改代码来抹平未知费用。

> **审查性质**：严格只读全量审查（**零生产代码修改、零配置修改、零外仓写入、零付费/网络请求**）。
> **审查基线**：2026-11-27 对全部 12 个自有模块（**2,039 个生产 Python 文件 / 524,419 LOC** + `investment-dashboard/apps/web` TypeScript/React 前端 + 约 **20,000+ 条测试函数**）的**最新实际发布检出**执行：（1）全量 AST/正则/Git/CI 自动化定量扫描；（2）四路并行架构师级逐文件深度源码审查；（3）直接核验全部 `.github/workflows/*.yml` 与 `scripts/checks.py` / `tools/pre_push_gate.py`。
> 本文记录 2026-11-27 的审查基线；当前派工与验收见 [task_plan.md](task_plan.md) 和 [progress.md](progress.md)。

2026-11-30 并行复核。FF 原定时任务先回告后落盘，真实强停丢失原失败链，改由调度所有者原子保存状态后补投。摘要恢复独审另外发现，同一个作业号仅在原 CWP 账本内具备幂等性。配置重指到新账本后，普通未找到不证明原请求未派发。持久批次要优先查询原回执，CWP 的恢复入口只处理已存在且完全一致的记录。另一组实跑复现活动副本会掩盖其他根的精确原终态。CWP 财报读取旧版本与金额分次刷新，写者插入新版本后读者可得到空报表。同一原生只读快照修复。StockQA 句柄先前在退出作用域后跳过同一 owner 校验，现随句柄冻结工作项和账本。各项精确版本、范围与阶段见 [progress.md](progress.md)。

2026-11-30 继续复核。FF 两真实账本证明，原作业完成但回包丢失后，陌生账本的未找到不可触发重新付费。改在新批次持久保存全局不复用的作业号。状态未核实用量保留未知，显式恢复进 CWP 原生锁并核对已受理原记录。原回执多根冷读以同一调用坐标及已观察的终态为准，第一根的活动或不同终态不能挡住正确原记录。IQS 的三个真实历史登记错误地将已清理的 Python 派生缓存当必需原始输入，现只对可核验的成对派生缓存允许缺失，保留原来源和注册哈希。StockQA 的正式 CI 正确拦到旧外取兼容回归，独审又确认普通已受理答案不能晚绑定无关 owner，补成两个不同原生命令路径的回归。

2026-11-30 后续复核。原生进度查询若误借写连接可能重建空原库，StockQA 和 StockWiki 分别转到自己的原生只读快照。IQS 的历史派生缓存必须匹配登记中的精确源码路径。FF 运行指纹基于已安装包实际源路径与字节，跨账本的原作业回执与支付归属继续绑定原账本。

2026-11-30 正式验收追加。CWP 已安装来源入口原故障用独立进程按原编号读回。FF 的同号调度状态读取会在 Windows 原子发布分享冲突时误拒，已用真实文件句柄回归。StockWiki 新迁移异常沿公开导入命令保留 F4 原原生原因。IQS 单批作业读回不再依赖其它批次的 JSON。

2026-11-30 发布核对。FF Windows 原子发布时临时分享拒绝使正常进度报不可用，已按原快照恢复并通过双平台。StockWiki 评估同一 SQLite 快照防止新发布状态和旧结果混合。StockQA 的外找回查、IQS 的单批次回查同样以原 owner 既有快照或文件为准。

2026-11-30 续验。CWP 的两平台 CI 把三类历史 SQLite 仓储从通用层到存储层的倒置识别出来，已迁到物理 owner。FF→CWP 隔离原生用例的原件已落库，晚期异常在长诊断下让 FF 丢失原 92 字节与模拟 $0.02 回执。同一短诊断保留全部用量。这证实需要与人读诊断分离的机器结果，避免重复下载或把未知费用当作零。

2026-11-30 原生续查。真实隔离 FF↔CWP 已验证原用量机器回执与长诊断分离。StockWiki 独审在观察提交到 F4 阶段点之间强停，并用相同资料包跨两个真实发布范围，分别复现缺原号和回执错绑。IQS 独审在一个父运行号下复现两个坏原作业引用共用诊断，修复后保留两个原故障。原 C06 公开 preview 的正向结果在约 146.8 秒读回，保留具体操作和原始超时记录。

2026-11-30 暂停记录。CWP 两个已审读语义的冲突已合成，23 项真实定向通过。FF 原下载用量通过两种诊断长度的精确组合与远端 CI。StockWiki 已补 Ubuntu 独立安装和同一原操作号冷读，原 ACK 的跨发布重绑与最早提交强停均已复验。暂停切点以前的独立候选均按原工区、Git SHA 和复验收据交接。

2026-11-30 复核。CWP 迁移组合的两个红点来自数值断言误匹配了 SHA 文字和扫描器仍将单文件视作存储所有者。测试改读真实差额与路径，扫描器改识别既有存储包，仍检查其余层越权开库。同版正式 27 项及跨仓通过。StockWiki 备份验收固定有特殊字符的合法表名及 SQLite 原损坏错误，申请件存储测试固定正常缺库零写和失败事务保留原错误。FF 的半写 stdin 必须保留原管道错误，可信的提前退出仍回报。IQS 的断流用例现在通过公开配置和回环 HTTP 进入生产路由，保留真实故障记录与冷读零重发。StockQA 同事务重复验真归入存储所有者，冷读独立验证，独立复现非对象 JSON 损坏会丢失原错误原因。修改持久上下文和收据读取所有者后，发送与冷读均保留原哈希错误，并单独记录真实格式错误，健康事务保持一次全量上下文验真。精确版本与发布状态见 [progress.md](progress.md)。

2026-11-29 复核。AUTO 分拆仓储后，单库事务仍由一个 UnitOfWork 提供。远端发现旧测试把应用门面视作 SQL owner，导致错误注入没有到达被测路径。修后的真实 SQLite 触发器在写入新一代后阻止作业状态更新，确认回滚同时覆盖生成、尝试和状态。模型协议指纹原本反向依赖自己的分派器。独立实现由组合处提供实际运行代码哈希。真实旧付费回放同时发现，整体文件哈希变化会让等效新请求错过旧产物。AUTO 候选保留当前模型指纹，组合依赖反转待落实同一输入和已核对旧产物的复用。另一个远端故障确认，Windows Job 发终止后只等父进程和管道不足以释放无管道后代占用的文件，所属运行时应在原清理限额内等待实际成员句柄。各校验与发布状态见 [progress.md](progress.md)。

---

## 一、全 12 模块实时定量与状态总表（2026-11-27）

| # | 模块 | 实审发布检出与 SHA | 主工作区漂移 / Worktree 数 | 生产文件 / LOC | 运行时环 SCC / 延迟导入 | 跨文件私有导入 / 外部私有属性 / SQLite 直连 | 标准 `logging` / 轮转模块 / 无日志 `from None` / 静默吞错 | 测试文件 / E2E 文件 / CI 现状 |
|---|---|---|---|---:|---|---|---|---|
| 1 | **company-wiki (CWP)** | `master@67bd4ff4d` | 对齐 / **15 wt** | 812 / 237,650 | **18 环 (5 顶层)** / **1,706** | 78 / 130 / **54** | 27/812 / 1 (`diagnostic_logging.py`) / **83** / **80** | 1,253 / 254 / `ci.yml` **仅 Ubuntu + 硬编码子集**；`source-system.yml` 不因 `src/**` 触发 |
| 2 | **filing-fetch (FF)** | `main@4dd4e13ec` | 对齐 / **29 wt** | 78 / 23,694 | 0 / 100 | 13 / 4 / 0 | 1/78 / 1 (`ff_runtime_log.py`) / 8 / 6 | 109 / 15 / `quality.yml` **仅 Ubuntu + 硬编码 55 文件**，跳过 Windows 定时与隔离 E2E |
| 3 | **earnings-transcripts (ET)** | `main@672ed1012` | 对齐 / 3 wt | 34 / 12,440 | 0 / 10 | 0 / 11 / 2 | 8/34 / 1 (`runtime_logging.py`) / 0 / 8 | 36 / 2 / `ci.yml` **仅跑 4 文件+7 用例（Ubuntu）**，跳过全部 S1/S2/F4/batch/reader 测试 |
| 4 | **StockInfoDLSimple (SID)** | `v2-clean-rewrite@5c6560502` | 对齐 / 2 wt | 30 / 8,324 | 0 / 30 | 0 / 0 / 2 | 1/30 / 1 (`src/logger.py`) / 1 / 11 | 45 / 8 / `ci.yml` **仅跑 7 文件+2 用例（Ubuntu）**，跳过 `cninfo_api`/`downloader`/`adapter` |
| 5 | **revenue-forecast (RF)** | `.worktrees/f4rd@782cfd9a` (`origin/main`) | **严重分叉**：主仓停在 `d62fca9a` / **26 wt** | 161 / 49,589 | **1 环** / **148** | 22 / 19 / 2 | 2/161 / 1 (`rf_local_diagnostics.py`) / 1 / 3 | 259 / 25 / `quality.yml` 含 `windows-lifecycle`(4 文件)，但主套件仍为**硬编码 75 项 `CI_TESTS`** |
| 6 | **revenue-forecast-audit (Audit)** | `main@9e9e98096`（无远端） | 对齐 / 3 wt | 49 / 19,710 | **1 环 (6 文件工具)** / 2 | 0 / 0 / 2 | 1/49 / 1 (`audit_diagnostics.py`) / 3 / 0 | 51 / 1 / **零 CI 工作流、无远端、无 `pyproject.toml`** |
| 7 | **StockWiki** | `master@0fbaf7ce3`（无远端） | 对齐 / **31 wt** | 281 / 79,985 | **3 环** / **244** | **290** / **34** / **66** | 6/281 / 1 (`runtime_feedback.py`) / **82** / 10 | 188 / 11 / 无远端；`ci.yml` **仅 Ubuntu + `SHORT_TESTS` 子集** |
| 8 | **invest-quick-scan (IQS)** | `.planning/wi26@3094c5f7` (`origin/master`) | **漂移**：主仓停在特性分支 `50fe2b1` / **18 wt** | 321 / 39,816 | 0 / **280** | 6 / 2 / 15 + **145 `sys.modules` 垫片** | 1/321 / 1 (`runtime_log.py`) / **52** / 3 | 156 / 11 / `quality.yml` **仅 Ubuntu + 7 文件+1 用例**（跳过 148+ 测试文件） |
| 9 | **investment-dashboard (Dashboard)** | `release-de59feed@de59feed` | **4 路分叉**：`main@fd4d62d` / `origin@41ddcf6` / `release@de59fee` / PWF `fcd464e` / **34 wt** | 96 / 18,528 (+前端 TS) | **1 环 (adapters)** / 49 | 35 / 9 / 5 | 3/96 / 1 (`request_feedback.py`) / 1 / 5 | 401 / 167 / `feedback-contracts.yml` 含 Win+Ubuntu 但**仅跑 3 后端+3 前端文件**，不跑 `typecheck`/`build`/Playwright；`testpaths` 排除 `adapters/` |
| 10 | **StockQAbyLLM (StockQA)** | `.worktrees/f4-runtime@86f633d8` (`origin/master`) | **漂移**：主仓停在 `a3c2c72` / 4 wt | 129 / 59,133 | **1 巨环 (23 文件)** / **384** | 8 (`api_*` 伪公开) / **46** / 11 | 5/129 / 自建 `_DailyFileHandler` / 19 / 5 | 214 / 43 / `ci.yml` **仅 Ubuntu Py3.10 + `DAILY_TEST_TARGETS`**（跳过 ~3,500 用例及全部子进程 E2E） |
| 11 | **industry-research (IR)** | `.worktrees/f4-runtime@77f3c7dd5` (`origin/main`) | **漂移**：主仓停在 S2 `a055204` / 5 wt | 11 / 5,476 | 0 / 0 | 0 / 0 / 3 | 1/11 / 1 (`native_feedback.py`) / 7 / 0 | 15 / 1 / `owner-contracts.yml` **仅 Ubuntu + 7/15 文件**（私有仓远端未验） |
| 12 | **MeetingConverter (MC)** | `master@7b83fe6f7` | 对齐 / 2 wt | 26 / 4,774 | 0 / 6 | 0 / 0 / 2 | 8/26 / 1 (`local_diagnostics.py`) / 0 / 0 | 26 / 2 / `ci.yml` 全跑 `tests/` 但**测试强制限制单 Ubuntu 作业（零 Windows CI）** |

---

## 二、跨全生态五大系统性根因

### 1. 本轮新查出的线上 P0 级实时缺陷（尚潜伏在 2026-11-27 最新正式版本中）
1. **Audit 实时 `NameError` 崩溃**：`skills/revenue-forecast-audit/scripts/feedback_owner.py:187` 在 `audit-capture` 重放时调用已删除函数 `_capture_events(...)`（第 15 行已改名 `select_capture_events`），且不被 `:354` `except` 捕获，零回归测试。
2. **ET 实时 `NameError` 崩溃**：`reader.py:21` 定义 `__TEMPLATE_FILE`（双下划线），`:36` 读取 `_TEMPLATE_FILE`（单下划线），每次访问 HTTP `/` 直接崩；因 CI 零 `ruff` 且跳过 `test_reader.py` 而带病上线。
3. **IR 实时静默数据丢失 + 死参数 + 相对路径崩溃**：`tools/deepseek_client.py:603` 要求模型输出 `"evaluation_basis"`，而 `tools/report_generator.py:596` 读取 `"recommendation_basis"`，**100% 公司推荐依据被静默丢弃**；`deepseek_client.py:660` 解析的 `--model` 被完全忽略；6 处复制粘贴的 `os.makedirs(os.path.dirname(output_file))` 在传入无目录相对路径 `--output out.json` 时抛 `FileNotFoundError`。
4. **StockWiki 未转义 SQLite URI 缺陷仍在产**：`stockwiki/dashboard_onboarding.py:145` 与 `stockwiki/quick_scan_identity.py:151` 仍用 `f"file:{path.as_posix()}?mode=ro"`（含 `#`/`%`/`?` 路径静默错库）；`dashboard_onboarding.py:502` 存在恒等死三元分支；`quick_scan_store.py:404-415` 有 3 段完全相同的连续 `if`；`security_id_normalization_store.py:259-291` 仍先提交 `identity_receipts.sqlite` 再提交 `scan.sqlite`。
5. **IQS 80ms 锁重试静默丢失败态**：`scripts/iqs_scan/workbench/dashboard_jobs.py:156-168` 仅重试 `8 × 10ms = 80ms` 后静默 `break`，把失败作业永久困在 `'preparing'` 状态。
6. **CWP `DayuCliDownloadAdapter` 管道死锁 + 环境/孙进程泄漏 + 死限额**：`src/company_wiki/source_catalog/dayu_cli_adapter.py:220-260` 绕过 `bounded_process`，拷贝全量 `os.environ`（泄漏 `RESEARCH_FEEDBACK_*` 与无关密钥），用原始 `Popen(PIPE, PIPE)` 在 `poll()` 死循环中不读管道（输出 >64KiB 死锁），无 Job Object 泄漏孙进程；`source_query_cli.py:22,47` 和 `official_source_cli.py:21,39` 的 `_MAX_REQUEST_BYTES` 是未执行的死常量。
7. **FF 定时任务无超时 + 生产 CLI 执行 `tests/` 文件**：`scripts/ff_scheduled_windows.py:208-212` `subprocess.run` 缺 `timeout=`（卡死即永不退出）；`scripts/ff_t3_receipt.py:350-379` 通过 `exec_module` 直接执行 `tests/test_e2e_download.py`。
8. **SID 截断 PDF 放行 + 非原子删原件**：`src/cninfo_api.py:422-424` 在 `budget is None` 时 `response.read()` 无 `Content-Length` 校验，放行截断 PDF；`:487-489` 在 `replace()` 前先 `unlink()` 目标文件制造丢失窗口。
9. **RF 引擎代码 Bug 被吞成用户输入校验错**：`scripts/contracts/document.py:1210-1213,1258-1261,1316-1325` 宽泛 `except Exception` 零日志将 `TypeError`/`KeyError`/`AttributeError` 伪装为数据校验错误。
10. **MC 未检 `ffprobe` 退出码与超时 + 配置回退绕过校验**：`audio_utils.py:30-45` 运行 `ffprobe` 不检 `returncode` 且无 `timeout`；`transcribe.py:173-188` 回退构造 `settings` 时跳过 `validate_transcription()`。
11. **Dashboard 4 路版本分叉 + 幽灵 `correlation_id` + 静默缺失前端构建**：`main`/`origin/main`/`release-de59feed`/PWF 指向 4 个不同 SHA 且含两套不同哈希前端 bundle；`http.py:469-483` 缺失 `apps/web/dist` 时静默返回 404；`main.py:67` 在 `--data-dir` 为文件时静默写回真实用户 `Path.home()/.investment-dashboard`；`http.py:317` 写失败前就发 `X-Dashboard-Correlation-ID` 头，前端 `OriginalPreview.tsx:37-41` 和 `<Load>` (`components.tsx:26`) 从不展示 `correlationId`。

### 2. “小技巧伪解耦”典型模式清单（违背架构层面真正解耦）
本次审查在多个仓库发现“为了通过静态规则或绕开循环依赖而采用的局部技巧”，并未在架构层真正解决所有权与依赖方向：
- **技巧 1 — 私有函数直接改名公开（StockQA）**：`quick_scan_work_store.py:6901-7085` 将 17 个底层 SQL/事务私有函数直接别名挂到公共面（`api_work_store_* = _*`、`validate_schema = _validate_schema`），甚至把 `MODULE_API_PROTOCOL` 块复制了两遍；`test_quick_scan_module_boundaries.py:23-45,233` 永久豁免 21 个模块直连 SQL 与全局 `sqlite3.connect`。
- **技巧 2 — `lambda` 闭包隐藏 `.__self__`（Dashboard）**：`application/service.py:132-204` 用 **37 个单行 `lambda`** 包装 `self.<method>` 塞进 `OperationBindings`，仅抹掉了 bound method 的 `.__self__`，`fn.__closure__` 仍绑定同一个 629 行巨石 `DashboardService`。
- **技巧 3 — 继承写类 + `__getattribute__` 黑名单封写（StockQA）**：`ReadOnlyWorkView(QuickScanWorkStore)` (`quick_scan_refresh_inspect.py:234-244`) 继承 7,085 行写入类，再靠 `__getattribute__` 黑名单 + SQL 前缀字符串过滤假装只读，而非组合独立只读引擎。
- **技巧 4 — 子类化 Store 只为覆写私有 `_connect()`（StockWiki）**：`security_id_normalization_store.py:79-95` 与 `public_company_assessments.py:233-257` 定义 `_ReadStore`/`_ReadReceipts`/`_ReadOnlyObservationStore` 覆写私有 `_connect()` 在 Store 外部执行原生 SQL。
- **技巧 5 — `WeakKeyDictionary` 隐身句柄 + 9 个全局 `ContextVar`（StockQA）**：`_quick_scan_owner_refresh_port.py` 与 `quick_scan_company_runtime.py` 用全局 `WeakKeyDictionary` 藏匿真实依赖，内部仍直接操作 `owner.service.store`；`quick_scan_work_transport.py:521-562` 用 9 个模块级 `ContextVar` 暗度陈仓传权限。
- **技巧 6 — 函数体延迟导入 + 回调反转遮掩循环依赖（全生态 2,960+ 处）**：CWP 1,706 处（18 个运行时 SCC，且 `layer_boundary_scan.py:204` 的 `runtime_import_cycles()` 只测合成 `tmp_path` 从不测生产源码！）、StockQA 384 处（23 文件巨环）、IQS 280 处、StockWiki 244 处（`test_f05` 直接把 3 向循环 `refresh<->query<->delivery` 写进允许预算）、RF 148 处（`revenue_core.py` 靠回调+底部 `E402` 重导出且测试把该技巧固化）。
- **技巧 7 — `sys.modules[__name__]` 双身份垫片 + `sys.path.insert` 满天飞**：IQS **145 个**顶层 `scripts/*.py` 垫片且无 `pyproject.toml`；全生态约 **160+ 处** `sys.path.insert`（CWP 50、Dashboard 32、RF 18、Audit 16、FF 14、StockWiki 10、IQS 6、ET 5、StockQA 3、SID 1）；7/12 仓（FF、ET、SID、RF、Audit、IQS、IR）仍不是可安装的 PEP 621 标准 Python 包。
- **技巧 8 — 公开 `main()` 塞满 `_private` 测试注入参数（ET）与生产代码内嵌测试替身（RF）**：ET `scraper.py:1838`、`transcript_tool.py:193` 在公开 `main()` 上挂 5–9 个 `_retrieval_*` 私有测试参数；RF `rf_job_facade.py:114,623` 在生产文件内嵌 `SimulatedProcessDeath` 与 `FakeStageRunner`。
- **技巧 9 — 永久白名单豁免架构越界**：CWP `_COMPATIBILITY_PORTS` 从 6 条涨到 **8 条**（`test_layer_public_boundaries.py:426-443`）；StockQA `STORE_SQL_ADAPTERS` 豁免 **21 文件**；IQS `test_dashboard_module_boundaries.py` 仅扫描 6 个文件放行 `legacy_oracle.py` 跨仓导 `stockwiki`。

### 3. 日志体系“有轮转模块 ≠ 有完整可追溯日志”
S5 之后 11/12 仓新建了 1 个局部轮转文件日志模块，但距“任何入口出错皆有足够信息追溯并修复”仍有 **5 大结构性缺口**：
1. **大量生产入口仍零轮转日志**：CWP 3 个 console script 吞异常只记 `"exit:1"`；FF `JobStore.append_log` 无轮转无脱敏无锁；ET 4/6 入口脱节且 `scraper.py:249` `propagate=False` 隔绝子模块日志；SID `feedback_owner.py` 零日志且 `main.py` 启动期在挂文件日志前；RF 16+/20 CLI 零日志；Audit 11+/14 CLI 零日志；StockWiki `cli`/`ui`/`query_v2`/`feedback_owner` 零日志；StockQA 11/15 CLI 零日志且 raw `getLogger(__name__)` 撞上 `propagate=False` 进黑洞；IR 0/10 业务文件用 `logging` 且 `feedback_owner` 抹除全部错误；MC `feedback_owner` 零日志且运行日志直打 `stdout`。
2. **日志/旁路写失败静默吞错（零 `stderr` 兜底）**：CWP `runtime_feedback.py:120,341` & `runtime_trace.py:85` 显式传 `warn_on_stderr=False`；FF `ff_runtime_log.py:134` & `ff_short_feedback.py:128`；ET `runtime_logging.py:48` `warn_on_failure=False`；RF `rf_local_diagnostics.py:77,95` 锁竞争/IO 错静默丢弃；MC 旁路告警走 `basicConfig(stream=sys.stdout)` 污染 `stdout`。
3. **日志/异常信息自毁**：StockQA `logger.py:407` 2000 字符**头部截断**直接砍掉堆栈尾部异常类；CWP `triage_diagnostic.py:23-43` 与 ET `retrieval_diagnostics.py:137` 仍丢弃非白名单自定义异常类；IQS `runtime_feedback.py:142` 剥除全部异常消息；全生态 **256 处 `raise ... from None` 未先落盘日志**（CWP 83、StockWiki 82、IQS 52、StockQA 19、FF 8、IR 7、Audit 3、SID 1、RF 1）与 **146 处 `logger.error/warning` 缺 `exc_info=True`**。
4. **Windows 并发轮转竞态**：Dashboard `request_feedback.py:345` 与 IR `native_feedback.py:248` 每次事件开关 `RotatingFileHandler` 且无跨进程文件锁、无 Windows `PermissionError` rollover 保护；Audit `audit_diagnostics.py:11-16` 吞掉 rollover 失败致单文件无限增长。
5. **`stdout` 污染与前端断链**：StockQA `logger.py:588`、MC `transcribe.py:127`、IR `deepseek_client.py` 仍向 `stdout` 打日志/报错；Dashboard 前端 `OriginalPreview.tsx:37`、`<Load>`、`api.ts:80,106` 丢弃后端 `correlation_id`。

### 4. CI 假绿与 Windows 平台测试盲区（12/12 仓均有实质缺口）
- **硬编码樱桃采摘测试清单（9/12 仓）**：CWP `CI_CONTRACT_CASES` 跳过整个 `tests/e2e/` 和 2,313 行 `test_narrative_runtime_e2e.py`（仅 ruff 扫描！）；FF `CI_TESTS` 跳过 `test_e2e_isolated_wiki.py` 和 41 例离线矩阵；ET `ci.yml` 仅跑 4 文件+7 用例，**跳过全部 S1/S2/F4/batch/reader 测试**；SID `ci.yml` 仅跑 7 文件+2 用例，跳过 `cninfo_api`/`downloader`/`adapter`；RF 仍为 75 项硬编码 `CI_TESTS`；StockWiki `SHORT_TESTS` 跳过跨库提交与大部分反馈回归；IQS `quality.yml` 仅跑 7/156 文件；Dashboard `feedback-contracts.yml` 仅跑 3 后端+3 前端文件且 `pyproject.toml:27` `testpaths` 排除 `tests/adapters/` 和 `tests/test_http_failure_feedback.py`；StockQA `DAILY_TEST_TARGETS` 跳过 ~3,500/3,707 用例（含 Bearer 脱敏与全部 25 个子进程崩溃测试！）；IR 仅跑 7/15 文件；Audit **零 CI 工作流且无远端**。
- **Windows CI 极度缺位（10/12 仓零 Windows CI）**：仅 RF（4 文件）与 Dashboard（2 文件 `-k`）有 `windows-latest` 作业；CWP、FF、ET、SID、StockWiki、IQS、StockQA、IR、MC、Audit **全部无 Windows CI**（MC `test_ci_workflow_config.py:79-89` 甚至在测试里禁止加 OS 矩阵！），导致大量 `@skipif(os.name != "nt")` 的 Windows 锁/长路径/弹窗/`os.link`/原子替换回归从未在 CI 执行。
- **E2E 过度内存 Mock 与缺失关键故障场景**：多仓 E2E 通过 `monkeypatch` 替换 `urlopen`/`session.post`/`load_config`/`FakeStageRunner` 跳过真实 TCP 帧、真实配置解析和真实子进程生命周期；缺少统一的“启动失败 → 强杀恢复幂等 → 截断响应 → 双写失败降级 → 洁净安装态”七维 E2E 覆盖。

---

## 三、逐模块深度审查详录（1–12 模块，精确 `file:line`）

### 模块 1：`company-wiki`（CWP，`master@67bd4ff4d`）
1. **解耦与封装**：
   - **[P0]** `tests/support/layer_boundary_scan.py:204-213` 的 `runtime_import_cycles()` 仅在 `tests/contract/test_layer_public_boundaries.py:379-395` 测 `tmp_path`，从未对 `src/company_wiki` 执行（实测 **18 个运行时 SCC，含 5 个顶层环**，如 9 文件 `source_catalog` 核心环、9 文件 `narrative_*` 环、8 文件 `du.profiles` 环、7 文件 `du.structure` 环、5 文件 `du.operating_states` 环）。
   - **[P0]** `src/company_wiki/source_catalog/dayu_cli_adapter.py:220-260` 绕过 `bounded_process`：拷贝全量 `os.environ`（泄漏 `RESEARCH_FEEDBACK_*` 与密钥；同见 `adapter_process.py:385`），原始 `Popen(PIPE, PIPE)` + `while poll() is None` 不排空管道（>64KiB 死锁），无 Job Object（泄漏孙进程）。
   - **[P1]** `tests/contract/test_layer_public_boundaries.py:426-443` 保留 **8 条永久逆层豁免 `_COMPATIBILITY_PORTS`**；`source_catalog/` 仍为 **267 文件扁平巨包**（仅 13 个 `PUBLIC_PORTS`），存在 2,812 行 `narrative_evidence.py`、2,573 行 `resolver.py`、2,332 行 `narrative_contracts.py`、2,240 行 `automation/narrative_batch.py` 等巨石与 **1,706 处延迟导入**。
   - **[P1]** `source_catalog/store.py:624-631` (`read_pipeline_status`) 绕过 `ReadOnlyCatalogReader` 直连 `sqlite3.connect` 且缺 `configure_tolerant_sqlite_text_decoding`；`tools/run_source_system_tests.py:23-24`、`tools/pre_push_gate.py:47-49` 直接导入私有 `_bounded_process`；`source_catalog/cli.py:544-550` 改写 `subparsers._choices_actions`；`automation/store.py:1303,1321` 嵌入 `if job.job_type == "source.narrative_*"` 反向业务耦合；`scripts/` 仍混存 100+ 历史遗留脚本（如 1,330 行 `scripts/llm_client.py` 与硬编码个人路径 `scripts/run_downloader.py:205`）。
2. **代码质量与硬编码**：
   - **[P0]** `source_query_cli.py:22,47` 与 `official_source_cli.py:21,39` 的 `_MAX_REQUEST_BYTES` 未生效（无界 `stdin.read()`），另有 6 个 CLI 同为无界读取。
   - **[P1]** `config/source_acquisition.yaml:12,22,25,41,44` 硬编码 Windows `.venv/Scripts/python.exe` 与邻仓路径；`acquisition_config.py:75,80-92` 硬编码三市场；`pyproject.toml:110` `mypy` 设 `follow_imports = "skip"`；`narrative_business_meaning.py:19-117,255-267` 内嵌双语领域词表正则；`adapter_process.py:430` 按字符串比对异常类名；10+ CLI 复制粘贴 `_JsonArgumentParser`/`_write_json_line` 模板代码；`runtime_config.py:464` 硬编码 `"~/company-wiki"`。
3. **日志体系与历史错误固化**：
   - **[P0]** `runtime_feedback.py:120,341` 与 `runtime_trace.py:85` 显式传 `warn_on_stderr=False`，`diagnostic_logging.py:35-40` `doRollover` `except OSError: pass`，日志写盘失败静默归零。
   - **[P1]** 3 个 console script（`source_contract/cli.py:143`、`identity_cli.py:71`、`transcript_import_cli.py:238`）捕获异常返回 exit 1/2 但不调 `record(..., error=exc)`，丢弃堆栈；`scheduled_reading.py:10` 缺 `@runtime_feedback.entry`；`triage_diagnostic.py:23-43` 将非白名单自定义异常全部压扁为 `"OwnerException"`；83 处 `from None` 无前置日志（含 `_bounded_process.py:112`、`source_stream_cli.py:188`、`automation/store.py:998`）；`dayu_cli_adapter.py:263,273` 嵌入未脱敏 `cli_stderr[-3000:]`。
   - **历史缺陷 CI 锁定缺口**：Windows `conhost.exe`、`os.link` WinError 5、`triage_diagnostic` 非内建异常、`test_narrative_runtime_e2e.py` AUTO 崩溃恢复、日志写失败告警 均未在 `ci.yml` 中真正执行。
4. **E2E 测试与 CI**：
   - **[P0]** `.github/workflows/ci.yml:33,67,82` 仅 `ubuntu-latest`，跳过全部 `tests/e2e/`（仅 ruff 扫描）、跳过 `tests/integration/test_narrative_runtime_e2e.py`（2,313 行仅 ruff 扫描）、跳过 ~250/285 契约文件；`source-system.yml:5-15` 不因 `src/**` 变更触发。

### 模块 2：`filing-fetch`（FF，`main@4dd4e13ec`）
1. **解耦与封装**：
   - **[P0]** `pyproject.toml:1-22` 缺 `[build-system]`/`[project]`/`[project.scripts]`/`requires-python >=3.11`（14 处 `sys.path.insert`）；`scripts/ff_t3_receipt.py:350-379` 通过 `exec_module` 直接执行 `tests/test_e2e_download.py`。
   - **[P1]** `scripts/fetch_filing.py` 2,095 行巨石（`resolve_filing` 257 行、`main` 240 行）；100 处延迟导入；`ff_short_feedback.py:139-140` 运行期修改全局 `os.environ.pop`；`ff_provider_cause.py:91-178` 手工复制 CWP 错误码字典；`ff_company_wiki_connection.py:89-93` 注入邻仓 `PYTHONPATH`；`tests/test_e2e_isolated_wiki.py:32,46` 直导 CWP 私有 `CatalogOperationLock`，`isolated_wiki.py:247` 复制生产 YAML。
2. **代码质量与硬编码**：
   - **[P1]** `scripts/ff_scheduled_windows.py:208-212` `subprocess.run` **缺 `timeout=`**；`ff_scheduled_refresh.py:84`/`ff_job.py:60`/`ff_configuration.py:30` 无界读取 stdin/文件；`fetch_statements.py:122`/`ff_job_runner.py:195`/`fetch_filing.py:2067` 输出未脱敏 `str(exc)`；`fetch_filing.py:1415,1875` 保留 3 个死 `pause_worker` 参数；`quality.yml:26` `mypy` 仅查 2 个文件；`isolated_wiki.py:223` 清理吞 `PermissionError`。
3. **日志体系与历史错误固化**：
   - **[P0]** `scripts/ff_job_store.py:348-355` 作业日志无轮转、无脱敏、无锁；`ff_runtime_log.py:90-96,134-142`、`ff_runtime_feedback.py:46,150`、`ff_short_feedback.py:128` 写失败静默吞错零 stderr 告警。
   - **[P1]** `ff_process_transport.py:145,153` `from None` 前无日志（丢 `winerror`）；`fetch_filing.py:432,1814` 与 `transcript_companion.py:143,165` 缺结构化堆栈日志。
   - **历史缺陷 CI 锁定缺口**：双 `DEVNULL` 修复测试 `test_s1_windows_tick_logging.py:48,122,138` 因 `@skipif(nt)` 在 Ubuntu-only CI 全部跳过；T3 限额未入离线 CI。
4. **E2E 测试与 CI**：
   - **[P0]** `quality.yml:9,53` 仅 Ubuntu 且硬编码 55 文件 `CI_TESTS`，排除 `test_e2e_isolated_wiki.py`、`test_du11_transcript_reuse_e2e.py`、41 例离线矩阵和 `host_assumption_guard.py`；且 `test_e2e_isolated_wiki.py` 与 `test_e2e_download.py` **100% 仅测旧 schema 1.1，零 schema 2.0 覆盖**！

### 模块 3：`earnings-transcripts`（ET，`main@672ed1012`）
1. **解耦与封装**：
   - **[P0]** 无 `pyproject.toml`（5 处 `sys.path.insert`）；`tools/run_request_budget_e2e.py:25-26,105-118` 生产工具导入 `tests.*` 并 monkey-patch 标准流；**实时线上 `NameError`**：`reader.py:21` `__TEMPLATE_FILE` vs `:36` `_TEMPLATE_FILE`。
   - **[P1]** 3 个巨石：`transcript_feedback.py`（2,118L，含全局 `_ACTIVE_RECORDER:1613`）、`scraper.py`（1,949L）、`transcript_api.py`（1,425L）；公开 `main()`（`scraper.py:1838`、`transcript_tool.py:193`）暴露 5–9 个 `_private` 测试注入参数；`retrieval_worker.py:57-72` 允许从请求 JSON 任意 `importlib.import_module`；`retrieval_runtime.py:317-323,386-409` 无 `CREATE_NO_WINDOW` 且无 Job Object 泄漏孙进程；`scraper.py:749-757` 无 `fsync` 且存在 `exists()` TOCTOU；`translate.py:72` 裸锁依赖 `atexit`。
2. **代码质量与硬编码**：
   - **[P1]** `config.yaml:49-51` 过时 FMP `/api/v3/` 与 `transcript_api.py:326` 硬编码 `/stable/` 矛盾；`config.yaml:107,140-152` 硬编码微软产品词（`Copilot`/`Azure`/`GitHub`/`LinkedIn`）；`translator.py:99-128,148,192` 硬编码 URL/模型、静默回退 Google、用 MD5 做缓存键；`config.py:17` 无配置校验；仓库零 `ruff`/`mypy`。
3. **日志体系与历史错误固化**：
   - **[P0]** `scraper.py:249` `log.propagate = False` 导致 `retrieval_runtime`/`transcript_api`/`translator` 永远不写入 `logs/scraper.log`；`translate.py:68` 未传 `log_file` 零文件日志；`reader.py:114` 空 `log_message`；`runtime_logging.py:48-65` `warn_on_failure=False` 写盘失败零 stderr 告警；`translator.py:236` 与 `translate.py:51` 记录未脱敏异常且缺 `exc_info=True`。
   - **[P1]** `retrieval_diagnostics.py:137-140` `WorkerStderr._drain` 仍用 `_BUILTIN_ERRORS.get` 丢弃自定义/库异常类；`:104-105` 丢弃被抑制的 `__context__`。
   - **历史缺陷 CI 锁定缺口**：启动失败零请求、崩溃 stderr 保留、`-`/`<frozen>` 帧正则、并发半份快照、manifest 失败退出码、Windows 弹窗/孙进程、`reader.py` 崩溃 **全部未在 `ci.yml` 执行**！
4. **E2E 测试与 CI**：
   - **[P0]** `.github/workflows/ci.yml:10,27-36` 仅 Ubuntu Py3.10、无 ruff/mypy、仅跑 **4 文件 + 7 单测**，跳过 `test_s1_*`/`test_s2_*`/`test_f4_ordinary_failures.py`(1,468L)/`test_batch_runtime.py`(1,266L)/`test_runtime_contract_isolation.py`/`test_reader.py`；且现有 batch E2E 靠 `_retrieval_launcher` 内存伪造响应，未走真实本地 HTTP/TCP。

### 模块 4：`StockInfoDLSimple`（SID，`v2-clean-rewrite@5c6560502`）
1. **解耦与封装**：
   - **[P1]** 无 `pyproject.toml`（`main.py:31` `sys.path.insert`，`runtime_steps.py:49` 硬读 `main.py`）；`company_wiki_adapter.py:296-303` 与 `adapter_cli.py:131` 残留旧 `StockDownloader` 耦合与死 SPA 辅助函数；`orgid.py` (`requests`+Playwright) 与 `cninfo_api.py` (`urllib`) 两套 HTTP 栈并存；`feedback_publish.py`（964L）、`cninfo_api.py`（921L）、`downloader.py`（805L）、`adapter_cli.py:_main`（327L）过载；3 处差异语义的异常链提取器；`tests/e2e/official_e2e_test.py:69` 残留无效 V1 导入 `src.data.mapping`。
2. **代码质量与硬编码**：
   - **[P0]** `src/cninfo_api.py:422-424` 无预算 `fetch_pdf` 缺 `Content-Length` 截断校验；`:487-489` 先 `unlink` 再 `replace` 非原子；`feedback_files.py:40` 缺 Windows `WinError 5/32` 重试，`storage.py:38`/`progress.py:53` 非原子无锁写。
   - **[P1]** 6 文件分散硬编码 CNINFO URL/域名；`adapter_cli.py:103` 硬编码 `max_pages=5` 忽略配置；`cninfo_report_metadata.py:20-47` `20\d{2}` 漏 1990s 年报且非 Q1 默认 Q3；`config.py:18-45` 缺显式 `--config` 时静默回退默认且 5 个配置键为死配置。
3. **日志体系与历史错误固化**：
   - **[P0]** `src/feedback_owner.py:437-462` 零轮转日志且吞 6 类异常为静态 `"sid_feedback_action_rejected"`；`main.py:479-497` 挂文件日志晚于 `parse_args`/`load_config`（启动期崩溃无文件日志）；`feedback_publish.py:915` CLI 零文件日志；27 处 `log.error/warning` 缺 `exc_info=True`；11+ 处静默 `except Exception`（`browser.py` 8 处、`orgid.py`、`cninfo_api.py`、`feedback_owner.py`）。
   - **历史缺陷 CI 锁定缺口**：`.github/workflows/ci.yml:11,26-36` 跳过 `test_cninfo_api.py`（`secCode`/UTC+8/429）、`test_downloader.py`（部分下载报完成）、`test_company_wiki_adapter.py`、9/10 `test_provider_error_contract.py`、15/16 `test_f4_start_input.py` 及全部 Windows 路径/锁测试。
4. **E2E 测试与 CI**：
   - **[P0]** 仅 Ubuntu + 硬编码 7 文件+2 用例；adapter CLI 测试多为进程内 `monkeypatch`；`official_e2e_test.py` 依赖外网且含坏 V1 导入。

### 模块 5：`revenue-forecast`（RF，`origin/main@782cfd9a`，主仓 `d62fca9a` 分叉）
1. **解耦与封装**：
   - **[P0]** `scripts/rf_job_facade.py`（1,512L）将 `Deployment`/`JobStore`/`SubprocessStageRunner`/`JobFacade` 全合一，更把测试替身 `SimulatedProcessDeath:114` 与 `FakeStageRunner:623-679` 嵌在生产源码！
   - **[P0]** `report_catalog*` 仍存在跨文件私有访问（`catalog._read_json`/`_index`/`_read_artifact`/`_validate_*`/`_entries`/`_source_refs`、`store._creation_lock`/`_require_job_id`、22 私有导入、19 私有属性）与延迟导入环；`rf_job_facade.py:57 <-> rf_job_feedback.py:148` 运行时环；`revenue_core.py` 依赖底部 `E402` 重导出与回调技巧（被 `test_module_boundary_closure.py:89` 固化）；无 `pyproject.toml`（18 处 `sys.path.insert`）；`revenue_report.py` 2,137L（`_validate_forecast_output` **995 行**！）、`targets.py:118` 681 行。
2. **代码质量与硬编码**：
   - **[P0]** `tools/pre_push_gate.py:78-153` 仍为硬编码 75 项 `CI_TESTS` 元组，`mypy` 仅扫 5 文件（`:186-188`）。
   - **[P1]** `tools/slo_probe.py:25-38,110` 硬编码 `"紫金矿业"` 2025 且 `:110` 伪造 `bundle = exact[:]`；`cwp_catalog_status.py:51-54` 脆弱英文前缀匹配；`report_catalog.py:953-1109` 与 `research_publication.py:433` 硬编码一次性 W09 / Q3-2026 历史路径；4 份重复 `assert_pathless`、6 份重复严格 JSON 解码、3 份重复原子写；`release_readiness.py:87` `stderr=DEVNULL`；本地主仓 `main@d62fca9a` 与 `origin/main@782cfd9a` 严重分叉且堆积 26 个 worktree。
3. **日志体系与历史错误固化**：
   - **[P0]** `scripts/contracts/document.py:1210,1258,1316-1325` 宽泛 `except Exception` 零日志将引擎代码 Bug 吞成用户输入校验错。
   - **[P0]** 仅 4/20+ CLI 挂 `@observed_entry`（16+ CLI 零轮转日志）；`rf_local_diagnostics.py:72-96` 锁忙（`:77`）或 IO 错（`:95`）静默丢日志且无 stderr 告警、无脱敏、缺 `attempt_id`/`code_version`/`input_ref`；`rf_feedback_outbox.py:109-124` 双写失败无 stderr 兜底；`company_wiki_source_reader_v2.py:201` `from None` 无前置日志；`filing_fetch_client.py:277-298` 三表分支丢 stderr；`compare_cli`/`rf_job_cli`/`rf_job_feedback` 吞异常无本地堆栈。
   - **历史缺陷 CI 锁定缺口**：`origin/main` 的 `windows-lifecycle` 已覆盖 4 个生命周期文件，但 `test_zr902_daily_schedule.py`（SYSTEM 任务）仅跑 Linux，`CI_TESTS` 硬编码风险与 `contracts/document.py` 吞引擎错均未锁定。
4. **E2E 测试与 CI**：
   - **[P1]** `FakeStageRunner` 使大量作业测试绕过真实子进程；缺真实双失败（SQLite + 日志不可写）及 `contracts/document.py` 内部异常穿透 E2E；`conftest.py` 需默认全局隔离 `LOCALAPPDATA`/`RESEARCH_FEEDBACK_*`。

### 模块 6：`revenue-forecast-audit`（Audit，`main@9e9e98096`，无远端）
1. **解耦与封装**：
   - **[P0] 实时 `NameError`**：`skills/revenue-forecast-audit/scripts/feedback_owner.py:187` 调用已删函数 `_capture_events(...)`（应为 `select_capture_events`）。
   - **[P1]** 无 `pyproject.toml`（16 处 `sys.path.insert` + 测试遍地 `spec_from_file_location`，逼迫 `financial_measure_evidence.py:542` 写 `hasattr` 鸭子类型）；`tools/adoption_replay_support/` 存在 6 文件顶层环；5 个 >1,000 行巨石（`audit_run.py` 1,361L、`pool_progress.py` 1,339L、`coverage_observations.py` 1,136L、`financial_measure_evidence.py` 1,112L、`summary_review_packet.py` 1,059L）。
2. **代码质量与硬编码**：
   - **[P1]** `tools/sync_skill.py:12-13,66-94` 仅硬编码 `.claude`/`.agents`（遗漏 `.gemini/config`/`.codex`）且从不检测目标目录残留孤儿脚本；4 处原子写（`audit_run:77`、`audit_delivery:74`、`pool_progress:1109`、`sync_skill:62`）全缺 Windows `os.replace` 重试；`20\d{2}` 正则漏 1990s、`USD/HKD/CNY` 漏欧日元、`coverage_observations.py:58` 硬编码 W08 专用 schema 名；`require`/`SCALES` 等工具在 8+ 脚本复制粘贴。
3. **日志体系与历史错误固化**：
   - **[P0]** 11+/14 CLI（`audit_contracts.cli_main` 所辖 7 个 CLI、`financial_measure_*`、`numeric_audit`、`rf_workflow_index`、`sync_skill`）**零轮转日志**；`audit_run.py:1317` 仅捕 4 类异常导致 `RuntimeError`/`sqlite3.Error`/`AttributeError` 漏记 `runtime.log`；`feedback_owner.py:354` 把 `{"error": ...}` 打到 `stdout` 且剥除消息；`audit_diagnostics.py:11-16` 吞 rollover 错且自身不脱敏；`run_pool_progress_e2e.py:218` 双 `DEVNULL`。
   - **历史缺陷 CI 锁定缺口**：本地虽有 830 个单测，但**零 CI 工作流、无远端、无预推钩子**，且零测试覆盖 `feedback_owner.py replay` `audit-capture`（放行了实时 P0 `NameError`！）。
4. **E2E 测试与 CI**：
   - **[P0]** 全仓无自动化 CI；`run_pool_progress_e2e.py` 脱离 `unittest discover` 且用双 `DEVNULL`；缺少串联 `init → execution_request → audit_run capture → document_status_join → review_protocol → financial_measure_evidence → feedback_owner reconcile/replay` 的全链子进程 E2E。

### 模块 7：`StockWiki`（`master@0fbaf7ce3`，无远端）
1. **解耦与封装**：
   - **[P0]** 严重绕过 Store 封装（全仓 **66 处 `sqlite3.connect`**、**290 处私有导入**、**34 处外部私有属性**）：`quick_scan_query.py:110` 以读写模式直连 SQLite；`quick_scan_identity.py:151` 裸写 3 表 JOIN；`security_id_normalization_store.py:79-95` 与 `public_company_assessments.py:233-257` 子类化 Store 只为覆写私有 `_connect()` 执行外部 SQL；`quick_scan_store.py:402` `_save_prepared()` 违反“调用方持事务”文档自行 `commit()`。
   - **[P1]** 3 个运行时 SCC（`identity_*`/`quick_scan_analysis`、`dashboard_research_binding_*`、`news`/`news_fetch`）；`tests/test_f05_module_api_boundaries.py:115-138` 允许 3 向循环且仅扫描 `quick_scan_*.py`（盲区含 2,565 行 `public_company_assessments.py`、`ui.py`、`dashboard_onboarding.py`）；`ui.py:47` 跨模块导 4 个私有函数；根 CLI 存在 10 处 `sys.path.insert`。
2. **代码质量与硬编码**：
   - **[P0]** 未转义 SQLite URI 缺陷仍在产：`dashboard_onboarding.py:145`、`quick_scan_identity.py:151`（`#`/`%`/`?` 静默错库）；`security_id_normalization_store.py:71`、`quick_scan_observations.py:212` 缺 `.resolve()`。
   - **[P1]** `stockwiki/paths.py:11` 硬编码个人路径 `C:\Users\郑曾波\Projects`；`dashboard_onboarding.py:502` 死三元分支；`quick_scan_store.py:404-415` 连续 3 块重复 `if`；`ui.py:55,255` 硬编码端口 `8765` 与无界 POST 读取（OOM 风险）；`check_c06_interop.py:15` 硬编码旧 IQS SHA；`scripts/checks.py:48-76` 硬编码 `SHORT_TESTS`；堆积 31 个 worktree。
3. **日志体系与历史错误固化**：
   - **[P0]** `cli.py`/`ui.py`/`quick_scan_dashboard_cli.py`/`quick_scan_query_v2_cli.py`/`feedback_owner.py` 全缺轮转日志；`ui.py:168,249,251` 静音访问日志且未捕获异常返 HTTP 400 泄漏裸 `str(exc)`；**82 处 `from None` 无前置日志**（仅 `public_company_assessments.py` 就占 **26 处** + 6 处静默吞错）；`documents.py:391` 静默返 `None`；`llm_usage_ledger.py:137,155` 缺 `exc_info` 且静默跳坏行；`runtime_feedback.py` `unavailable_detail()` 漏接 2 个 CLI；`feedback_owner.py:29-33` 缺 `CREATE_NO_WINDOW`。
   - **历史缺陷 CI 锁定缺口**：跨库非原子提交（仍在产！）、`#`/`%` SQLite 路径（仍在产！）、Windows 轮转日志并发丢行、Git 弹窗、复本重投归档破坏、死三元分支 **全部未在有效 CI 中执行**（无远端 + `ci.yml` 仅 Ubuntu `SHORT_TESTS`）。
4. **E2E 测试与 CI**：
   - **[P0]** 无远端仓库；`ci.yml:16,33` 仅 Ubuntu + `SHORT_TESTS`，跳过 7/10 `test_runtime_feedback.py`、几乎全部 `b34_id_normalization/` 与全部 `tests/e2e/*`。

### 模块 8：`invest-quick-scan`（IQS，`origin/master@3094c5f7`，主仓停在 `50fe2b1`）
1. **解耦与封装**：
   - **[P0]** 无 `pyproject.toml`；**145 个顶层 `scripts/*.py` `sys.modules[__name__]` 双身份垫片** + 6 处 `sys.path.insert`；`iqs_temporal_vendor/legacy_oracle.py:2-8` **仍在直接跨仓导入 `stockwiki.quick_scan_freshness`**（因 `test_dashboard_module_boundaries.py:202` 仅扫 6 文件而漏检）；`tests/test_company_scan_native_e2e.py:48-72` 注入 StockQA 路径并导入其内部模块与私有 `tests.*` 夹具。
   - **[P1]** 5 个 >950 行 workbench 巨石（`dashboard_execution.py` 1,382L、`dashboard_prepare.py` 1,241L、`dashboard_job_facade.py` 1,206L、`dashboard_service.py` 1,199L、`dashboard_batches.py` 975L）；280 处延迟导入；`dashboard_service.py:819-821` 用浅拷贝 `copy.copy(self)` 共享可变子服务。
2. **代码质量与硬编码**：
   - **[P0]** `dashboard_jobs.py:156-168` **80ms 魔数锁重试（`8 × 10ms`）后静默 `break`**，把失败作业永久困在 `'preparing'`！
   - **[P1]** `scripts/iqs_scan/tools/status_report.py:83-85` 硬编码个人路径 `C:/Users/郑曾波/Projects/iqs-...`；`dashboard_service.py:109` & `open_dashboard.py:138-141` 硬编码邻仓路径与冲突默认端口（`8765` vs 生产 `8766`）；`dashboard_prepare.py:31` 硬编码 `DEFAULT_PACKAGE`；`thin_scan.py:35-54,79` 硬编码日期 `"2026-10-18"` 与 50 处硬编码模型/28 处硬编码 URL；`provider_transport.py:48` 无界 `response.read()`；主仓停滞于特性分支且堆积 18 个 worktree。
3. **日志体系与历史错误固化**：
   - **[P1]** `runtime_log.py` 具备带锁轮转基础，但全仓仅 1/321 文件用 `logging`、78/79 `__main__` 缺日志接入；`runtime_feedback.py:142-168` 剥除全部异常消息导致 HTTP 500 难辨原因；`open_dashboard.py:51,168,194` 静音访问日志、缺 `CREATE_NO_WINDOW`、启动失败零堆栈；**52 处 `from None` 无前置日志**；`dashboard_http.py:146` 传 `error=None` 丢解析异常。
   - **历史缺陷 CI 锁定缺口**：80ms 锁丢失败态仍在产；`IncompleteRead` 与同阶段多题去重缺专项回归测试；`open_dashboard.py:168`/`run_tests.py:134` 仍缺 `CREATE_NO_WINDOW`；全部 Windows 场景无 CI。
4. **E2E 测试与 CI**：
   - **[P0]** `.github/workflows/quality.yml` 仅 Ubuntu 且只跑 **7 文件 + 1 单测**（跳过 148+/156 文件，含 `test_producer_pipeline_e2e.py`、`test_dashboard_http.py`、`test_thin_scan_search.py`）；`suites.json` 仅 1 个离线 E2E 且高度 mock，5 个 native E2E 需 4 个外部仓环境变量才运行。

### 模块 9：`investment-dashboard`（Dashboard，`release-de59feed@de59feed`，4 路分叉）
1. **解耦与封装**：
   - **[P1]** `backend/dashboard/application/service.py:132-204` 用 **37 个单行 `lambda` 闭包**包装 `self.<method>` 塞入 `OperationBindings`——仅隐藏 `.__self__` 的包装技巧，`DashboardService` 仍为 629 行中心巨石。
   - **[P1]** `adapters/identity.py:155` 直接调 `self._fallback._read(...)`；`adapters/research.py:72-75` 延迟构造 `StockWikiIdentityAdapter` 绕过 DI 且丢失 fallback 工作区；`adapters/iqs/{identity,quickscan,universe}.py` 跨文件导 `._shared._*`（全仓 35 私有导入、21 文件 adapters 环）；`adapters/iqs/quickscan.py` 1,082 行巨石；`scripts/f2_dash_feedback_sample.py:28-42` 导入 `tests` 私有 `_owner_stub`；`scripts/feedback_owner.py:158,219` 绕过存储层直连 SQLite；前端 `Documents.tsx:4,41` 跨 feature 直导 `../research/citation-binding`；`handoffs/` 目录残留 9 处跨仓内部导入脚本。
2. **代码质量与硬编码**：
   - **[P0]** **4 路版本分叉**（`main@fd4d62d` / `origin@41ddcf6` / `release-de59feed@de59fee` / PWF `fcd464e`，前端编译产物哈希不一致）+ 34 个 worktree；`transport/http.py:469-483` 缺失 `apps/web/dist` 时静默降级为全站 404；`main.py:52-55` 吞 `adapters.factory` `ImportError` 返空端口；`main.py:67` `--data-dir` 为文件时静默写回真实用户 `Path.home()/.investment-dashboard`！
   - **[P1]** 多文件硬编码超时/限额/端口及前端中文报错文案；`m7_screens.py:30` 脆弱 `parents[4]` 路径；`playwright` 未声明进 `pyproject.toml`；前端 `Overview.tsx:140` 漏传 `openDestination` 丢返回上下文、`ScreenBuilder.tsx:58` 误比对快照 ID。
3. **日志体系与历史错误固化**：
   - **[P0]** `request_feedback.py:345-368` (`_RuntimeLog`) 每请求开关 `RotatingFileHandler` ~5 次，仅靠进程内 `threading.Lock`，**无跨进程文件锁、无 Windows `PermissionError` rollover 保护**；`main.py`/uvicorn/`cwp_stream`/`quickscan` 无轮转文件日志。
   - **[P0]** **幽灵 `correlation_id` + 前端丢弃**：`http.py:317` 在旁路写前即输出 `X-Dashboard-Correlation-ID` 头、`main.py:89` 写失败仍印 `correlation_id`；前端 `OriginalPreview.tsx:37-41` (`previewFailure`)、`<Load>` (`components.tsx:26`)、`api.ts:80,106-108`、`capabilities.ts:46` 丢弃或不展示 `correlationId`！
   - **[P1]** `adapters/common.py:23-24` `fail()` 无 `cause` 参数全适配器丢异常链；`cwp_stream.py:115-136` 未调 `child_result()` 丢流式子进程退出码/stderr + 7 处静默吞错；`service.py:353,529,537` 吞 `OwnerPortError`；`http.py:346` `from None` 丢 ASGI 堆栈；`feedback_owner.py:283` 吞错返 exit 0 零日志。
4. **E2E 测试与 CI**：
   - **[P0]** `pyproject.toml:27` `testpaths = ["tests/unit", "tests/integration"]` 静默排除 `tests/test_http_failure_feedback.py`、全部 `tests/adapters/` 与全部 `tests/e2e/`；`feedback-contracts.yml` 仅跑 3 后端 + 3 前端文件（跳过 `typecheck`/`npm run build`/Playwright/全部单元测试）；10 个 `tests/e2e/m*/` 重复造服务启动器且仅跑 `synthetic` 模式；私有仓 CI 结果未获外部核验。

### 模块 10：`StockQAbyLLM`（StockQA，`origin/master@86f633d8`，主仓停在 `a3c2c72`）
1. **解耦与封装**：
   - **[P0]** **全生态头号巨石与巨环**：`src/utils/quick_scan_work_store.py` **7,085 行（104 个公开方法、27 版混合迁移）**、`llm_runner.py` **3,687 行**（`_run_single_company` **883 行**！）、**23 文件 `quick_scan_*` 运行时巨环** + **384 处延迟导入**。
   - **[P0]** **教科书级伪解耦技巧**：`quick_scan_work_store.py:6901-7085` 将 17 个底层 SQL/事务私有函数改名别名成公共 API（`api_work_store_* = _*`）并重复声明 `MODULE_API_PROTOCOL` 两遍（`llm_client.py:1926-1955` 同病）；`test_quick_scan_module_boundaries.py:23-45,233` 豁免 **21 个模块**直连 SQL 与全局 `sqlite3.connect`；`ReadOnlyWorkView(QuickScanWorkStore)` 继承写类靠 `__getattribute__` 黑名单封写；`WeakKeyDictionary` 隐身句柄 + 9 个全局 `ContextVar` + `copy.copy(self)` 改私有字段；`main_with_llm.py:17` & `quick_scan_shared_company.py:136` 注入 `sys.path`。
2. **代码质量与硬编码**：
   - **[P1]** 30 处硬编码模型/15 处硬编码 URL（`llm_client.py:115-212,1301-1433`、`quick_scan_search_policy.py:49-52`）；`max_output_tokens=8192` 在 5 处重复；6 处硬编码 CWD 相对状态文件名；硬编码超时/租约/截断帽；`async_llm_provider.py:79,102` 过时 `asyncio.get_event_loop()` 与裸 `raise Exception`；`qa_engine.py:1034` 非原子写最终结果；`config_manager.py:71-87` 丢 `from e`；`quick_scan_owner_research.py:91-92` 连续重复条件；`pyproject.toml:15` 占位符作者。
3. **日志体系与历史错误固化**：
   - **[P0]** 11/15 CLI 零轮转日志；`logger.py:588` 默认向 **`sys.stdout`** 打控制台日志（逼迫 6 个 JSON CLI 套 `redirect_stdout(sys.stderr)`）；`quick_scan_owner_research.py:28,475` 与 `work_decision_authority.py:28,165` 用原始 `logging.getLogger(__name__)`，撞上 `propagate=False`（`logger.py:561`）进黑洞；`logger.py:372,407` **2000 字符头部截断**直接砍断堆栈尾部异常类且漏脱敏 URL userinfo/`ghp_`/`AIza`。
   - **[P1]** `llm_runner.py:1686-1689` **仍静默吞坏 checkpoint 为 `None`**；`llm_client.py:1640,1876` 19 处 `from None` 无前置日志；3 个子进程调用点（`owner_refresh:200`/`refresh_consent:148`/`subject_owner:64`）丢弃已捕获 `stderr`；60 处 `logger.error/warning` 缺 `exc_info=True`；`llm_runner.py:2676` 漏传 `run_id`/`attempt_id`；`async_llm_provider.py:508` 吞异常返 `[]`。
   - **历史缺陷 CI 锁定缺口**：Bearer 脱敏测试（`test_q05_content_boundary.py`）、9/10 `test_execution_failure_diagnostics.py`、坏 checkpoint 吞错、3 处子进程 stderr 丢弃、全部 Windows `msvcrt`/junction 测试 **均未在默认 CI 执行**；`test_owner_refresh_charge_boundaries.py:81,162` 仍残留旧 `_environment={}` 假替身。
4. **E2E 测试与 CI**：
   - **[P0]** `ci.yml` 仅 Ubuntu Py3.10 跑 `DAILY_TEST_TARGETS`（跳过 ~3,500/3,707 用例，含全部 25 个 `test_external_context_cli_e2e.py` 子进程崩溃/强杀恢复测试与 `test_live_wal_refresh_readers.py`）；`test_quick_scan_cli.py:379` 进程内 `Mock()` 替换 `http_client_manager` 跳过真实 TCP/HTTP 帧。

### 模块 11：`industry-research`（IR，`origin/main@77f3c7dd5`，主仓停在 `a055204`）
1. **解耦与封装**：
   - **[P0]** 无 `pyproject.toml`/`requirements.txt`（7 文件重复 `try/except ImportError` 双路径黑客）；**实时静默丢数据 Bug**：`deepseek_client.py:603` 输出 `"evaluation_basis"` vs `report_generator.py:596` 读取 `"recommendation_basis"`！
   - **[P1]** `tools/quick_scan_client.py` 2,240 行（占全仓 41%），且纯离线子命令（`summarize`/`render-section`/`audit-section`）仍强依赖 `--config` + `owner_root`（`:2123,2166`）；`install_reporting_tools.py:8-19` 硬编码安装列表遗漏 `feedback_owner.py`/`config.yaml`/`checklist.md`/`modules/`/`templates/`；`report_generator.py:115-152` 手写脆弱 YAML 解析器并复制 53 个行业硬编码表（`:685-696`）。
2. **代码质量与硬编码**：
   - **[P0]** `config.yaml:8,18-26`、`modules/deepseek-api.md:37,108-109`、`modules/report-generation.md:10,327` 硬编码个人路径 `C:/Users/郑曾波/...`！
   - **[P1]** `deepseek_client.py:73-74,122-147` 硬编码 URL/模型/重试睡眠/截断帽且不读 `config.yaml` 或 env；`--model`（`:660`）为 100% 死参数；6 处复制粘贴非原子写且 `--output out.json` 无目录崩溃；`report_generator.py` 多处静默截断证据列表（违背 R7）+ 死变量 `categories:401`。
3. **日志体系与历史错误固化**：
   - **[P0]** 0/10 业务文件用 `logging`；`native_feedback.py:248-266` 每事件开关 `RotatingFileHandler` **无跨进程文件锁**（Windows 轮转竞态）且忽略重定向路径；`feedback_owner.py:313-315` 零日志抹除 6 类异常为静态串 + 4 处静默吞错；`deepseek_client.py` 20+ 处 `print` 把全部报错打到 `stdout`；7 处 `from None` 无前置日志、7 处丢 `from exc`。
   - **历史缺陷 CI 锁定缺口**：技能安装器同步一致性（`install_reporting_tools.py`）零自动化测试；`owner-contracts.yml` 仅跑 7/15 文件且仅 Ubuntu（私有仓未验）。
4. **E2E 测试与 CI**：
   - **[P1]** `test_deepseek_boundary.py:38-91` 因 `deepseek_client` 硬编码 URL 需 54 行 `runpy`+`socket` 劫持；缺少其余 5 个 DeepSeek 模式、`deepseek_client → report_generator` 端到端契约、强杀恢复、洁净技能安装及 Windows 轮转并发 E2E。

### 模块 12：`MeetingConverter`（MC，`master@7b83fe6f7`）
1. **解耦与封装**：
   - **[P1]** `core/feedback.py` 1,487 行（占全仓 31%）混合 5 项职责并持全局可变注册表 `_RECORDERS`/`_LAST_RECORDER`/`_PROCESS_RUN_ID`；3 份重复异常链提取器（`engines/fallback.py:20`、`core/feedback.py:286`、`engines/mimo.py:53`）；`pyproject.toml:3,12-18` 用已弃用后端 `setuptools.backends._legacy:_Backend`、把 `pytest` 放进运行期 `dependencies`、缺 `[project.scripts]`；顶层平铺脚本 + `company_manager.py` 非原子写且报错返回 exit 0；注：`isinstance(engine, FallbackEngine)` 已正当改为 `EngineEventSource` 协议。
2. **代码质量与硬编码**：
   - **[P0]** `audio_utils.py:30-45` `get_audio_duration` 调 `ffprobe` **未检 `returncode` 且无 `timeout`**（卡死永挂）；`transcribe.py:173-188` 配置非法时回退 `normalize_config(overrides)` 跳过 `validate_transcription()` 且静默丢弃翻译配置。
   - **[P1]** `Config.translate_batch_size` 为死字段；`engines/mimo.py:33,106,182`、`whisper.py:22`、`audio_utils.py:14,115`、`translator.py:23-35,91` 硬编码模型/重试/超时/参数；`translator.py:50` 用非确定性加盐 `abs(hash(right)) % 100000`；`company.py:17-40` 硬编码 6 家公司兜底；`core/output.py:131` 缺 `os.fsync()`；`core/local_diagnostics.py:110` 线程不安全地修改全局 `_LOGGER`。
3. **日志体系与历史错误固化**：
   - **[P0]** `transcribe.py:127-131` `basicConfig(stream=sys.stdout, format="%(message)s")` 将全部运行日志与 `core/feedback.py` 旁路故障告警全部打向 `stdout`（无时间戳/级别/脱敏/轮转），且 `:138,152,181,191,198,218` 把致命错误按 `logger.info` 打印；`feedback_owner.py:319-348` 零日志；`local_diagnostics.py:164` 库调用模式为 no-op；13 处 `logger.error/warning` 缺 `exc_info=True`。
   - **历史缺陷 CI 锁定缺口**：CLI `--engine` 省略保 `config.json` 与 CLI 覆盖优先级缺真实 CLI 回归、`ffprobe` 非零退出缺测试、全部 Windows 原子替换/长路径测试在 Ubuntu-only CI 跳过。
4. **E2E 测试与 CI**：
   - **[P0]** `ci.yml:11,26` 仅 Ubuntu Py3.13 且被 `test_ci_workflow_config.py:79-89` **测试强锁为单作业禁止 OS 矩阵**；`f4_child_runner.py:190,248` 劫持 `load_config` 与 `urllib.request.urlopen`，跳过真实 `config.json` 优先级与真实 TCP/HTTP 断流、真实 `ffprobe`/`ffmpeg` 集成。

## 2026-11-29　Phase 3 继续施工发现

- AUTO 通用事务和叙述账簿此前各自实现相同的写事务启动与回滚。通用完成路径直接判断两个叙述 job 类型。新原生反例约束事务监听器、实际写入回滚和原租约重复完成。
- 终态已存在时表面是只读返回，实际打开写入连接。强制禁止真实写连接后旧入口失败，修正版将预读走现有只读 WAL 快照。最终压缩写仍重复核对同一证据。
- 当前真实 AST 图仍有 16 个循环组件，后续应从真实依赖边厘清模块归属和公开入口，保留原扫描口径。

### 同内容跨实现版本的摘要复用

独立反例只给摘要运行模块添加一行注释。真实本机 HTTP 服务看到两次相同请求，两个 AUTO 库各写入一次预留。实现和 generation 指纹发生变化，原件材料、引用映射输入、实际 HTTP 字节及账本请求摘要均一致。原作业的冷读与原账仍可复查。这与 PR #11 修复的同版本原号恢复是两个行为场景。

复用检查由既有叙述 owner 负责。候选发现可以跨越软件指纹，实际采用需从原来源和已验证的归档沿同一个原请求账本校验。没有原响应的费用不明记录保持原请求与原诊断。跨版本核对使用本地回环和隔离库，断言新请求的实际发送数、费用记录、原归档和真正变化的材料四者各自正确。
### 跨版本复用候选独审

隔离候选 `939e31ab5866471c400af9a4e2e0b403f05dce80` 已复现跨实现同请求零重发以及保留原指针的 503 和强停。独审暂缓并线。实际旧版正常发布会清理指针，且旧工件未存原 AUTO 位置。只从已知原账本核对原验证效果、工件 SHA、实际请求和成功响应，无法定位时保持未证。无关坏账本的迁移异常会影响正常命中，需独立诊断且不中断该来源读取。按范围先取 32 条会藏起较早的已付请求，仓储查询先精确匹配请求摘要。真实原生回归复现无关坏账本阻断和较早的已付工件未被发现。隔离修订 `976307789962e4c44c6391440c23e41db780492f` 把迁移异常留作诊断并在查询中先匹配精确摘要。Windows 38 项通过，含原作业强停、503 及未完成刷新。已完成旧档案的原账定位和锁内目录扫描仍待收口，候选未并线。
### 标准化和原文回放的共同解析所有者

真实生产图回归先抓到 `document_normalization` 门面导入 replay，replay 又在函数体导回门面取解析器。正常运行依赖初始化顺序。将已验证来源的标准化、格式分派和解析身份交给同层的明确所有者。门面只导出既有接口，回放直接依赖同一个解析所有者。原解析版本、正文和定位字段采用原契约。一次解析的官方来源验证用例继续计数实际 HTML 解析器调用。

第一次组合有 341 项通过，生产图还指出门面用相对包语法引入两个内部子模块，产生门面自引用。改成指向两个实际子模块后，冻结回放、PPTX OCR 和生产图定向 54 项通过。两个定向收据保留在 C:/Temp/s6a/norm-import-red.xml 与 norm-owner-final.xml。次要代码质量目标另按原 Phase 3 退出项收口。

## 2026-11-30　Phase 3 恢复验收发现

- StockWiki P3-03B 的迁移保留了两处历史表名解析问题，分别是正常引号/方括号表名报错和普通 sqliteX 表被误排。迁移本身还把坏库报错归类为 schema。三个原生反例均已复现并修正，最终 Windows 88 项和独审通过。回执随 StockWiki 本地 master。
- CWP 迁移 CI 的旧退休断言扫整串 JSON，会把真实 SHA 内的数字误当重复释放。改为核对实际字节差、历史路径和第二次零变更。边界检查以前只知道 catalog_storage 的 reader.py，迁移后的交易在同一个真实 owner 模块遭误报。按既定模块声明读取范围，保留边界扫描与历史基线。
- FF 的宽组合曾超过无窗宿主时限。把洁净安装与三个市场及电话会离线复用分别跑，取得同版证据。物理原件、预算和公开调用形状保持。正式双平台和覆盖 7 项通过。
