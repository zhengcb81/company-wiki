# Branch C Findings — 冗余门禁盘点与全池名单基线

## 1. 门禁盘点证据（2026-12-12 只读代码扫描）
- `src/company_wiki/source_catalog/` 内共存在 **38 种 `blocked` 拦截码**，绝大多数属于为假想内部篡改或过严本地前置扫盘设置的重型防御。
- 关键阻塞点：
  1. `local_reconcile.py:778-790, 1093-1101` + `acquisition.py:318-339`：未命中 `catalog.sqlite3` 时强扫全目录并因无关旧文件设置 `blocks_download=True`；
  2. `dayu_sdk_bridge.py:84-90`：美股 `semi_annual_report` 抛 `unsupported_sec_form`，导致每次定时刷新必标 `discovery_partial`；
  3. `local_inventory.py:92-118`：`metadata_retirement` 硬编码 `"phase-15.6-governance"` 字符串白名单；
  4. `assertion_service.py:129-135` / `source_reader.py:372`：实时查看缺少精确发布日的本地原件被 `publication_date_unknown` 拦死；
  5. `.github/workflows/ci.yml:51-74`：PR 的 `module-tests` 未启用并发，Windows 单线程耗时 86 分钟；
  6. `filing-fetch/.ff_jobs/scheduled/deployment/` 锁定 `.runtime/sr-cwp-<sha>` 静态代码副本，造成主仓修复无法自动生效。

## 2. 全池公司来源盘点（2026-12-12）
- `invest-quick-scan/runs/r25-live/owner-workspace/data/quick_scan/scan.sqlite` → 宇宙 `UNI_IQS_APPROVED_214_20261025`：**214 家活跃公司**（CN 203 家、HK 3 家、US 8 家，另有 2 家历史退市/合并标记为 `logically_removed`）。
- `StockWiki/config/companies.yaml`：**15 家核心研究公司**（SSE 9 / SZSE 1 / HKEX 3 / NYSE 1 / NASDAQ 1），需与 214 池取并集去重。
- 多股类去重注意：例如 Alphabet 同时存在 `GOOG`/`GOOGL`/`GOOGM`/`GOOGN` 4 个 ticker，需按 `(entity_id, market)` 选取唯一主上市代码（`GOOG`），避免同一 SEC CIK 重复查询 4 次。
