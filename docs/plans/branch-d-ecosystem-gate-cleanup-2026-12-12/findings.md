# Branch D Findings — 12 仓冗余门禁全检报告（2026-12-12）

> 来源：4 组并行只读子代理全面审计 12 个模块（不修改任何文件）。

## 一、全生态 7 仓共有的反作弊棘轮与重型 CI（Wave D1）
- `company-wiki`: `tests/contract/test_anti_trick_gates.py` (`ratchet_baseline.json` 2,481 行), `tools/anti_trick_gate_spec/` (`--no-slack`, `verify-manifest`, AT-11/AT-13/AT-14, `constant_shapes`), `.github/workflows/ci.yml` (24 runner 过重分片), `.github/ci-test-policy.json` (AT-12 硬编码文件计数/`max_runtime_skips: 0`), `ci_contract.json` (跨仓 SHA 锁死/双平台强锁)。
- `StockWiki`: `scripts/run_quality_gate.py:137-208,330-345`, `.github/workflows/ci.yml:10-11,258-281`, `ci_contract.json`, `.github/scripts/local_release.py` (Python 3.13/pip/Node/Chromium 全量哈希锁)。
- `investment-dashboard`: `.github/workflows/feedback-contracts.yml:45-73,174,206-283`, `ci_contract.json` (锁死 `company-wiki@2efa4fd2...` + workflow-run 翻页爬虫)。
- `invest-quick-scan`: `.github/workflows/quality.yml:159-234`, `scripts/ci_tests.py:16-33,64-65`, `ci_contract.json`。
- `StockQAbyLLM`: `.github/workflows/ci.yml:145-160,231-244`, `scripts/checks.py:104,600-668`, `.pre-commit-config.yaml:31-55` (重复跑两遍 ruff+compileall+mypy + black/isort/bandit + 45m 双遍 coverage)。
- `revenue-forecast`: `tools/pre_push_gate.py:143-164`, `tools/final_ratchet.py:47-242`, `tools/tests/test_complexity_ratchet.py` (`MAX_SIMPLE=10`), `tools/drift_patrol.py` (14 天 CHANGELOG 报错), `.github/workflows/quality.yml:158-216`。
- `revenue-forecast-audit`: `.githooks/pre-push:20-30`, `scripts/run_quality_gate.py:40-63,146-230`, `tools/pre_push_gate.py:118-250`, `tools/audit_ci_source.py:48-54,111-154`, `ci_contract.json` (对本地仓强求双 OS 回执、连 `.gitignore` 文件都报错)。

## 二、下载与后台采集卡慢/误杀元凶（Wave D2）
- `StockInfoDLSimple/v2-clean-rewrite`: `runtime_steps.py:42-58` 每调用哈希全仓 `*.py`; `journal.py:113-180` + `publisher.py:187-207` ~15× `os.fsync()`; `logger.py:81-125` 每行日志独占锁+扫目录; `adapter_input.py:80-95` 忽略 `discovery_since_date` 硬扫 3 年; `cninfo_identity.py:71-121` 不缓存 `orgId`; `cninfo_api.py:473-480` 空窗额外 POST; `cninfo_http.py:289-391` 0 次重试。
- `dayu-agent`: `sec_downloader.py:80,1418-1427` 429/503 硬强制冷却 600s × 3; `cninfo_downloader.py:638` & `hkexnews_downloader.py:533` 发现期逐候选发限流 `HEAD`。
- `filing-fetch`: `ff_scheduled_windows.py:33,206-236` 600s 硬杀; `ff_process_transport.py:102-115` Windows 双层 Python 启动; `scheduled_refresh.py:113-122,177-191,233,401-402` 单超窗候选锁死全品类 watermark + 永久 `suspended`; `refresh_reading.py:85,134,213` 平分超时 + 免费本地读 `max_sources=1`; `ff_refresh_owners.py`/`ff_job_runner.py` 导入期全量哈希 `.py`。
- `company-wiki`: `acquisition.py:333-344` 未 pin accession 仍受无关旧文件阻断; `download_budget.py:28` 16 MiB 默认下载上限 + `public_legacy_source_recovery.py:168` 16 MB 限制; `assertion_service.py:130-136` & `qualification.py:104-110` 残余 `publication_date_unknown`。

## 三、研究/看板/阅读链路的假想篡改仪式与微上限（Wave D3）
- `revenue-forecast`: `contracts/evidence.py:238-476`, `reporting/revenue_attestation.py:1-312`, `sources/company_wiki_narrative_contracts.py` (1,384 LOC `_exact()`), `catalog/report_catalog_lineage.py:27-35` (256KiB/128节点微上限)。
- `invest-skills`: `invest_contracts.py:542-555,1699-1736,2246-2358` (硬锁 3.7、拒本地 URL、`verified <= as_of`、多套重复哈希), `company_orchestrator.py:101-227` (3–4× 重复校验)。
- `revenue-forecast-audit`: `summary_import/inventory.py:13-19` (`2.0`/`3.0` 拒 `2.1`/`3.1`), `capture/runner.py:47-55` (64KiB/128文件), `review/run_status.py:40-173`。
- `StockWiki` & `StockQAbyLLM`: 17 字段/8 哈希跨进程自审授权链 (`quick_scan_refresh_approval.py`, `quick_scan_refresh_consent.py`), 本地读重复解析+重算 SHA-256 (`quick_scan_query_v2.py:213-280`), 外部搜索预冻结 `execution_plans` (`quick_scan_search_policy.py:153-169`)。
- `investment-dashboard`: `transport/http.py:530-534` + `openapi.yaml` 100 处 `additionalProperties: false`, 读取重算 SHA-256 (`forecast_scope.py`, `narrative.py`, `iqs/universe.py`), 超紧超时 (8s/10s/2s)。
- `invest-quick-scan`: `dashboard_prepare.py:243-320` CAS 409 仪式, `standard_answers.py:267-323` `question_definition_sha256` 冻结包硬锁, `512 KiB` 观测微上限。
- `company-wiki`: `narrative_transport.py:357-373` 每次读重开原件 PDF, `document_understanding` 只紧不松上限锁, 失效历史灰度模块。
- `earnings-transcripts`: `tool_cli.py:306-435` & `retrieval_runtime.py:163-470` 双 worker + 4 文件收件箱 + 丢弃已写完有效 `result.json`。
