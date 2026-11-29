# P3-03B StockWiki 备份与清单存储

## 开工

- 工作目录 `C:/Temp/s6a/sw-bk`，分支 `codex/s6-p3-stockwiki-backup-storage`，基线 `c038bbfb2a7d6fa8fb4c2080d71b0b970896079e`。StockWiki 本仓没有远端。本卡提交由总控从本机验收和并线。
- 首先核对工区分支、HEAD 和状态。阅读本仓 `docs/plans/s6-p3-stockwiki/task_plan.md`、[S6 Phase 3](../task_plan.md) 及 `tests/test_quick_scan_backup.py`。本卡独立于正在验收的发行人和身份收据。
- 只写 `stockwiki/quick_scan_backup.py`、`stockwiki/quick_scan_backup_manifest.py`、一个专责 `stockwiki/storage/` 中的备份存储文件、备份测试及专属夹具、`docs/plans/s6-p3-stockwiki/review/p3-03b-backup-storage/`。全仓主线、入口注册、身份、观察数据、Dashboard 与 IQS 代码由原 owner 处理。保持现有工作区和生产资料原样。

## 公开接口与实施

1. 盘点四处现有 SQLite 直连和备份清单读 SQL，记录同版基线。保留 `create_backup`、`verify_backup`、`restore_backup`、`list_quick_scan_backups`、`prune_backups` 及 CLI 合同，保持格式、现有原始版本语义、机器错误码和默认目的目录。
2. 先补原生失败测试。使用只有少量夹具数据的临时 SQLite 库，重现路径含 `#`、`%` 时只读校验的 URI 问题。确认源缺失时只读探查或备份不会凭空创建原库。既有真实 WAL 测试应保留已经提交的帧，继续排除未提交写事务。禁止运行生产备份或完整恢复演练。
3. SQLite 在线复制、完整性查询、版本和必要表水位读取集中到负责存储的模块。应用用具体操作或值对象消费，不拿可变连接，也不再拼 SQLite URI 或执行查询。沿用各库既有一致性与范围语义。避免为了外观拆成同名转发、重复做文件哈希、增加额外签收或权限。
4. 在隔离目录从旧实现生成一个真实小备份，再从新公开入口校验。比对有业务意义的清单字段、SHA、已提交记录和原件字节。损坏副本、未知版本与已有目标沿用原拒绝及留痕。已有合成夹具的回归照跑，只清理由本卡创建的临时文件。

## 验收与交接

- 跑原 `tests/test_quick_scan_backup.py`、`tests/test_swr_backup.py` 及本仓适用公开边界测试。新增只读路径和缺原件不得写源的原生回归。检查原存储范围测量，记录两应用模块的 SQLite 直连从四处降为零。保持 SQL 所属层、历史备份、公示口径和 F4 诊断，原测试断言照用。
- 提交前调用独立 agent 审查公开行为、SQLite 原生边界、并发、历史兼容、失败留痕、修改范围和清理。全修并复验通过后，用本仓正常 hooks 提交。
- 将 `handoff.md`、`handoff.json` 与测试和独审证据写入本卡 review 目录。JSON 给出 `card`、`base_sha`、`source_sha`、`branch`、`changed_paths`、`ownership_before_after`、`tests`、`review_sha`、`cleanup`、`open_items`。每项测试包含实际命令、平台、退出码、证据路径。交接内容需绑定最终源码，并保留可重现路径。只提交候选，由总控在当前 StockWiki 主线基础上做组合验收和并线。交接后停止本卡。
