# CWP-G14 原件入库并发改造

状态为 SQLite 事务切片本仓实施中，原件互斥切片仍待接入。独立诊断基线为 company-wiki `ca973c26af3634ce7281a89dc13a44c38eaca04d`。根计划在 `docs/plans/ecosystem-quality-audit-2026-11-27/p3-runtime-gate-relaxation.md` 的 CWP-G14。证据及复现放在同目录 [findings.md](findings.md)、[progress.md](progress.md) 与[两连接回归](../../../tests/unit/test_catalog_publication_concurrency.py)。

## 范围与交接

company-wiki 的来源所有者负责。实际写入限于 CWP 原件发布、路径分组注册、源事实恢复、注册事务及相应测试。先由总控明确 G08 的 canonical publication 冻结版本，再从共享基线开短 worktree。G08 所有选中电话会记录的绑定、完整供应商原件、回放和接口保持原义。G10 已有候选不重写，组合时保留已验证本地读预算和唯一源冲突。其余仓库和生产数据不需改动。真实外部下载、收费调用、原件搬迁和技能部署不属于本切片。

| 阶段 | 状态 | 大节点交付 |
| --- | --- | --- |
| A 归因与边界 | 完成 | 公开 ensure、真实原件发布、WAL 控制对照 |
| B1 测试先行，拆开定向和全扫注册中的磁盘观察与 SQLite 发布 | 本地实现通过，待独审 | 保留已有 catalog 锁，独立受验，禁止进入 G08 canonical writer |
| B2 按实际共享资源协调原件写入 | 待总控协调 G08 | 旧版 RED、新版并发、链路恢复、消费方兼容 |
| C 组合复验、独审、并线 | 待 B | 冻结同一提交做跨进程验收、CI、恢复留证、更新根计划 |

## 设计

### 1. 按实际共享资源协调原件写入

- 保留 `SourceAcquisitionService.ensure` 已有 adapter candidate/accession 目标互斥及下载预算。它保护相同目标的下载与费用，下载发生在 catalog 全局互斥以外。锁粒度修复从 `canonical_writer.py::_commit_staged` 开始。
- 一种资源是全局 content SHA 对应的源版本，使用现有 `source_id_for_sha256` 规则。同一字节经不同申报者、同一公司不同别名、不同挂靠或不同 provider 请求仍共享互斥。展示名、文件名、用户请求号以及市场与 ticker 拼接都不能替代。锁顺序需在一个小的 storage owner 接口里确定。
- 另一种资源是解析到同一逻辑根的登记位置/文档组。使用所有者的规范路径身份生成短摘要，Windows 大小写和实际根内 junction 别名必须归并为同一物理目标。这里处理两套请求争夺同一个目标、长路径截断导致的目标命名冲突及显式注册被扫描到同组的情形。发现同一目的地已有不同 SHA 时走既有冲突回执，保留现存原件。
- 日常发布、定向注册与源事实恢复共用一个例程锁规则。可选的组合资源按固定顺序取锁，遇到发现新的必要锁时回到未持锁状态，完整排序重取再校验，禁止注册分支反向索取 acquisition target 锁。优先复用现有 `lock.py::acquisition_mutex` 的跨进程语义、真实超时和强停释放，避免增设人工许可、第二队列和新数据库。锁文件/目录的清理遵循现有 owner/打开句柄规则，禁止从一个进程删除另一个进程的活锁。
- 校验目的地根、原件/临时字节 SHA、原件开读、来源身份、真实时间、费用、未结算处理等沿用原所有者。长文件复制、校验、fsync 和 provenance 发布只需要同源/同位置排它。文件改成源可读要以 catalog 原子登记完成为准。允许同一 SHA 并行取得两个逻辑绑定时，保持既有同字节复用与来源身份/归属冲突规则，禁止给另一个发行人身份冒领同一登记。

### 2. 拆开注册观察和 SQLite 发布

- `registration_scope.register_catalog_sources` 继续复用同一个 `scanner.py` 的适配器、登记与事实写入。定向注册先做受预算约束的文件发现、侧车解码、候选分组、`_observe_file` 哈希/探测和 metadata 分类，生成小的进程内准备结果。避免把整批文档或原文复制到计划文件、队列或额外数据库。
- 启动/结束扫描流水用单独短事务更新。一个真实组的 sources、documents、locations、verified captures、应有的恢复和身份投影在一个短事务可见，异常时同组回滚；`_complete_registration` 的现有事实写入不能先读到另一版声明再临时补写。无条件禁止在 `BEGIN IMMEDIATE` 内 walk、sha、parse、大文件复制、网络、等待另一锁或运行外部程序。当前 `CatalogStore.coalesced_transactions` 可以继续为已经准备好的纯数据库更新分组，不能继续包住公共扫描的全部工作。批量更新仍保留 bounded transaction，不逐份重复重建全局投影。
- 传输到 DB 的观察值至少绑定规范位置、原始文件指纹、源 SHA 和当前目标行版。重放/恢复写入前，在同源锁或短事务里核对受影响版本。如果 detached read 后 DB 或位置有真实冲突，丢弃旧观察并在既有预算内重做或返回明确 `local_observation_changed`。目录 I/O 仍放在短事务外。原件开读的 SHA 核验保留，对外部所有者不遵循本仓锁的修改仍有最终防线。已有 `assertion_service.restore_document_facts` 的状态 pin 与原始观察沿用；`record_source_facts` 也要避免并行两个 patch 丢失一个字段。按当前行完成比较和合并。
- 注意 `identity_candidates.refresh_identity_projection` 也在提交阶段。它仍由 owner 维护。记录实际写入时长、受影响行数与重试原因，优先复用已有每文档 dirty 集。独立回归用同步屏障证明昂贵操作在写事务外。单独记录真实时间预算，避免引入毫秒计时门禁。

### 3. 全扫、已有数据和断点

- 全根 `SourceCatalog.scan` 的缺件调和当前按 `last_seen_run<>run_id` 可能覆盖光顾期间刚提交的定向注册。全扫开头读选定根的既有位置/版本快照，缺件阶段只处理未观察且行未变化的条目，或采用等价按 generation 的 compare-and-set。验证没有凭 snapshot 缺席把刚提交的发行人标 missing。若须先保留现有范围排它，仅明确该维护动作与日常锁的实际共享关系，再收敛维护范围；不能声称保留了全根一致性却让两个不兼容锁协议并存。
- 老版本会继续写一把对新源码资源未知的 `operation.lock`。在正式组合前通过实际 CLI、Worker、计划任务运行版本复验，并明确回滚顺序，不能让两代写者同时运行。已有 captures、canonical paths、扫描流水和数据库保留。诊断可以读工作状态，禁止下载或迁移来获得兼容性。如果同目录发现仍在运作的旧写者，按当前运行协调做调度，不用永久全局锁给新日常路径兜底。
- 使用 existing capture 和 acquisition journal 恢复，按其 ID/内容 SHA 找回原件。区分临时内容写入前、原件替换后仍缺 provenance、已落盘尚未登记、已提交未回告。从隔离 worker 强停，证明每个测试路径有明确阶段、每个结果可冷读、原件不被错误认领或删除、下载/费用不重复。共享选中记录绑定也在组合复验范围。恢复失败不伪造成功或触发重复获取。

## 测试清单

| 验证 | 实施要求 |
| --- | --- |
| RED 基线 | 两个独立 `SourceCatalog` 实例及一次真正 `ensure(allow_download=True)`。A 卡在真实 canonical copy，B 有未登记原件，基线应报 `missing/local_reconcile_busy` 且 provider 计数 0。独立 Gamma 写会拒绝、既有 Delta 开读正常。另一次 A 停在定向扫描观察，独立 WAL 写提交出现 busy。 |
| 新版跨公司完成 | 分类、注册、解析以及不同原件的复制各用事件卡住 A，B 在 A 未放行时取得 `reused`，Gamma 取得 `imported_new`。校验 B 的原文 SHA，监控 adapter 发现、下载、费用为零。不写绝对耗时阈值；事件 timeout 只防挂死。 |
| 跨进程相同源 | 两个发行者/捕获入口分别提交完全相同的 SHA 和兼容企业归属，发布一个物理原件和一份 first capture，公开 ref 和冷读一致。不同发行人身份不一致时验证现有 owner 的冲突可见，保留首次来源且不能产出错误归属。再测同目标截断碰撞、物理别名锁一致、同 company 不同来源并发。用独立进程测试死锁与退出后释放，线程仅用于稳定 RED。 |
| SQLite 短发布 | A 卡在 scanner 元数据准备时，一个独立连接 `BEGIN IMMEDIATE` 并做临时数据库写可成功。A 卡在真正组提交前，单读应只见旧状态；释放后原件/声明/身份索引同时可见。注入异常验证同组回滚、失败状态和重复恢复。 |
| 批次/维护和竞争 | Full scan 发现后、缺件提交前插入 / 更新另一个原件，不可错误标 missing；真正不存在的旧位置仍正确标记，同源退役受保护。并发元数据修改应合并或冲突回告。覆盖正常定向注册、全扫、官方/共享/下载三条原件路径及旧 captures。 |
| 强停、冷恢复、无外部费用 | 以合成原件和会为每个动作计数的 adapter，强停在原件已替换以及 SQLite 已提交两个恢复点，调用原 receipt ID，先找回原作业。单原件、单预期绑定、SHA 一致，零额外 provider 获取或费用。独立目录恢复初始空态。 |
| 正式接收 | 当前影响测试、架构测试、Windows/Linux 同 SHA CI 和公开 CLI 组合。独审覆盖源/所归属 metadata 同一性、locks 顺序与异常释放、无重复下载、老版操作回滚。同步根 PWF，记录精确提交和测试回执，重叠项由总控调度。 |

测试起点参见 `tests/contract/test_source_catalog_canonical_writer.py`、`tests/integration/test_official_source_flow.py`、`tests/integration/test_legacy_local_reconcile.py` 和 `tests/unit/test_local_source_boundaries.py`。新增稳定回归可集中在 `tests/integration/test_catalog_publication_concurrency.py`。端到端使用独立短路径、自动清理，Windows Git/Python、worker 使用现有无窗方式启动。

## Next Step

本仓先冻结 SQLite 事务切片并由总控独审。来源互斥切片另与 G08 的 writer 合流，完整 G14 需通过跨公司公开 ensure、同源/同位置冲突和冷恢复组合测试。
