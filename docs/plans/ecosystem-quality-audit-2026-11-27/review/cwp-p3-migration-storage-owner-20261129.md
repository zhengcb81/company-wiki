# S6 P3-02 目录迁移存储边界

## 范围与交接

本切片基于 `07a8514b332ef5669fcba21c7a89fb0f0f7308f8`，隔离工区 `C:/Temp/s6a/cw-mig`。旧 `source_catalog.migration` 保持调用签名、资料行和结果格式，模式选择、批次校验和回执组装仍属应用。SQLite 读写、临时副本和同一事务内的断点记账归 `catalog_storage`。摘要、获取、交易及真实资料全部排除在本次运行范围。

## 真实复现与修复

- 原 dry-run 和 verify 在 schema 检查前建日志表，改变真实 SQLite 字节。缺失库也被三种模式创建。现有读操作用原生只读 URI 和一次快照，日志表不存在时仍能预览。
- 原文件拷贝漏读 WAL 中已提交的第 11 条。新版备份在原生 SQLite 读事务上执行，看到第 11 条且排除未提交的第 12 条，源库和已存在 WAL 逐字节相同。默认副本存唯一临时目录，显式副本不覆盖已有文件或 SQLite 已有附属文件。
- 写入保留有效旧 code/plan、source ID、断点和历史回退形态。断言、日志表与日志行使用同一个显式事务。原触发器失败试验继续证明原子回退。应用得到具名迁移事务，正常属性不能取得数据库连接或执行任意 SQL。

## 原生证据

- `C:/Temp/s6a/cw-mig-proof/red.xml` 的七条 RED 复现以上读写故障，SHA-256 `643795b0cb2b8bdc286c87831bb05099e77dbc348f04d173e12e483985069b95`。
- `companion-red.xml` 复现显式目标旁既有 rollback journal 被删除，`port-red.xml` 复现未封装的旧属性能执行真实 SQL。两个故障均在最终组合复验通过。
- 同目录 `storage-final.xml` 记录 55 条通过、0 跳过，3.754 秒，含九条新增回归、迁移、灾难回退和相邻 backfill 合同。SHA-256 `38d4fd954467f8f5417d186ad22a0ca668fb42b8752e119b116f876ed54f9034`。独立目录恢复见 `cleanup.json`。
- 早期组合 `final.xml` 的 175 条通过之外有 1 条真实失败。现有跨包检查发现基线 `07a8514` 的证据和质量读端口未声明公开 API。由 WAL 切片的总控所有者单独修复，再组合本迁移切片跑原检查。迁移代码无扫描规则、豁免或新增生产门禁。

## 验收后续

待总控独审和准确基线的组合验收。后续独立项包括 artifact/backfill/reconciliation 中仍在应用开库的历史事务路径。本次只读预审确定其边界，源码留在原 owner 路线上。

## 公开边界修订后的组合复验

候选重叠在同一个包门面。以 d9d752bc955b3939edbc612068296ce8fc55f9f9 为精确基线合入原迁移切片 6fef3860e49dc87e2a8c612817b1c3954cef00f4。只合并两个候选的正式导出，双方生产实现和测试保留。

Windows 原生组合 58 项通过、0 跳过，覆盖最终迁移 55 项、先前失败的跨包公开声明和两个实际 WAL 读回。收据 C:/Temp/s6a/cw-mig-proof/combined-target.xml，SHA-256 75321be083fbbd7ad21adfd1621b1b1bc191dd34c6dea55906442fce1d225e76。组合夹具恢复见同目录的 combination-cleanup.json。完成总控独审及正式 CI 后方可记为发布。
