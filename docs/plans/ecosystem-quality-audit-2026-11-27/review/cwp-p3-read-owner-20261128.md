# P3-02 CompanyWiki 目录只读入口

本小节从已冻结的入口修复 `8b8220e52e6f63450c9fb88d78f65e1659ea7db2` 开始。旧 `source_catalog/store.py` 内的 `read_pipeline_status` 自己开 SQLite。普通 `ReadOnlyCatalogReader` 用另一份连接设置，受损的历史 TEXT 会让旧状态接口把整个正常数据库报为不可用。

现在由 `catalog_storage/reader.py` 独占这两条只读入口的 SQLite 句柄。统一使用转义 URI、只读模式和容错 UTF-8 解码。普通读 API 仍在原路径暴露原有的查询与异常合同。状态用 `catalog_storage/pipeline_inventory.py` 提供的结构化事实，SQLite 行与句柄都留在存储读取边界。状态投影组合既有的 LLM 失败策略与锁 owner；数据库、派生文件计数及锁状态的原语义保留。兼容 `source_catalog.store.read_pipeline_status` 仍返回状态 1.0。实际 worker-status 调用新投影。

## 行为证据

- 真 SQLite 中的历史 TEXT 含一个无效 UTF-8 字节，旧状态接口返回不可用。新版保留原状态字段与替换字符，数据库文件字节、mtime、SQLite schema 和同目录文件保持原样。
- 写端保持连接并有已提交的 live WAL，两个真实读取入口都能看到记录，记录到的 SQLite 打开点均属于 `catalog_storage.reader`。数据库与 WAL 字节和文件集合保持原样。SQLite 的现存共享内存用于正常读锁协调。
- 独审复现了同一次状态读取跨两个 WAL 版本的问题。保留真实写端，在状态读取第一条最近扫描记录后提交更新。旧版同一份状态的最近扫描和健康检查返回不同作业号。库存通过存储层的短只读事务取得同一快照，下次查询即可见新提交。原有长生命周期读取保持逐次查询可见，库存退出后 WAL 可立即截断检查点。派生目录计数在事务之外完成。
- 独立审查找到初始化阶段的句柄泄漏。身份读取模块加载失败可让句柄随异常栈继续存活。回归使用真实 SQLite 连接记录打开和关闭，保持原始 ImportError，并立即关闭句柄。
- 查不存在的数据库不会创建目录或数据库。旧的空来源隔离与回归可继续读相同的状态。静态扫描把实际只读连接实现登记为所属层，并核对高层与底层依赖方向，已有基线保持原样。

```powershell
python -m pytest tests/contract/test_catalog_storage_pipeline_owner.py tests/contract/test_source_catalog_pipeline.py::test_repeated_empty_source_is_a_known_quarantine_and_recovers
python -m pytest tests/unit/test_catalog_reader.py tests/unit/test_catalog_reader_queries.py tests/contract/test_anti_trick_gates.py tests/contract/test_layer_public_boundaries.py
```

此工作验收限于状态与普通目录读取。其他写库入口、AUTO 仓储拆分、跨层环和其余 P3-02 蓝图仍在总计划。

发布候选 Linux CI 的旧检查寻找显式设置超时的 SQL 文本。新 owner 通过 SQLite 原生连接参数设置 30 秒。验收现在在实际只读连接关闭前读取生效的 busy_timeout，明确要求 30000 毫秒。111 项原生目录控制与边界用例通过。
