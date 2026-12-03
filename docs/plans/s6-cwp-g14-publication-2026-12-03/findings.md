# CWP-G14 调查与已验证证据

## 现场

基线 `ca973c26af3634ce7281a89dc13a44c38eaca04d`。使用现存 CWP 入口和薄事件屏障，全部原件由隔离测试生成。A 和 B 用独立 `SourceCatalog` 与原 writer。Adapter 只用于记录意外调用且主动失败，没有真实网络或费用。

| 观察位置 | 结果 |
| --- | --- |
| A 已进入 `canonical_import` 并停在 `_atomic_copy`。 | B 已有、尚未登记的 CN H1 source 经 `prepare_local_source` 得到 `unavailable/local_reconcile_busy`、`blocks_download=true`；经真实 `SourceAcquisitionService.ensure(allow_download=True)` 则得到 `missing/local_reconcile_busy`，provider 发现/取回合计 0。|
| 同一复制屏障。 | Gamma 的独立公开官方原件导入拒绝于 `CatalogOperationLockedError`，而已登记的 Delta 仍然按 ref 开读原件，独立 SQLite `BEGIN IMMEDIATE` 也能进入。 |
| A 放过复制，停在 `scanner.scan_root_strategy` 开始时。 | 独立 SQLite `BEGIN IMMEDIATE` 返回忙。文件观察尚未开始，写锁已经被取得。 |
| 只持有另一个请求的 acquisition target mutex。 | 全局 `operation.lock` 缺席，B 的 ensure 返回 `reused`，Gamma 导入 `imported_new`，相关原件字节一致。 |
| 修复后待复验。 | 跨公司的准备与导入在前一个公司的磁盘 I/O 和注册观察被暂停时能完成；同源/同路径真实冲突保留。 |

两个复制试验 B 准备约为 10.39 ms 和 14.41 ms。旧版在这些路径表现为快速误拒。带 acquisition budget 的 client 在 `CatalogOperationLock.__enter__` 的轮询还可能一直等到上限。耗时仅用于理解现象。

## 源码和边界

- `src/company_wiki/source_catalog/acquisition_service.py:168` 按请求和选中候选的 target SHA 建 mutex，清理、下载、commit 都在该目标保证里面。目标锁意在防同目标重做，并非造成其它公司的长传输等待的原因。
- `src/company_wiki/source_catalog/canonical_writer.py:397` 原件 dedup、copy、SHA、fsync、provenance、directed register 均持有全库锁。源引用以 SHA 全局导出。目的地使用截断后的哈希并且可能被同物理目录别名触达。按公司显示名分锁不能保护这些真实共享资源。
- `src/company_wiki/source_catalog/registration_scope.py:30,52` 定向注册和 local/ensure self-heal 走同一 scanner。原实现有 catalog 与 ensure/journal 的锁顺序约束。
- `src/company_wiki/source_catalog/scanner.py:909,1013,1073,1226,2121` 文件发现、读校验、观察与事务串在一起。完整扫描将未见位置标 missing。group/capture 需要原子显示，但 walk/hash 不能持有 SQLite 写锁。
- `src/company_wiki/source_catalog/store.py:1189,1223` 现行 transaction / coalesced transaction 都以 `BEGIN IMMEDIATE` 开启，外层包含文件发现。另有 identity projection 随真实事务提交。
- `src/company_wiki/source_catalog/assertion_service.py:415,497` 源事实写入、恢复为定向业务，当前会把原件核对及事实重放放进全库锁。恢复已有 retirement version observation/CAS，可保持沿用。
- `src/company_wiki/source_catalog/service.py:978,1017,1801` 全扫、文本指纹维护及旧索引导出还有全局控制锁。当前证据针对正常原件发布。逐个核对这些维护动作的共同数据边界，粒度用于维护本身。已有只读 query/open 在实际试验中没有拒收。
- `src/company_wiki/source_catalog/narrative_artifact_store.py:367` narrative prepare 已把 CAS bytes 放在两次短事务之间，提供反例。其它 publication 用锁不能一概按该处分类。

样本不含真实公司文件。fixture 使用 `test_official_source_flow.request`、`test_local_source_boundaries.cn_lake` 和 `test_legacy_local_reconcile.NoSupplier`。底层 probe 字节未变，整个 TemporaryDirectory 已释放。

## 事务切片独立验证

`761d7bd4855fa5f230b6d67b8923c97017e5cbe3` 基线复现四个旧 DB 阻塞，覆盖全扫/直接定向注册与路径发现/哈希观察。另一个红例实际在观察后改写原件，旧路径把旧 SHA 提交为当前位置。测试使用原生第二连接和测试自有原件。新版在原 catalog 操作锁内完成磁盘准备与观察，之后才启动短 SQLite 事务，按原有批量大小入库。带原件发布回调的单个定向登记保留数据库原子性。变动原件不会靠陈旧观察登记，按现有扫描失败状态回告。

`_begin_scan_run` 目前会把前序所有 running 扫描标为 interrupted。当前跨进程 catalog 所有者仍提供串行扫描，事务切片允许其它 SQLite 元数据写入。未来按来源并行时，这条运行记录就需要依实际 owner 回收，不能简单移除全局入口。

总控独审另发现一个窗口。第二连接持有 SQLite 写锁时，等待中的 scanner 已完成文件准备，原件还能发生真实变动。旧候选会把原 SHA 登记。本轮回归通过原生 SQL trace 确认已进入 BEGIN 后再改写字节。调整后只在实际取得写锁并写行之前核对已观察原件的文件身份及 stat，遍历、解析、哈希和路径解析均在事务外。
