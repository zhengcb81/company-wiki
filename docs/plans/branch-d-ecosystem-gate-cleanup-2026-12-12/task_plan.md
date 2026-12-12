# Branch D — 全生态 12 仓冗余门禁清理、下载提速与 CI 极简化

> 创建日期：2026-12-12  
> 授权依据：用户于 2026-12-12 明确批准方案 1——按 **Wave D1（7 仓拆除 `anti_trick_gate_spec --no-slack` 与重型 CI 仪式）→ Wave D2（4 仓下载与后台采集 5–10× 提速 + 补齐残余下载卡点）→ Wave D3（8 仓研究/看板/阅读链路拆仪式、解版本锁、去微上限）** 顺序全量执行。  
> **4 条保留底线（绝不删除）**：
> 1. 顶层付费/LLM 成本护栏（免费下载锁 `max_cost_usd="0"`、`llm_usage_ledger`、`budget_journal`、`prepaid_quota_repo`）
> 2. 原件不可变 + SHA-256 去重与原子写入
> 3. 零凭据泄露（secret 扫描、redaction、env-only key）
> 4. 发行人身份硬对齐（ticker/CIK/SEC/CNINFO/HKEX 主体校验 + 历史回测 `published <= as_of`）

---

## 分波执行计划

### Wave D1 — 全生态 7 仓统一拆除 `anti_trick_gate_spec --no-slack` 与重型 CI 仪式
目标仓（7 仓）：
1. `company-wiki`（`master@68bae3155`, remote `origin`）
2. `StockWiki`（`master@2f2eeac`, local-only）
3. `investment-dashboard`（`main@ddba782`, remote `origin`）
4. `invest-quick-scan`（`master@b7f6998`, remote `origin`）
5. `StockQAbyLLM`（`master@49f260e`, remote `origin`）
6. `revenue-forecast`（`main@63870d83`, remote `origin`）
7. `revenue-forecast-audit`（`main@7cb262e`, local-only）

统一动作：
- 移除 `--no-slack` 零容忍静态棘轮、`ratchet_baseline.json` 增删文件/降告警报错、`verify-manifest` / `spec_manifest.json` 校验、`MAX_SIMPLE=10` 复杂度棘轮、14 天 CHANGELOG 报错、`ci_contract.json` 跨仓写死邻居 SHA 与双平台强制对账、24-runner 过重分片与 `pre-push` 重复跑两遍静态检查。
- 统一收敛为简洁、快速、可靠的 **`ruff + mypy + pytest`（xdist 并发）+ secret 扫描**（保留合规 redaction 与 4 条安全底线）。
- 每仓隔离 worktree 实施 → 本地测试验证 → 独立只读对抗审计 `ACCEPTED` → 合并主分支（有 remote 的仓推送并确认 CI 绿）。

### Wave D2 — 下载与后台采集 5–10× 提速 + 补齐残余下载卡点
目标仓（4 仓）：
1. `StockInfoDLSimple/v2-clean-rewrite`：静态 `ADAPTER_VERSION`（停止每调用全仓哈希 `*.py`）、CLI 禁用 ~15× `fsync` 落盘与收件箱仪式、日志去独占锁/扫目录、尊重 `discovery_since_date`、缓存已解析 `orgId`、跳过默认 `_probe_window_state()` POST、CNINFO HTTP 加 1–2 次短重试。
2. `dayu-agent/dayu-agent`：SEC 429/503 冷却从硬强制 600s 改为尊重 `Retry-After` 或短退避（5–30s）快失败；CN/HK 发现默认 `include_http_metadata=False`（停发逐候选限流 `HEAD`）。
3. `filing-fetch`：取消 600s 硬杀包装器或显著高于协同 `tick_seconds`、Windows 子进程直启不再双层 Python、去导入时全量 `.py` 哈希；`scheduled_refresh.py` 超窗候选直接忽略而不阻断全品类 watermark、清理过期 `suspended`；`refresh_reading.py` 免费本地读取消按份平分超时与 `max_sources=1` 限制。
4. `company-wiki`（下载残余 3 点）：未 pin accession 的 `exact` / `latest_as_of` 下载免受无关旧文件噪声阻断；放宽默认 16 MiB 下载上限（支持大年报，同时保留显式请求上限校验）；补齐 `assertion_service.py` 与 `latest_source_index` 实时读场景下残余 `publication_date_unknown` 阻断。

验收：独立审计 `ACCEPTED` + 测试全绿 + 实盘验证 214 家后台 400 天补抓提速与零门禁误杀。

### Wave D3 — 研究/看板/阅读链路拆仪式、解版本锁、去微上限
目标仓（8 仓 + `earnings-transcripts`）：
1. `revenue-forecast`：移除 Ed25519 子进程公证与 `workflow_receipt`（保留 `input_sha256`+`result_sha256`）；`company_wiki_narrative_contracts.py` 1,384 行闭集 `_exact()` 改为宽容必填子集；`report_catalog_lineage.py` 去 256KiB / 128节点 / 64来源等微上限（保留环检测）；证据契约简化为 `{snapshot_sha256, captured_date}` + 可选 URL/`source_ref`。
2. `invest-skills`：解除 `invest-core` 硬锁 `schema_version == "3.7"`（信任 RF 校验器支持 `3.7`–`3.10+`）；允许本地/null URL；去掉 `verified_date <= as_of_date`（保留 `published <= as_of`）；合并 `company_orchestrator` 3–4 次重复校验与重复哈希。
3. `revenue-forecast-audit`：`SUPPORTED_BUNDLES` 放开接受 `2.*`/`3.*`；去掉 64 KiB `scope.json` 与 128 文件上限；`run_status.py` 按 `(attempt, role, issue_id)` 建键并将 `pwf_target`/`external_limit` 降级为 advisory。
4. `StockWiki` & `StockQAbyLLM`：拆除跨进程 17 字段/8 哈希本地自审授权链，改为受“顶层预算 + 发行人身份 + 幂等键”约束；读本地 SQLite/快照不再重复 JSON 解析与 SHA-256 重算；外部搜索去预冻结 `execution_plans` 锁与 2000 字查询限制；放宽 64KiB/256KiB/8MiB 微上限。
5. `investment-dashboard`：取消运行时对每个 HTTP 响应套 100 处 `additionalProperties: false`（留给契约测试）；去掉读取时重复哈希与 64 KiB 微上限；放宽过紧的默认超时（8s/10s/2s → 30–60s）。
6. `invest-quick-scan`：去掉改措辞必重发冻结包的 `question_definition_sha256` 硬锁（改为 ID+semver 告警）；去掉 `dashboard_prepare.py` 多轮 `manifest_raw` CAS 409 仪式；去掉 512 KiB 观测微上限。
7. `company-wiki`（阅读与历史模块）：`narrative-read` 不再每次重开原始 PDF 重放 locator；解除 `document_understanding` 只紧不松上限锁；清理/下线失效历史灰度门禁（`legacy_close_gate`、`canary_registry`、`dropbox_governance` 等）。
8. `earnings-transcripts`：支持由上游监管时直跑进程内逻辑（去掉双层 worker 子进程与 4 文件收件箱仪式），接受已写完的有效 `result.json`。

### Stage D4 — 全生态收尾验收与归档
- 全部涉及仓工作区干净、`company-wiki/scripts/config_doctor.py` OK；
- 214 家全池 400 天后台补抓实盘验收（速度、跨市场下载/阅读、0 误杀、Windows 任务健康、`max_cost_usd="0"`）；
- 归档 Branch C + Branch D 完整回执至各自 PWF 与 Master PWF（`CURRENT_STATUS.md` / `CURRENT_STATUS.json` / `ecosystem-quality-audit-2026-11-27/progress.md`）。
