# StockWiki 主线并入与身份历史改动交接

2026-11-29。交给正在扩展 StockWiki 身份历史的项目。StockWiki 正式工作目录为 `C:/Users/郑曾波/Projects/StockWiki`。

## 本次已经完成的并线

- 本地 `master` 已从 `cb6faccec526712071619d9177f056260975845c` 正常快进到 `d80422c1170729f851d16d92aed8e5ff56bfdcbf`。StockWiki 当前没有配置远端。
- 新主线包含已完成 B34 作业的只读查询、公开身份解析和搜索。这三条实际入口均使用 SQLite `mode=ro`，保留原挂牌身份、披露回执 SHA 和结构化故障原因。独审及 151 项 Windows 原生回归通过。
- 唯一重叠文件是 `stockwiki/dashboard_identity_bridge.py`。并行项目在原基线上的改动为 186 行新增、2 行删除。副本上三方合并有一处真实冲突。该文件的原始工作字节与 Git 补丁已完整保存。合并后其余 10 处跟踪改动的整体 Git 差异和其余工作区状态逐字核对一致。

## 备份与恢复

备份目录为 `C:/Users/郑曾波/Projects/company-wiki/.planning/s6-stockwiki-bridge-20261129`。其中三个文件可以直接使用。

| 文件 | 内容和校验 |
|---|---|
| `dashboard_identity_bridge.wip.py` | 原工作文件的完整字节。SHA-256 为 `7b4b32929b993ac1704c906aed0d6565f7994cb5447d656bbbd39932e1d7df53`。 |
| `dashboard_identity_bridge.wip.patch` | 从原 `cb6facc` 基线到并行改动的完整 Git 补丁。SHA-256 为 `15324a865ea204ab96ed4be6f855e76cdf86b5d63976df332b92ea0ab43176a3`。已在干净的旧基线副本实跑恢复并比较文本一致。 |
| `receipt.json` | 备份和并线回执。包含原文件时间、旧基线、新主线、备份校验值和在途改动比对结果。 |

如需从头重开另一项目的原改动，在短路径新工作树检出旧基线，然后校验并应用补丁。备份文件可在需要逐字节恢复时使用。

```powershell
$stockWiki = 'C:/Users/郑曾波/Projects/StockWiki'
$recovery = 'C:/Temp/s6a/sw-identity-history-resume'
$patch = 'C:/Users/郑曾波/Projects/company-wiki/.planning/s6-stockwiki-bridge-20261129/dashboard_identity_bridge.wip.patch'
git -C $stockWiki worktree add -b codex/stockwiki-identity-history-resume $recovery cb6faccec526712071619d9177f056260975845c
git -C $recovery apply --check $patch
git -C $recovery apply $patch
```

## 在新主线接续

1. 从 `d80422c1` 或更新的 StockWiki `master` 创建隔离分支，以备份为参照移植 `entity_history`、历史名称与证券代码投影、历史挂牌别名，以及公开 URI 与本地路径的区分逻辑。在新主线保留原有 `resolve` 和 `search` 的输入、DTO、错误归因及稳定 SHA。
2. 原历史代码用 `QuickScanStore(paths).identity_events(entity_id)` 读取事件。把事件查询交给 `IdentityLedgerQueries` 并复用已有 SQL，旧写类的兼容读方法也委托这一 owner。记录和读回尽量使用同一个只读快照。现有 `ReceiptProjectionQueries` 与 `MarketRegistryQueries` 保持旧回执和挂牌证据的归属。新增 `history` 的兼容分支应遵循公开协议。
3. 验收现在的 B34 状态冷读、`resolve`、`search` 和新增 `history`。用独立临时数据库复验已有历史、更名与旧证券代码、缺库和锁冲突。确认没有构造写仓储，成功及故障的结果状态与前端约定一致，原 SQLite 字节、修改时间和回执 SHA 保持。检查历史证据中的合法公开 URI 可见，物理文件路径仍被拒绝。完成时更新本仓 PWF，经独审和定向测试后再提交。

测试可先运行 `tests/b34_id_normalization/test_normalization.py`、`tests/test_dashboard_identity_bridge.py` 及身份历史的实际新增用例。Windows 构建和测试沿用工作宿主已经验证的无窗启动方式。
