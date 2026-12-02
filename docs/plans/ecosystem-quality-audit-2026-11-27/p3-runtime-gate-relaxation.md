# S6 Phase 3 全 12 模块运行时业务门禁完整审计与去除／放松实施方案（2026-12-02 定稿）

> **状态**：**100% 源码只读核实完成（0 待核实，0 误报）**。3 组只读审计代理已对全生态 12 仓最新主线／Phase 3 工区（含 `investment-dashboard` 前端 TS/TSX 与 `StockQAbyLLM` 双分支交叉核对）逐行核验 **187 条活跃运行时业务门禁** 及 **52 处已核实良性／已放松路径**。
> **最高原则（用户 2026-12-01）**：**能去除门禁就去除，去不掉就尽量放松；必须留下的门禁要有非常正当的理由。**
> **规则对齐**：严格落实 `company-wiki/AGENTS.md` 三项现行规则——**2026-10-09**（全局已授权采集／原语言摘要／配置 LLM，取消逐材料／逐公司审批 JSON、人工签收与 canary 链）、**2026-11-02 来源语义**（不在上游另建语义许可门与硬编码词典过滤）、**2026-11-02 R7**（收据／报告／日志／摘录／可选诊断的固定字节／字数／条数／深度不决定正常任务成败，不得静默裁证据；坏可选缓存／审查／recipe 诊断后继续或重建；跨层不重复验真）。

---

## 一、判定铁律、总定量结果与开发态门禁边界

### 1.1 三类裁决铁律

| 裁决 | 判定标准 | 架构级实施要求（拒绝局部打补丁） |
|---|---|---|
| **`REMOVE`（彻底去除）** | 无不可逆资金损失、安全底线或物理不可能理由的一切运行时拒绝：残留授权／同意／交互式 TTY(`isatty`)／委托／能力／canary／人工签收 JSON；固定字节／字数／条数／深度表示门；上游语义资格与硬编码词典拒收；可选缓存／审查／recipe／trace 阻断；跨层重复 SHA／schema 验真；闭集合严格键等值校验。 | 彻底删除拒绝分支、审批链与对应阻塞错误码；旧调用方传入的废弃字段静默兼容忽略并记弃用提示，绝不因新旧调用方字段微调报错。 |
| **`RELAX`（大幅放松）** | 底层检测的信号真实存在，但现行实现一刀切整单拒绝、阈值过小或阻断了合法的降级／部分成功／非标市场／跨时区请求。 | 改为**警告＋降级＋部分结果返回（退出码 0 / HTTP 200）**、流式／分页处理、自动类型与编码归一化、或允许显式配置与参数覆盖；异常只隔离单条坏记录，绝不拖死整批有效结果。 |
| **`KEEP`（强理由保留）** | **仅限以下三类**，且必须证明无法再放松：<br>(a) **不可逆资金损失**：已配置花费／token／配额硬上限、结果未知的付费调用防重派（仅针对 `cost > 0` 付费路径）；<br>(b) **安全与防破坏底线**：路径穿越／zip-slip／symlink 逃逸、SSRF 主机白名单、Host/CSRF/同源防护、API 密钥防泄露、生产 `config/source_catalog.yaml` 与不可变原件防覆盖；<br>(c) **物理不可能或用户显式钉死不变量**：缺失必需身份／API Key、非有限数 `NaN/Inf`、已验证跨公司身份冲突写入、用户显式 `as_of_date` 未来泄露防护、配对行对齐防错位。 | 每条保留门禁均须写清对应的 (a)/(b)/(c) 理由，并在测试中配反例证明仅拦截真正危险输入，绝不误伤正常请求。 |

### 1.2 全 12 仓运行时门禁定量总表

| 编号 | 仓库 | 审计精确 SHA | 活跃门禁总数 | **`REMOVE`** | **`RELAX`** | **`KEEP`** | 核实良性（防误报） | 最严重阻塞病灶 |
|---|---|---|---:|---:|---:|---:|---:|---|
| M01 | `company-wiki` | `e9c3cb84d` | 21 | **8** | **9** | 4 | 6 处 | 上游词典删分部收入表、语义门删定性/会计政策、SEC `meta.json` 阻断好原件、frozen recipe 阻断续跑、`max_candidates=16` |
| M02 | `filing-fetch` | `3fd1dbd19` | 11 | **3** | **5** | 3 | 3 处 | 3 次重复 SHA + 额外起 `open` 子进程、5 候选上限、硬编码覆盖 `provider="fmp"`、单份坏历史作业瘫痪全库、免费源 `$0.00` 禁重试 |
| M03 | `earnings-transcripts` | `f4edcb854` | 11 | **2** | **4** | 5 | 3 处 | 逐请求 `download_authorized`、`motley_fool_enabled=False` 写死无法开启、无用交易所白名单挡全球 FMP、FMP 带时间日期误拒、全局单锁 |
| M04 | `StockInfoDLSimple` | `f7b549312` | 13 | **2** | **6** | 5 | 4 处 | 巨潮总数漂移/`max_pages=5` 丢弃第 1 页最新年报、`resolve_org_id` 只查年报+无北交所阻断新股与北交所、标题正则漏“一季报/中报” |
| M05 | `revenue-forecast` | `f7bf8b62c` | 18 | **7** | **7** | 4 | 5 处 | 强制手工 `publication-review.json`、`downloads==0 & llm==0` 禁令、`draft` 仍跑正式硬门、`covers_until<forecast_year` 拒几乎全部多年预测、UTC+8 时钟误拒 |
| M06 | `revenue-forecast-audit` | `7c37e5f0f` | 13 | **6** | **4** | 3 | 3 处 | 证据 `1 MiB` 上限且**禁止调用方调高**、汇总 8/16 MiB、池状态 256 KiB、CAS 4096 文件瘫痪、1 MiB stdout 截断连锁拒收 |
| M07 | `StockWiki` | `3e0c0f37f` | 20 | **12** | **5** | 3 | 4 处 | **3 处活跃 `isatty()` 终端确认门禁** + 多层委托/能力/资质 JSON 链、默认禁用保存研究发布、512 条上限与崩溃永久锁死、`MAX_JSON_DEPTH=6` |
| M08 | `invest-quick-scan` | `c27da34bf` | 21 | **10** | **7** | 4 | 3 处 | 4 跳委托仪式、`_registered_permissions` 连**已付费结果只读恢复**都阻断、搜索曝光审批 JSON、G0–G6 门、投资透镜过期审批、9 文件小字节上限 |
| M09 | `investment-dashboard` | `c7a4fafe5` | 19 | **7** | **7** | 5 | 5 处 | 仅显示 formal 隐藏草稿并拒 `aggregate_score`、16 MiB PDF 预览拒大年报与 Range、`Company.tsx` 自动注 `analysis_subject_id` 触发自家 503、2000 股筛选上限、非日历财年拒查 |
| M10 | `StockQAbyLLM` | `97adda57c`（双核 `df1a38148`） | 19 | **10** | **5** | 4 | 5 处 | `rc1_`/`rc2_`/`wdg1_` 多层同意、每次 POST 双子进程重检、`spend_authorization.json` exit 2、19 字段手工续跑（硬编码 MiMo）、单次未计价导致**全公司全局预算锁死**、启动全表重哈希 |
| M11 | `industry-research` | `8a4fa7955` | 11 | **3** | **5** | 3 | 4 处 | 静默 `[:N]` 切片（`company_dirs[:50]` 丢 183/233 家公司）、报告静默只展 5/15 家、`commercial_stages` `max_items=6` 缺陷、CLI 默认 `--mode strict` 裸跑即崩、UTC+8 早间误拒 |
| M12 | `MeetingConverter` | `0cb9861f3` | 10 | **1** | **6** | 3 | 7 处 | Whisper `--model`/`--compute-type` 硬编码 choices、拒 `.mp4`/`.mkv`/`.mov` 与 MiMo 拒 `.m4a`、三子系统配置耦合、单段翻译失败丢弃全部已付费段落 |
| **合计** | **12 个仓库** | — | **187** | **71 (38.0%)** | **70 (37.4%)** | **46 (24.6%)** | **52 处** | **75.4%（141/187）运行时门禁应彻底去除或大幅放松；仅 24.6%（46 条）具强理由保留** |

### 1.3 与 `P3-00` 开发态门禁的严格隔离边界

- `P3-00` 中的 `AT-01..AT-14`、`--no-slack`、脱敏／轮转合规套件与 `ci-contract` 均属**开发态／CI 代码质量门禁**，**绝不允许在业务运行时新增任何拒绝分支**。
- 独立审查红线已新增 **`IR-11`**：任何卡若无 1.1 中 `(a)/(b)/(c)` 三类铁律理由却新增或保留了业务运行时拒绝门禁，直接 **`REJECTED`**。

---

## 二、六大跨仓系统性根因（`GR-01` ~ `GR-06`）与统一治本架构

141 条需去除／放松的门禁并非孤立问题，而是由 **6 个跨仓架构病灶** 滋生，必须按统一模式整体根治，严禁局部改阈值敷衍：

| 根因编号 | 跨仓病灶 | 涉及门禁 | 统一治本架构方案 |
|---|---|---|---|
| **`GR-01`<br>跨仓审批／TTY／委托／Canary 帝国**（违反 2026-10-09） | 28 条 `REMOVE` 门禁在 `StockWiki ↔ IQS ↔ StockQA`、`ET ↔ FF ↔ CWP`、`RF` 与 `Dashboard` 之间层层叠建了 `isatty()` 终端确认、`rc1_`/`rc2_`/`wdg1_` 同意、委托 TTL、能力 JSON、`spend_authorization.json`、`search-exposure`、`publication-review.json`、`download_authorized` 与写死的 `motley_fool_enabled=False` | `SW-G01..05`、`IQS-G01..06,G09`、`SQA-G01..08,G10`、`RF-G01,G02,G07`、`ET-G01,G02`、`FF-G03`、`CWP-G05`、`DASH-G01` | **按两条跨仓依赖链同步拆除**：<br>① **研究执行链（`StockQA` → `StockWiki` → `IQS` → `Dashboard`）**：先放松 `SQA-G11`（用单次尝试的保守 `reserved_cost_micros` 占位替代全局锁死），随即整条删去 `rc1_`/`rc2_`/`wdg1_`、`isatty()`、委托/能力/续跑/`spend_authorization`/`search-exposure`/`c06_authority` 与 formal-only 屏蔽，保留真实配置预算上限与单条 `uncertain` 防重派；<br>② **资料采集链（`ET` → `FF` → `CWP`）**：拆除 `download_authorized`、解除 `motley_fool_enabled=False` 与 `ff_et_process` 强覆 `"fmp"`、拆除 CWP 手工 cohort/epoch/stale `policy_hash` 激活。 |
| **`GR-02`<br>R7 固定字节／条数／深度表示门与静默截断**（违反 2026-11-02 R7） | 34 条门禁把 64 KiB–16 MiB、4096 文件、512 条记录、2000 股、16 页 PDF、depth 6/12/24、`[:50]` 公司切片、`[:5]` 报告切片当作任务成败或静默丢证据的依据 | `RFA-G01..05,G07`、`RF-G03..05`、`SW-G06..10`、`IQS-G07`、`DASH-G02,G04,G07..09,G13`、`CWP-G06,G09,G10,G16`、`FF-G02,G05,G06`、`IR-G01..03`、`SQA-G13`、`MC-G07` | 全面推广 CWP `company_wiki_narrative_contracts.py` 已验证的 R7 模式：**默认表示上限为 `None`（无上限）**；完整产物／日志流式落盘（大 PDF 预览走 HTTP `206 Range` 分页加载，大 IPC 走临时文件指针）；删除所有 `[:N]` 业务证据切片；展示层分页／截断须显式带总数与完整文件链接，仅用户显式配置的资源／费用预算才触发停止并返回已产部分结果。 |
| **`GR-03`<br>上游语义许可门与硬编码词典过滤**（违反 2026-11-02 来源语义） | 上游资料层以固定中文／英文关键词词典、纯数值门槛、`financial_only`、`non_operating_purpose` 直接丢弃分部收入表、定性战略与收入确认会计政策 | `CWP-G01,G02` | 上游停止做任何语义拒收，只保留空文本／纯页码等物理噪声过滤；所有 `table_role`、`purpose`、`financial_only`、`independent_payload`、`support_use` 一律降级为**非阻塞标注字段**供下游按需排序筛选。 |
| **`GR-04`<br>闭集合严格等值（`set(x)==EXPECTED`）与跨层重复 SHA／Schema 验真**（违反 R7） | 下游反复重读重算上游已验真的原始字节 SHA-256、重做 NFC 检查（甚至在浏览器端），并用 `set(obj) == EXACT_KEYS` 在上游每加 1 个兼容字段时即整页崩溃 502/`fatal` | `FF-G01,G04,G05`、`SID-G01,G08`、`CWP-G07,G08`、`RF-G06,G14`、`RFA-G06`、`SW-G12,G15`、`IQS-G10`、`DASH-G03,G05,G06`、`ET-G03`、`IR-G05` | **宽容读取者（Tolerant Reader）＋单一 Owner 验真**：跨层消费统一改用必需子集校验（`REQUIRED <= set(obj)`），忽略／透传未知扩展字段，协议版本号按主版本（`2.x`）兼容；原始字节 SHA 与 `%PDF-` 仅由唯一入库／下载 Owner 一次流式算完，下游直接信任已验 `SourceRef`（不再重读重算或强制 NFC）。 |
| **`GR-05`<br>可选缓存／历史坏行／全局锁／自动参数注入引发的连环瘫痪**（违反 R7） | 单条坏历史记录／坏 `meta.json`／坏 `.ready`／OneDrive 占位符／parser 小版本升级／单次未计价尝试／全局单一锁文件／前端自注 `analysis_subject_id` 拖死全部无关公司和只读查询 | `CWP-G03,G04,G10,G14`、`FF-G07`、`ET-G06`、`RFA-G10`、`SW-G06,G11`、`IQS-G08,G11,G12,G17`、`SQA-G09,G11`、`DASH-G11`、`MC-G05,G07` | ① 可选 sidecar／缓存／recipe／历史坏行一律**单条隔离＋诊断告警＋重建／跳过**，绝不阻断无关主体或完整原件；<br>② 锁粒度细化到 `(company / scope / period)` 并改用 OS 内核锁（崩溃自动释放），只读查询走 WAL 快照零锁；<br>③ 付费未计价仅占位单条 `reserved_cost_micros` 与单条 `uncertain` 防重派，绝不全局锁死；<br>④ 免费源（`max_cost_usd==0`）允许自由重试；<br>⑤ 面板前端不得向仅支持发行人级的接口注入会触发 503 的窄 scope 参数，后端遇不支持的可选 scope 降级返回发行人数据＋`scope_note`。 |
| **`GR-06`<br>脱离现实世界的市场／时区／财年／媒体／格式强约束** | 硬编码 `{CN,HK,US}` 与 `{zh,en,mixed}`、日历季末（拒苹果/英伟达非日历财年）、UTC 对本地 `UTC+8` 早间日期误拒、`covers_until < forecast_year` 拒几乎全部多年预测、单年 IPO 被拒、北交所与新股 `org_id` 失败、Whisper choices 与 `.mp4`/`.m4a` 拒收 | `CWP-G11,G12,G15,G17`、`ET-G03..05`、`SID-G03..08`、`RF-G08..13`、`RFA-G08,G09`、`SW-G13,G14,G16,G17`、`IQS-G13..16`、`DASH-G10,G12,G14`、`IR-G04,G06..08`、`SQA-G12,G14,G15`、`MC-G01..06` | ① 全生态市场／语言／交易所／模型名改为开放校验＋配置路由；<br>② 全生态日期截止比较统一带 `UTC+14` 容差或按用户本地时区，彻底消除北京早间 `00:00–08:00` 误拒；<br>③ 历史单年／缺年／非日历财年／退市公司／无 CWP 引用／部分维度／`<think>` 标签均改为**诚实标注局限性并继续输出**，绝不整单崩溃。 |

### 统一非阻塞降级返回约定（不另造新 Schema，就地扩展各仓现有返回体）

凡由硬拒绝改为 `RELAX` 的路径，**退出码保持 `0`、HTTP 状态保持 `200`**，通过既有结果对象的扩展诊断字段如实告知调用方：
- `warnings: [{code, detail, locator?}]`（如 `limit_reached`, `skipped_entries`, `incomplete_pages`, `scope_fallback`, `coverage_gap`, `stale_metadata`, `provisional_entity`, `single_year_history`, `short_content`, `search_unverified`）
- `skipped: [{ref, reason}]`、`candidates: [...]`（用于多匹配 `ambiguous` 或部分成功）

---

## 三、全 12 模块完整已核实门禁台账（187 条逐条明细）

> 以下全部 187 条均经对应仓 pinned SHA 源码逐行核实（`file:line` 精确可查）。

### M01 `company-wiki`（`e9c3cb84d` — 21 条：`8 REMOVE` / `9 RELAX` / `4 KEEP`）

| ID | 裁决 | 精确位置（`file:line` & 符号） | 现行拒绝条件与被误拒业务 | 治本方案与必写回归测试 |
|---|---|---|---|---|
| `CWP-G01` | **REMOVE** | `document_understanding/structure/table_purpose.py:21,26-95,137-231` (`qualify_table`), `source_catalog/narrative_reading.py:259-263`, `narrative_pdf_candidates.py:221-248,366-382` | 靠硬编码 `产能/门店/客户/订单` 词典＋2M 字符上限丢弃不含该词的表格 → 误删 A/H/美股标准**分部收入与毛利率表**及超大目录表 | 删去 `narrative_reading.py:259-263` 的 `eligible` 丢弃门与 `MAX_PURPOSE_CHARS` 硬拒；`table_role` 改为非阻塞标注。**回归**：喂入无产能关键词的“主营业务分产品/营业收入/毛利率”表，断言全行带 locator 输出。 |
| `CWP-G02` | **REMOVE** | `source_catalog/narrative_reading_admission.py:59-60,100-126` (`is_admitted`), `narrative_support_use.py:20-78`, `narrative_business_policy.py:1272-1334`, `narrative_source_purpose.py:29-32`, `narrative_reading.py:769-779` | 以 `NON_OPERATING_PURPOSES`/`financial_only`/`independent_payload=False` 丢弃片段 → 误删定性战略目录、MD&A 收入驱动阐述及 RF 必需的**收入确认会计政策** | 清退全部语义准入拒收（仅滤空文本/纯页码）；`purpose`/`financial_only`/`support_use` 改作非阻塞标注。**回归**：同篇含定性目录、收入确认政策、MD&A 收入增长说明，断言 3 类全保留。 |
| `CWP-G03` | **REMOVE** | `source_catalog/local_reconcile.py:136-249` (`_sec_cache`), `acquisition.py:319-326` | 坏或过期的可选 SEC `meta.json` 置 `blocks_download=True` → 返回 `BLOCKED`，既不复用好原件也不重采 | `meta.json` 降级为可丢弃缓存：损坏时记警告、跳过缓存直接按原件字节验真或重新采集，永不置 `blocks_download=True`。**回归**：破坏本地 10-K 旁 `meta.json`，断言 `ensure` 告警后成功复用。 |
| `CWP-G04` | **REMOVE** | `automation/narrative_batch.py:211-289,1892-1996` (`_validate_normalization_binding`, `_validate_published_generation`) | `parser_components`/`recipe` 任一小版本差异即抛 `BATCH_FROZEN_BINDING_INVALID` 阻断续跑与摘要复用 | 源身份（`source_id`+`content_sha256`）与软件 recipe 解耦：已发布产物 SHA 一致即复用并记 `recipe_version_drift`，坏缓存单项重建；仅显式 `--pin-generation-sha256` 或未知付费态阻断。**回归**：升级 parser 版本后续跑批次，断言 0 崩溃复用。 |
| `CWP-G05` | **REMOVE** | `source_catalog/activation.py:115-135,199-228,290-296`, `runtime_policy.py:49-85,144-145` | 要求手工 `epoch`/`cohort`/精确 `policy_hash` 且非幂等；坏可选 `runtime_policy.json` 抛 `RuntimePolicyError` | 稳态可见性为默认无条件模式，激活改幂等去 `policy_hash`/`cohort` 门；坏快照记警告并回退稳态。**回归**：损坏 `runtime_policy.json` 仍可解析，重复激活返回幂等成功。 |
| `CWP-G06` | **REMOVE** | `source_catalog/narrative_pdf_page_checkpoints.py:21-28,55-72,100-118`, `narrative_pdf_enhancement.py:43,55-94` | 硬编码 `MAX_PAGES=16`、`MAX_ITEMS=2048`、单页文本 `<=16 KiB`、`MAX_SECONDS=300` 及 6 键 `runtime_versions` 钉死 → 拒 200 页年报中 >16 页扫描表与密表页 | 删除 16 页/2048 项/16 KiB 硬限，改由调用方 `WorkBudget` 控制；版本漂移的页缓存按 cache miss 重算。**回归**：增强 24 页含 32 KiB 密表 PDF，断言全部成功落盘。 |
| `CWP-G07` | **REMOVE** | `source_catalog/narrative_contracts.py:79-80,121-130,295-298,978-1326,1391,1778,1795,2069`, `company_source_index.py:110-116,152,165-176`, `public_canonical_browser.py:208-231`, `public_legacy_source_recovery.py:69-117`, `incremental_discovery.py:236-237,290-326`, `catalog_command.py:977-978` | `_exact` 闭集合拒一切扩展字段；`language` 限 `{zh,en,mixed}`、`source_class` 限 `{filing,transcript}`；legacy 恢复限 `CN`+`<=256` 行；增量发现限 `{CN,HK,US}` | 全部 `_exact` 改必需子集校验；开放 BCP-47 语言、开放 `source_class` 与 ISO 市场码；删 256 行上限。**回归**：反序列化带 `language="ja"`、`source_class="presentation"` 及扩展键的 bundle，恢复 400 行非 CN 文件均成功。 |
| `CWP-G08` | **REMOVE** | `source_catalog/transcript_tool_contract.py:25-26,114-123,150-199`, `transcript_fmp_contract.py:20-39,99-115` | 闭集合、仅 `Z` 时间戳、base64 严回编码、`effective_url!=source_url` 拒重定向、FMP 仅允许 `len(data)==1` 与纯 `YYYY-MM-DD` | 接受任意 RFC-3339 时间戳、标准 base64、同域名规范重定向、扩展字段及 FMP 多版本数组／带时间日期。**回归**：导入 `+00:00` 时间戳 + 2 元素 FMP 数组 + `2025-05-01 17:00:00` 成功。 |
| `CWP-G09` | **RELAX** | `source_catalog/official_discovery.py:432-439,651-669,736-741` | 拒超 `max_items=30`/`max_bytes=8MiB`/`urls=6`/`120s`；单 URL 失败即中止其余全部官方 IR 页 | 删硬上限由 `AcquisitionBudget` 管控；多 URL 发现单页失败记诊断并继续其余 URL 返回部分结果。**回归**：10 URL（1 超时 9 正常）+ `max_items=100` 正常返回 9 页结果。 |
| `CWP-G10` | **RELAX** | `source_catalog/local_read_budget.py:21-26,101-114,148-155,178-179,199-200`, `local_reconcile.py:624,873` | 默认 `max_candidates=16` 超限即 `blocks=True`；单个 OneDrive 占位符或坏 sidecar 中止全目录；宽泛拒 `0x400` reparse point | 默认放大至可配置（如 1024/65536）且截断不置 `blocks_download=True`；占位符与坏 sidecar 逐文件跳过告警；reparse point 仅拦截解析目标逃逸 `allowed_root` 者。**回归**：40 PDF + 1 坏 meta + 1 占位符 + 根内 junction 正常准备。 |
| `CWP-G11` | **RELAX** | `source_catalog/filing_scope_qualification.py:37,47-58,138-165,282` | 仅限 `active=True` 发行人（阻断退市历史回测）、表单仅限 `10-K/10-Q/20-F`（拒加拿大 `40-F`/`10-KT`/`6-K`/`8-K`）、缺 iXBRL DEI 硬拒（拒 2015–2018 纯 HTML 10-K） | 允许历史退市主体（记 `inactive_issuer`）；扩展表单族支持 `40-F/10-KT/6-K/8-K/S-1/F-1`；缺 iXBRL 回退 EDGAR 提交元数据＋封面解析（仅真 CIK 冲突硬拒）。**回归**：退市 10-K、`40-F`、2017 纯 HTML 10-K 均通过。 |
| `CWP-G12` | **RELAX** | `source_catalog/official_source_flow.py:64-65,90-98,108-113,1257-1260` | 限 3 市场/4 语言/20 字符 ID/仅 `utf-8-sig`（拒老中文 `GB18030` 官网页） | 开放市场/语言/64 字符 ID/扩展元数据；HTML 增加 `Content-Type`/`<meta>`→`utf-8-sig`→`gb18030`→`latin-1` 编码探测。**回归**：`GB18030` 中文 IR 页与 `JP`/`ja` 记录成功入库。 |
| `CWP-G13` | **RELAX** | `source_catalog/catalog_command.py:640-654,695-702` | `ensure --mode latest_as_of`（即使只读）强迫 3 个 `--max-download-*` 同传；无 `--allow-download` 传 `--binding-file` 报错 | 缺省参数自动从 `acquisition_config` 填默认值（免费源默认 `$0`），任意单传覆盖；`--binding-file` 作只读范围过滤或提示。**回归**：仅传 `--mode latest_as_of --max-download-seconds 30` 成功执行。 |
| `CWP-G14` | **RELAX** | `source_catalog/lock.py:355-402`, `catalog_command.py:88-121` | 单一全局 `operation.lock` 串行化全库，A 公司长批次阻塞 B 公司交互查询超时 | 锁粒度细化至 `(company_key/source_id)`，SQLite WAL 仅在毫秒级元数据提交时加锁。**回归**：持 A 公司下载锁时并发 `ensure` B 公司零等待完成。 |
| `CWP-G15` | **RELAX** | `parser_adapters/pdf_extract_v3.py:71-95,114-115`; legacy `scripts/pdf_extract_v3.py:36-55,707-758` | 拒 `\r\n`、非 NFC CJK 兼容字、非扫描件 `scan_confidence>0`；旧版强校验中文固定章节与 50k 最小字符 | 适配器自动归一化 `\r\n`→`\n` 与 NFC 并允许 `0<=scan_confidence<=1`（记 warning）；旧版字符/章节降为提示。**回归**：传入 `\r\n` + NFD 字符 + `scan_confidence=0.08` 成功返回。 |
| `CWP-G16` | **RELAX** | `document_normalization/docx_parser.py:39-43,92-105` (`16 MiB` XML), `isolated_ocr.py:53` (`32 MiB`) | 硬编码模块常量无法由调用方覆盖 → 拒大招股书 DOCX 与高 DPI 整页 OCR 传输 | 迁入 `NormalizationLimits`/`OCRLimits` 放大默认（64 MiB / 128 MiB）且允许调用方配置。**回归**：传入 20 MiB `word/document.xml` DOCX 配置上限 64 MiB 成功。 |
| `CWP-G17` | **RELAX** | `source_catalog/narrative_contracts.py:178-206` (`assert_no_physical_paths`) | 对所有自由文本递归正则扫描 `C:\`/`file://` → 软件公司财报正文提及 `C:\Windows\...` 即抛 `PhysicalPathLeakError` | 仅对存储路径键（`file_path`/`local_path`/`staging_path`/`root_path`）强拦截，不再对公司原文／摘要正文文本扫盘路径正则。**回归**：摘要正文含 `C:\Windows\System32` 成功序列化。 |
| `CWP-G18..G21` | **KEEP (4)** | `download_budget.py:11-324` & `resource_budget.py`; `docx_parser.py:65-85` & `limits.py:22,38-82`; `narrative_contracts.py:246` & `filing_scope_qualification.py:58,141,206,312`; `acquisition.py:363` | ① 已配置花费/字节/时间预算 (a)；② ZIP 穿越/炸弹/加密与 workspace 根越界 (b)；③ 单一 Owner 源字节 SHA 一致性与真 CIK 跨公司冲突 (b/c)；④ 显式 `as_of_date` 防未来信息泄露 (c) | **保留理由正当**，不可再放松；保留既有安全与预算反例测试。 |

*(已核实良性 6 处，防误报：`authorization.py`/`close_gap.py` 已退为诊断字段、`SELECT_RESULT_MAX_BYTES` 等旧常量已退役、`source_read_policy.py`/`remediation.py`/`prompt_injection.py` 已退役、`resolver.py:135-142` 已去不完整身份否决、`table_measurements/bindings.py:491-539` 已降级 `partial`、`canary_registry.py`/`proposal.py`/`review_queue.py` 无活跃调用者。)*

---

### M02 `filing-fetch`（`3fd1dbd19` — 11 条：`3 REMOVE` / `5 RELAX` / `3 KEEP`）

| ID | 裁决 | 精确位置（`file:line` & 符号） | 现行拒绝条件与被误拒业务 | 治本方案与必写回归测试 |
|---|---|---|---|---|
| `FF-G01` | **REMOVE** | `scripts/et_v2_contract.py:120-128,165-168,202-207,221-233`, `scripts/transcript_tool_transport.py:180-228,460,478` (`_verified_open`) | 解码重算第 2/3 次 SHA、闭集合强绑 `provider=="fmp"`，且 CWP 入库后再起 `company-wiki open` 子进程强 UTF-8 重读 → 拒 `motley_fool`、扩展字段与非 UTF-8 原始字节 | 彻底删除 `_verified_open` 直接消费 CWP `SourceRef`；去 `et_v2_contract` 重哈希、闭集合与 `"fmp"` 硬编码。**回归**：返回 `motley_fool` + 扩展键且不调用 `open` 子进程即成功。 |
| `FF-G02` | **REMOVE** | `scripts/filing_fetch/domain/operations.py:121-167`, `scripts/ff_source_candidate.py:85` (`CANDIDATE_DETAIL_LIMIT=5`) | 可选诊断候选超过 5 条、多出扩展键或新 `exclusion_reason` 即令整次 CWP 回复判 `invalid_producer_schema` | 删 5 条上限、闭集合与 6 值枚举，开放透传全部诊断候选，单条畸形降为 warning。**回归**：12 条候选含未知 `exclusion_reason` 与扩展键正常解析。 |
| `FF-G03` | **REMOVE** | `scripts/filing_fetch/domain/filing_request.py:137-166`, `scripts/ff_et_process.py:187,192` | 残留 `authorization` 校验块；`ff_et_process.py:187` 硬编码 `"provider": "fmp"` 覆盖调用方指定的 `motley_fool` | 删除旧 `authorization` 强校验（旧字段静默忽略）、配 `ET-G01` 去 `download_authorized` 注入，L187 按调用方／配置真实传 `provider`。**回归**：传 `motley_fool` 无 `authorization` 正确转发 `"motley_fool"`。 |
| `FF-G04` | **RELAX** | `scripts/filing_fetch/domain/filing_request.py:95-112,215-246,256-261`, `scripts/ff_job_contracts.py:169-171,215-219` | 闭集合拒扩展键、市场限 `{CN,HK,US}`、`reuse_only` 禁带 `acquisition_limits` 与 `latest_as_of` 必带矛盾、`max_cost_usd` 正则限 2 位小数 | 允许扩展键；开放 ISO 市场码（无适配器时仅在真需下载时报缺适配器）；`reuse_only` 允许自带 `acquisition_limits`（本地复用不用即可）；`max_cost_usd` 改 `Decimal` 解析。**回归**：`market="JP"`、`reuse_only`+limits、`"0.005"`、扩展键全通过。 |
| `FF-G05` | **RELAX** | `scripts/ff_local_source_prepare.py:24-33,66-67`, `scripts/transcript_reuse_selection.py:177,204,207`, `scripts/ff_job_contracts.py:315-316,371-385` | 本地准备硬限 64 候选/128 MiB；只读 `ff-job get` 对历史作业 `source_ref`/`error`/`cost` 用精确键等值比较，遇新字段直接 `fatal` | 本地准备上限改为可配置放大；全部精确键等值改必需子集检查，保留扩展字段。**回归**：历史作业带扩展 `source_ref`/`cost` 键调用 `ff-job get` 成功。 |
| `FF-G06` | **RELAX** | `scripts/ff_process_transport.py:30,214-216`, `scripts/ff_et_process.py:224-235` | 固定 32 MiB stdout 管道上限；`ff_et_process` 把超时/启动失败一律错归为不可重试 `provider_result_oversized` | 精准分类错误（超时→可重试 `provider_timeout`）；大载荷支持文件输出指针或可配置上限。**回归**：模拟 ET 子进程超时返回 `provider_timeout` (`retryable=True`)。 |
| `FF-G07` | **RELAX** | `scripts/ff_job_store.py:186-191,217-224`, `usecases/job_actions.py:80-85`, `scripts/ff_job_contracts.py:281-290` | 1 份损坏旧 `ffjob-*.json` 瘫痪所有新作业幂等提交；只读 `find_submission` 争排他锁；免费源（`max_cost_usd=="0"`）进采集阶段后也被禁重试 | 损坏旧文件隔离跳过告警；只读查改无锁（依赖原子替换）；`max_cost_usd==0` 允许直接重试，仅付费源保留未知费用防重派。**回归**：含 1 坏旧作业时新提交成功；`$0` CNINFO 作业失败后 `retry` 成功。 |
| `FF-G08` | **RELAX** | `scripts/filing_fetch/usecases/resolve.py:99-112`, `scripts/ff_refresh_deployment.py:52-60` | 本地多匹配候选报错 `upstream_error`；`universe_origin` 仅允许明文 loopback `http://127.0.0.1` | 多匹配返回 `status="ambiguous"`＋候选清单；允许配置 `https://` 与受信任内网白名单 origin。**回归**：返回 2 本地候选映射为 `ambiguous`。 |
| `FF-G09..G11` | **KEEP (3)** | `ff_job_contracts.py:281-290` (`max_cost_usd>0`) & `ff_job_store.py:206-209` & `refresh_reading.py:79-85`; `ff_et_process.py:100-118,254-255` & `transcript_tool_transport.py:75-76`; `ff_process_transport.py:300-347` & `resolve.py:235-239` & `filing_request.py:101,125-126` | ① 付费源（`>0`）未知费用防重派与同幂等键异载荷冲突 (a/c)；② 凭据泄露扫描与剥除 `FMP_API_KEY` 不传给 CWP (b)；③ 共享截止回收进程树、真跨发行人冲突与必填目标参数 (b/c) | **保留理由正当**。 |

*(已核实良性 3 处：`ff_process_transport.py` stderr 诊断不毁 stdout、`operations.py` 畸形可选字段自动剥除、`ff_et_process.py:223` 按调用方 `max_bytes` 缩放。)*

---

### M03 `earnings-transcripts`（`f4edcb854` — 11 条：`2 REMOVE` / `4 RELAX` / `5 KEEP`）

| ID | 裁决 | 精确位置（`file:line` & 符号） | 现行拒绝条件与被误拒业务 | 治本方案与必写回归测试 |
|---|---|---|---|---|
| `ET-G01` | **REMOVE** | `contracts/transcript_preflight.py:60,108-109,147-149`, `providers/transcript_api.py:118-124`, `transcript_candidate.py:61-64`, `transcript_discovery.py:87,99-100,155-158` | 强制每请求带 `"download_authorized": True`，缺或 `False` 即拒 `not_authorized` | 删除 `download_authorized` 门禁（旧调用传入时静默兼容忽略），由调用命令自身表达采集意图。**回归**：不带 `download_authorized` 调 tool CLI 预检通过。 |
| `ET-G02` | **REMOVE** | `contracts/transcript_provider_settings.py:23,49`, `contracts/transcript_preflight.py:193-200`, `cli/scraper_cli.py:83` | `motley_fool_enabled = False` 写死且全仓无任何 env/CLI/配置开关可开启，而 scraper CLI 默认 `--source fool` → 全部免费 Motley Fool 请求必败 `provider_disabled` | 默认启用公开免费源 `motley_fool`（并支持配置/env/CLI 按需关闭），同步修复 `worker.py:45` 闭集合键检查。**回归**：默认 `ProviderSettings()` 跑 `provider="motley_fool"` 预检通过。 |
| `ET-G03` | **RELAX** | `contracts/transcript_preflight.py:64-74,104-105,126-129,247-253`, `transcript_provider_settings.py:16,60`, `providers/transcript_fool.py:271,277` | 闭集合拒扩展键、`request_id > 128` 拒、2 位小数正则、`as_of_date` 拒紧凑/带时间日期、交易所限 `{auto,nasdaq,nyse}` 连根本不用 exchange 的 FMP 全球股票（HK/LSE/TSX/AMEX/OTC）也拦截 | 改必需子集校验、删 128 字符限、`Decimal` 解析费用、ISO 前缀解析日期；exchange 仅作 `motley_fool` URL 提示，永不阻断 `fmp`。**回归**：FMP 请求 `0700.HK`/`hkex`/`0.005`/200 字符 ID/扩展键通过。 |
| `ET-G04` | **RELAX** | `providers/transcript_fmp.py:47-56,93-94,224-228,234-242`, `providers/transcript_api.py:186-196` | FMP 返回 `"2025-05-01 17:00:00"` 触发 `_ProvenanceRejected`；同域 301/参数重排被拒；同季含初版＋更正版 2 份即抛 `ambiguous` 失败 | 解析 `raw_date[:10]` 保留原串；重定向仅校 SSRF 域名白名单；多版本按最新/最完整确定性择优并在诊断附备选清单。**回归**：模拟 FMP 带时间日期 + 301 + 2 版本成功返回最新稿。 |
| `ET-G05` | **RELAX** | `providers/transcript_extraction.py:41,288-300`, `storage/transcript_artifact.py:51,365,399` | `MIN_CONTENT_CHARS=200` 拒简短更新、强制 `<main>` 标签、年份仅 `20\d{2}` 且空格固定 | 非空即成功（`<200` 字记 `short_transcript_warning`）；回退 `<main>`→`<article>`→最大正文块；年份扩至 `(?:19|20)\d{2}` 并支持 `2025Q3`。**回归**：`<article>` 包裹 150 字 `"1999Q4"` 抽取成功。 |
| `ET-G06` | **RELAX** | `storage/lock.py:40-97`, `runtime/transcript_batch_execution.py:293-311`, `cli/translate_cli.py:82-92` | 根目录单一非阻塞 `.instance.lock`（0 等待），抓 AAPL 时同时抓 NVDA 直接退出码 2 | 锁细化到 `(provider, ticker, period)` 并带退避等待与死 PID 清理。**回归**：持 `AAPL` 锁并发抓 `NVDA` 立即成功。 |
| `ET-G07..G11` | **KEEP (5)** | `transcript_fool.py:46-56` & `transcript_fmp.py:38-44`; `retrieval_budget.py` & `preflight.py:231-238`; `transcript_fmp.py:164,168,186`; `transcript_batch_originals.py:234-239` & `transcript_artifact.py:438-467`; `transcript_fool.py:205-208` & `transcript_fmp.py:244-253` | ① HTTPS 主机白名单防 SSRF/密钥外泄 (b)；② 已配置花费/请求/字节/超时预算 (a/b)；③ FMP 密钥泄露扫描 (b)；④ 不可变原件防覆盖与身份冲突 (b/c)；⑤ 显式 `as_of_date` 截止 (c) | **保留理由正当**。 |

*(已核实良性 3 处：`retrieval_protocol.py` 动态按配额传结果、`transcript_artifact.py:453-482` 坏可选 sidecar 降级继续、`transcript_feedback_store.py` 清理死锁不崩业务。)*

---

### M04 `StockInfoDLSimple`（`f7b549312` — 13 条：`2 REMOVE` / `6 RELAX` / `5 KEEP`）

| ID | 裁决 | 精确位置（`file:line` & 符号） | 现行拒绝条件与被误拒业务 | 治本方案与必写回归测试 |
|---|---|---|---|---|
| `SID-G01` | **REMOVE** | `adapters/company_wiki_adapter.py:237-252,353-370` | `discover` 重复跑元数据过滤，`fetch` 重复 stat/读 `%PDF-` 并第 3 次打开文件算 SHA | 在 `CninfoHttpTransport._copy_response` 流式边下边算单次 SHA＋魔数，返回 `FetchedPdf(path, byte_size, sha256)` 供下游直接消费，删重复过滤。**回归**：spy `open`/`sha256` 断言单次流式校验。 |
| `SID-G02` | **REMOVE** | `adapters/company_wiki_adapter.py:100-101,215-217,224-225` (`_DEFAULT_EXCLUDED_TOKENS=("摘要",)`) | 强制并集排除 `"摘要"`，调用方无法关闭 → 审计需核对年报摘要时永远查不到 | 仅在调用方未传 `excluded_keywords` 时作默认，传 `excluded_keywords=()` 或 `include_summaries=True` 即放行。**回归**：传 `excluded_keywords=()` 成功召回年报摘要。 |
| `SID-G03` | **RELAX** | `adapters/cninfo_api.py:148,155,183-194,198-238`, `domain/cninfo_records.py:216`, `config.py:44`, `adapter_input.py:48`, `disclosure_contract.py:59` | 翻页间巨潮 `totalRecordNum` 变 1 条、`totalpages`/`hasMore` 失准、`max_pages=5`（或 1）超页、单条缺 `adjunctUrl` 均整批抛 `discovery_incomplete`/`schema_drift`，丢弃第 1 页已解析最新年报 | 按 `announcementId` 跨页去重；总数/页头矛盾记诊断不中止；单条缺字段跳过记 `skipped_records`；默认翻完（`max_pages` 可选），受限停页时返回已获全部有效公告＋`coverage_partial=True`。**回归**：6 页且中途总数 160→161 + 1 坏行仍返回全部有效公告。 |
| `SID-G04` | **RELAX** | `adapters/company_wiki_adapter.py:34,286-296`, `cninfo_api.py:20` (`LATEST_WINDOW_YEARS=2`) | 2 年窗口无公告即抛 `bounded_discovery_empty`（退出码 1），拒新股与停牌/历史查询 | 窗口期可配置（默认 3–5 年可渐扩），确实无公告返回空元组 `()`＋`confirmed_empty`（退出码 0）。**回归**：新股 0 年报调用 `discover(latest=True)` 返回 `()` exit 0。 |
| `SID-G05` | **RELAX** | `adapters/company_wiki_adapter.py:276-284` | 跨页重叠同 `announcementId` 仅 `secName` 略有变化即抛 `schema_drift` | 按 `announcementId` 确定性去重（择最新规范字段）并记诊断。**回归**：1/2 页同 ID 异简称正常去重。 |
| `SID-G06` | **RELAX** | `adapters/cninfo_api.py:260-268,300` (`resolve_org_id`) | 仅分 `sse`/`szse` 缺北交所（`8/43/83/87/92`→`bj`），且只按年报类别查 `orgId` → 全部北交所及上市未满 1 年新股必败 `org_id_unresolved` | 补全北交所前缀映射；`resolve_org_id` 改查全类别／`topSearch` 股票检索接口。**回归**：解析北交所 `920001` 与仅有一季报的新股 `orgId` 均成功。 |
| `SID-G07` | **RELAX** | `domain/report_metadata.py:20-49` | `_YEAR_RE` 强求年份后紧跟 `年`、半年报缺 `"中报"`/`"中期报告"` → 丢弃 `"2024一季报"`/`"2024年中报"`/`"2024Q3报告"` | 放宽年份后缀匹配并补 `"中报"`/`"中期报告"`，标题缺年份时回退巨潮类别＋公告日期。**回归**：解析 `"2024一季报"`、`"2024年中报"`、`"2025中期报告"` 全部命中。 |
| `SID-G08` | **RELAX** | `domain/disclosure_contract.py:93-94,100-104`, `ports/acquisition_budget.py:67-75` | 禁非定期公告用 `latest_as_of`；已解析的 `YYYYMMDD` 仍被拒；`from_payload` 强求精确 4 键 | 全类别允许 `latest_as_of`；日期归一化为 `YYYY-MM-DD`；预算载荷改必需子集校验。**回归**：`kind="prospectus", as_of_date="20260430"` + 扩展预算键通过。 |
| `SID-G09..G13` | **KEEP (5)** | `cninfo_http.py:43-49`; `company_wiki_adapter.py:343-351` & `download_inventory.py:24-30`; `acquisition_budget.py:90-103` & `cninfo_http.py:72-77,291-334`; `cninfo_http.py:121-150`; `cninfo_records.py:221-222` & `adapter_input.py:59-68` | ① 巨潮主机白名单防 SSRF (b)；② 暂存目录/子路径穿越防护 (b)；③ 响应字节与超时预算 (b)；④ 单一 Owner 防 WAF HTML 冒充 PDF (c)；⑤ 股票代码防串公司与必填目标参数 (b/c) | **保留理由正当**。 |

*(已核实良性 4 处：`run_feedback.py` 不影响业务、`cninfo_identity.py:49-68` 坏缓存告警回退 API、`logger.py`、`work_plan.py` 空计划成功。)*

---

### M05 `revenue-forecast`（`rf-p304-pkg@f7bf8b62c` — 18 条：`7 REMOVE` / `7 RELAX` / `4 KEEP`）

| ID | 裁决 | 精确位置（`file:line` & 符号） | 现行拒绝条件与被误拒业务 | 治本方案与必写回归测试 |
|---|---|---|---|---|
| `RF-G01` | **REMOVE** | `catalog/report_catalog_research_publication.py:363-453,654,950` (`_review`, `import_research_publication`) | 入库强求外部 `publication-review.json` 人工签收回执＋精确哈希＋步数账本 `<=64` → 自动化预测与深度研究入库必败 | `publication-review.json` 降为可选附属元数据（缺或坏只标 `review_status="unreviewed"`），以强预测校验器为唯一入库权威；删 `<=64` 步数限。**回归**：80 步无 `publication-review.json` 顺利入库。 |
| `RF-G02` | **REMOVE** | `catalog/report_catalog_research_publication.py:292-295` (`_budget_and_events`) | 硬要求 `new_source_downloads == 0 and paid_external_model_calls == 0` → 任何真实补采财报或调用 LLM 的预测都无法入库 | 改为核对实际消耗 `<= configured_limit`（若配置了预算）并透明记录实际采集与模型调用数。**回归**：`downloads=2, paid_llm_calls=4` 在预算内入库成功。 |
| `RF-G03` | **REMOVE** | `catalog/report_catalog_research_capture.py:18-20,78-82,165-220,238-242` | 硬限单文件 8 MiB / 总证据 32 MiB / 10 万节点 / depth 64 / 512 事件＋二次全量重读 `recheck()` → 拒大型集团研究包 | 删全部固定字节/节点/深度/事件数硬限，JSONL 流式读取，单遍读取算 SHA 删 `recheck()`。**回归**：1,000 行事件与 12 MiB 结果 JSON 正常入库。 |
| `RF-G04` | **REMOVE** | `catalog/report_catalog_lineage.py:60,87-96` | 拒超 512 字符 ID / 4096 定位符 / 8192 摘录 → 长分部收入表原文摘录直接崩溃 | 删 512/4096/8192 字符上限，仅校验非空字符串，完整保留原文表摘录。**回归**：20,000 字符完整表摘录无损返回。 |
| `RF-G05` | **REMOVE** | `catalog/report_catalog_source_alias.py:119-120` (`_assert_proof_pathless`) | `depth <= 24` 硬拒深层集团证明 JSON | 改迭代栈遍历去 `depth<=24` 上限。**回归**：40 层嵌套合法 proof 无异常。 |
| `RF-G06` | **REMOVE** | `catalog/report_catalog_rf_job_import.py:47-48,106-144` (`validate_source_export`) | 硬限 8 MiB、闭集合校验 CWP `SourceExport v2`、要求 `spans==[]` 并重算哈希 → CWP 任一扩展字段或非空 spans 即拒导入 | 删 8 MiB 上限，改必需子集校验，允许非空 `evidence_spans` 与扩展字段。**回归**：10 MiB 含扩展字段与非空 spans 的 CWP 导出包成功导入。 |
| `RF-G07` | **REMOVE** | `catalog/report_catalog_research_publication.py:456-525` (`_recovery`) | 硬编码单次历史文件 `web-capture-q3-2026` / `annual2025-source-record.json` → 其他季度/年份触发回退即崩 | 删除 Q3-2026 硬编码分支，改通用 `source_evidence` 清单绑定。**回归**：无 `q3-2026` 文件的 FY2026 Q1 出版入库成功。 |
| `RF-G08` | **RELAX** | `reporting/forecast_application.py:18-51` (`run_forecast`) | `mode="draft"` 先执行了全部正式发布硬门再标记 draft，与 docstring 自相矛盾 | `mode="draft"` 仅跑数学/结构校验，缺失维度/覆盖/采集收据收入 `draft_limitations` 并标 `formal_output_mode="draft"`。**回归**：缺 4 维度与 capture 的草稿输入 `mode="draft"` 返回完整草稿与局限列表。 |
| `RF-G09` | **RELAX** | `contracts/document.py:195-199,264-267` (`validate_historical_revenue`) | 强制非 pre-revenue 至少 2 年且年份严格连续 → 拒单年 IPO、分拆公司与变更财年终点的公司 | 允许 `>=1` 个基准年与非连续年份，记入 `single_year_history`/`non_consecutive_historical_years` 并反映在置信度。**回归**：1 年历史 `[2025]` 与跳年 `[2022,2024,2025]` 均算通。 |
| `RF-G10` | **RELAX** | `contracts/document.py:966-1007,1141-1146,1197-1201` (`validate_source_coverage`) | 参数引用的历史年报 `covers_until="FY2025"` 小于预测年 `FY2027` 即硬拒 → **几乎所有真实 3 年预测被拒！** | 降级为结构化审计警告写入 `result["coverage_gaps"]` 与置信度局限，绝不阻断计算。**回归**：FY2026–2028 预测引用 `covers_until="FY2025"` 年报顺利通过并产出 `coverage_gaps`。 |
| `RF-G11` | **RELAX** | `contracts/document.py:1138,1186`, `contracts/evidence.py:381-458`, `contracts/source_clock.py:106-107,155-165` | 强制全来源带完整 `capture`、拒无发布日期资料、且强制 `accessed_date==captured_date==read_at.date()` → **北京时间 00:00–08:00 采集必然触发 `source_clock_conflict`！** | 改 UTC 时刻带 ±24h 边界容差；无发布日期标 `availability_status="unknown"`（0 新鲜度分）；外部基准源无 CWP capture 标 `unverified_external` 不阻断。**回归**：`2026-04-01T17:00:00Z` 配 `2026-04-02` 本地日 + 无日期 IR 稿通过。 |
| `RF-G12` | **RELAX** | `engine/research/targets.py:127-250` (`validate_management_target_coverage`) | 强求全部沟通类别齐全且任一 `not_available` 必附机器生成 `search_event` 哈希回执 → 拒无投资者日的 A/H 股公司 | 缺项记为 `not_checked`；`not_available` 仅需非空文字 `rationale`，`search_event` 改可选加强项。**回归**：A 股 `investor_day="not_available"` 无 `search_event` 通过。 |
| `RF-G13` | **RELAX** | `engine/research/coverage.py:21-134` (`validate_research_coverage`) | 强求 9 个研究维度全填且禁用上下文未入公式参数 | 缺维度自动填入既有 `gap_messages`（`not_checked`）；上下文参数记 `unmodeled_parameter_ids` 不崩溃。**回归**：4 维度 + 1 行业基准参数顺利算出。 |
| `RF-G14` | **RELAX** | `contracts/company_wiki_original.py:140-218,338-355`, `sources/company_wiki_source_v2.py:64-76`, `sources/company_wiki_narrative_contracts.py:40-62,104-116` | 闭集合校 CWP 候选/清单/bundle 并整文件重算 100 MB PDF SHA-256 | 全部改必需子集校验；内部受信任 CWP CLI 读取信任已验 `read_receipt`（仅 `--reverify-bytes` 或外部非受信任字节入口重算）。**回归**：CWP 候选含新字段免重哈希通过。 |
| `RF-G15..G18` | **KEEP (4)** | `jobs/rf_job_view.py:134-152,199-201` & `rf_job_facade.py:140-143`; `jobs/rf_job_store.py:75-78,165-168` & `rf_job_deployment.py:88-98,117-122`; `reporting/trust_anchor.py:16-40` & `contracts/document.py:151-155,213-222,280-284` & `source_clock.py:102`; `catalog/report_catalog_deployment.py:114-118,152-162` | ① 未确认外部效果不盲目自动续跑 (a)；② 路径 containment、同幂等键异载荷冲突与配置花费上限 (a/b/c)；③ 有限数/非负收入/输入哈希绑定/严格大于 `as_of_date` 防未来泄露 (c)；④ 只读 `--owner-root` 禁写保护 (b) | **保留理由正当**。 |

*(已核实良性 5 处：`company_wiki_narrative_contracts.py` 已把 `BODY_LIMIT=None`、`publication_registry.py` I/O 失败降级 `unavailable`、`revenue_attestation.py` 降级 `unattested`、`processed_artifact_canary.py` 已退役、`confidence.py` 仅折减评分不拒单。)*

---

### M06 `revenue-forecast-audit`（`7c37e5f0f` — 13 条：`6 REMOVE` / `4 RELAX` / `3 KEEP`）

| ID | 裁决 | 精确位置（`file:line` & 符号） | 现行拒绝条件与被误拒业务 | 治本方案与必写回归测试 |
|---|---|---|---|---|
| `RFA-G01` | **REMOVE** | `rf_audit/review/evidence/definitions.py:35-43,117-135` (`DEFAULT_LIMITS`, `normalize_limits`), `evidence/reader.py:29-39` | 硬限单文件 **1 MiB** / 总 8 MiB / 128 文件 / 4096 事件，且 L130-133 **明令禁止调用方调高超过 1 MiB** → 审真实 RF 预测 JSON 必败 | 删 `<= DEFAULT_LIMITS[key]` 上限禁令，默认全部设 `None`（仅校 `value > 0`），允许按调用方预算自由配置。**回归**：默认与显式 20 MiB 读 5 MiB 预测 JSON 均 `OBSERVED`。 |
| `RFA-G02` | **REMOVE** | `rf_audit/review/summary_review_contracts.py:35-44,118,133,144,175,197`, `cli/summary_review_import.py:21-22`, `summary_review_packet.py:26-27,34-35,65`, `summary_checkpoint_observations.py:16-17`, `summary_import/inventory.py:41-48`, `bundle.py:47-51`, `summary_packet/comparison.py:79-85` | 输入 8 MiB / 输出 16 MiB / 4096 行 / 16384 引用硬限且禁止上调 → 全年财报+电话会摘要复核必崩 | 全部默认改 `None`，完整结果落盘不因体积拒写。**回归**：导入 12 MiB（5,000 片段）并输出 20 MiB 对比包 exit 0。 |
| `RFA-G03` | **REMOVE** | `rf_audit/pool/contracts.py:73-88,135-147`, `pool/store.py:72-82` | 观测 64 KiB / 审计池状态 **256 KiB** / 文本 256 字 / 引用 `<=16` → 30+ 公司审计池或详尽 P0 根因直接 `state_too_large` 瘫痪 | 删除 64 KiB / 256 KiB / 256 字 / 16 引用硬限，原子完整落盘（可按轮次归档分片而不拒写）。**回归**：写入 50 公司（>300 KiB 状态）含 25 引用 + 1000 字描述正常读写。 |
| `RFA-G04` | **REMOVE** | `rf_audit/capture/blob_store.py:91,115-120` (`AuditBlobStore.__init__`) | `scandir` 超过 **4,096 文件**即永久抛 `audit_blob_inventory_file_limit`，目录有任意子目录/非普通文件即崩 | 删 4096 硬限，改 2 位哈希前缀分桶按需 stat，忽略无关杂项（目标路径仍禁 symlink）。**回归**：5,000 个 blob + 子目录环境正常冻结新输入。 |
| `RFA-G05` | **REMOVE** | `rf_audit/review/audit_contracts.py:106-116` (`resolve_json_pointer`) | JSON pointer 限长 4096 / 深度 128 | 删长度与深度硬限（迭代循环本身 O(n) 无栈溢出）。**回归**：解析 6,000 字符 / 150 层 RFC6901 pointer 成功。 |
| `RFA-G06` | **REMOVE** | `rf_audit/review/execution_request.py:155-200` (`native_control_observation`) | 硬编码 3 适配器白名单、闭集合校 `filing-fetch` `acquisition_limits`、仅认 CWP `narrative-batch/1..2` | 未知适配器与未知键改尽力提取已识成本/超时键＋`observed.status="unmapped"` 诊断，绝不拒单。**回归**：传 `narrative-batch/3` 与带额外 `max_items` 的 FF 请求通过。 |
| `RFA-G07` | **RELAX** | `rf_audit/capture/request.py:5-6` (`DEFAULT_LOG_BYTES=1 MiB`, `4 MiB`), `capture/runner.py:175,202,272`, `review/status_join/admission.py:39-44` | 1 MiB 静默截断子进程 stdout 置 `output_complete=False`，连锁导致 `status_join` 与 RF 拒收整阶段 | 全量 stdout/stderr 直接流式落盘（默认无硬截断），预览尾读只在展示时做；放宽/取消 4 MiB 输入冻结限。**回归**：捕获 3 MiB stdout + 6 MiB 输入 `output_complete=True`。 |
| `RFA-G08` | **RELAX** | `rf_audit/review/execution_request.py:58-60,71-115,263-276` | 未知 cap 键、`profile_mismatch`、模板新增收紧 cap、可选配置改 1 字节触发 `config_fingerprint_mismatch` 均硬拒 | 允许模板收紧 cap；未知键与非 pin 配置指纹漂移降级为诊断告警，仅拦截费用/token/超时预算放大。**回归**：模板新增 `max_tokens=5000` + 编辑配置文件正常构建。 |
| `RFA-G09` | **RELAX** | `rf_audit/review/numeric_audit.py:82-86` | 0 行数值账本抛 `ValueError` 崩溃（阻断 pre-revenue / 定性研究审计） | 返回 `status="NOT_APPLICABLE", rows=[]`。**回归**：空账本返回 `NOT_APPLICABLE` 无异常。 |
| `RFA-G10` | **RELAX** | `rf_audit/observability/packet.py:129-145` | 坏可选 `.ready` sidecar 阻断读取完整合法数据包 | 记诊断告警并回退直接校验消费完整包体。**回归**：截断 `.ready` 旁放完整包体仍消费成功。 |
| `RFA-G11..G13` | **KEEP (3)** | `execution_request.py:286-290`; `execution_request.py:273-276` & `blob_store.py:130-133,163-169` & `evidence/reader.py:77-88`; `pool/store.py:88-90` & `core/file_lock.py:18-68` | ① 凭据泄露进请求/argv 防护 (b)；② 费用预算放大拦截、显式磁盘预算与根目录 containment (a/b)；③ 禁覆盖已有历史状态与 OS 内核写锁 (b) | **保留理由正当**。 |

*(已核实良性 3 处：`file_lock.py` 已用 OS 内核锁、`analyst_risk`/`measure_evidence` 只产诊断不崩溃、`observability/feedback.py` 降级告警。)*

---

### M07 `StockWiki`（`3e0c0f37f` — 20 条：`12 REMOVE` / `5 RELAX` / `3 KEEP`）

| ID | 裁决 | 精确位置（`file:line` & 符号） | 现行拒绝条件与被误拒业务 | 治本方案与必写回归测试 |
|---|---|---|---|---|
| `SW-G01` | **REMOVE** | `stockwiki/quick_scan_refresh_approval.py:16-31,39-68,120-181` (`confirm_in_terminal`, `RefreshApprovalService`) | **活跃 `isatty()` 终端门禁 #1**：非 TTY 即抛 `refresh_interactive_confirmation_required`，强求手打 `CONFIRM <id>`＋策略/预览 SHA 锁 | 彻底删除终端确认与预览→确认握手；刷新请求直接表达意图并走预算校验执行。**回归**：`stdin=DEVNULL` 非 TTY 子进程刷新成功。 |
| `SW-G02` | **REMOVE** | `stockwiki/quick_scan_refresh_delegation.py:91-165,203-216,237-247,330-592` | 单次动作过期委托 JSON、撤销库、双重检签（仅为绕过 `SW-G01` 而生）→ 批量／超时即败 | 随 `SW-G01` 整套删除 `DelegatedApprovalService`/`DelegationStore`。**回归**：零 `delegations/` 文件多公司刷新成功。 |
| `SW-G03` | **REMOVE** | `stockwiki/quick_scan_work_decision_owner.py:140-141,193-216,301-379,546-1084`, `quick_scan_work_delegation.py:70-160` | **活跃 `isatty()` 终端门禁 #2** ＋ `<=24h` 工作决策委托链 ＋ 8 MiB 请求上限 → 阻断自动重试与结果裁决 | 改为幂等本地工作决策记录（受租约与配置预算约束），删 TTY 与 24h 委托链。**回归**：非 TTY 无委托提交重试与响应裁决成功。 |
| `SW-G04` | **REMOVE** | `stockwiki/quick_scan_saved_research_publication.py:106-198` | L170 默认禁用（`saved_research_publication_default_disabled`），须先签发一次性过期能力 JSON 绑定精确 `idempotency_key`/SHA | 默认启用保存研究发布，仅验数据完整性与非破坏性追加。**回归**：`publication_config_reader=None` 直接发布成功。 |
| `SW-G05` | **REMOVE** | `stockwiki/quick_scan_qualification_review.py:29-75,118-145`, `quick_scan_execution_qualification.py:22,55-75` | **活跃 `isatty()` 终端门禁 #3** ＋过期资质白名单（限 3000 股/2000 字段）＋32 KiB / 2000 字 / 100 证据硬限 | 删除 TTY、过期白名单与全部字节/字数/条数上限，直接按主体＋观测 SHA 记账。**回归**：非 TTY 150 证据＋4000 字备注无策略文件授予成功。 |
| `SW-G06` | **REMOVE** | `stockwiki/quick_scan_refresh_records.py:23-25,48,67-77,91,104-106` | **512 文件 / 64 MiB 永久瘫痪上限** ＋ **`O_CREAT\|O_EXCL` 崩溃后永久死锁不清理** | 换用 OS 内核锁（崩溃自动释放），改 SQLite 或自动归档去 512/64 MiB/8 MiB 硬拒。**回归**：写 600 条＋模拟强杀持锁进程后第 601 条立即成功。 |
| `SW-G07` | **REMOVE** | `stockwiki/quick_scan_query_capture.py:12-16,42,134-142,182-183,196-197`, `quick_scan_query_v2.py:39-40` | 32 快照 / 16 MiB 单快照 / 64 MiB 总上限 ＋ 1 小时硬过期 `snapshot_expired` | 改 LRU 淘汰未 pin 快照去硬拒、去 16/64 MiB 限、1 小时过期改为 `stale_snapshot` 提示或透明重查。**回归**：第 35 个 25 MiB 快照 2 小时后仍可读。 |
| `SW-G08` | **REMOVE** | `stockwiki/dashboard_issuer_proof.py:114-116,237-238,297-299,437-438` | 请求 64 KiB / 嵌套深度 **`MAX_JSON_DEPTH=6`** / 响应 1 MiB → 集团多挂牌证明报 `STATE_UNAVAILABLE` | 删除 64 KiB / 深度 6 / 1 MiB 硬限，大响应流式／分页输出。**回归**：10 层嵌套请求 + 2.5 MiB 证明响应成功。 |
| `SW-G09` | **REMOVE** | `dashboard_research_source_client.py:16,91-96` (`1 MiB`), `dashboard_research_binding_contract.py:34-37,126-127,167-168,304` (`200/500字`, `256 KiB`), `public_analysis_subject.py:44-47,126,212-213` (`256 KiB`/`64 KiB`/`limit<=50`) | 全线小字节／小字数表示硬拒 → 阻断详尽绑定理由、大 CWP 引用证明与大集团主体列表 | 删除全部表示层字节/字数硬限，分页参数开放。**回归**：1200 字理由 + 3 MiB CWP 引用 + 512 KiB 主体表全部通过。 |
| `SW-G10` | **REMOVE** | `storage/c06_source_queries.py:28-29,167-168` (`5000行`/`8 MiB`), `quick_scan_facts_contract.py:36-37,84-85,162-163,178,461` (`16 MiB`/`512 KiB`), `quick_scan_query_contract.py:33-34`, `assessment_manifest.py:16,126-127,387-388` (`512题`) | 超 5000 行 / 8 MiB / 512 KiB 观测 / 512 题即拒 → 阻断全市场 A+H+美股池查询与扩展题库 | 删固定行/字节/题数硬限，大查询走 SQLite 游标流式分页。**回归**：6000 行 12 MiB 查询 + 1 MiB 观测 + 600 题清单全通。 |
| `SW-G11` | **REMOVE** | `quick_scan_query_pool_assessment.py:74`, `quick_scan_module_refresh.py:281`, `dashboard_research_binding_owner.py:272` | 并发更新无关路由/策略即中止只读查询/规划 | 只读走单一 SQLite WAL 事务快照并附修订号，不因并发写中止读。**回归**：读过程中并发改无关路由仍成功。 |
| `SW-G12` | **REMOVE** | `stockwiki/_source_reader_v2_wire.py:330-409`, `stockwiki/_narrative_bundle.py:47-80` | 闭集合校 CWP 清单/选择、封闭 `quality_flags` 白名单并逐 span 重算哈希 | 改必需子集校验、开放字符串 `quality_flags`、信任 CWP 已验导出免逐条重哈希。**回归**：含新清单字段与 `"ocr_table_reconstructed"` 标志无损接收。 |
| `SW-G13` | **RELAX** | `stockwiki/assessment_registration.py:178-195` | 缺 1 道曾发布题目即 `manifest_incomplete` 拒整次评估登记 | 登记为 `coverage_status="partial"`＋`uncovered_published_question_ids`。**回归**：20 题后登记 5 题聚焦评估成功。 |
| `SW-G14` | **RELAX** | `dashboard_research_binding_proof.py:62-101,208-220`, `dashboard_research_binding_owner.py:61-68,88-155` | 临时实体或无 CWP 引用原件即拒绑定公司档案 | 允许以 `proof_status="provisional_binding"`/`"uncorroborated"` 绑定（仅真跨主体冲突硬拒）。**回归**：0 CWP 引用临时主体成功绑定。 |
| `SW-G15` | **RELAX** | `stockwiki/quick_scan_import.py:151,174,414,441-452` | 拒未知字段与非空 `extensions` | 允许扩展字段与非空 `extensions` 透传。**回归**：带 `extensions={"producer_hint":"v2"}` 导入成功。 |
| `SW-G16` | **RELAX** | `stockwiki/quick_scan_freshness.py:96-137`, `quick_scan_rules.py:294,322` | `routing_fingerprint` 变动即判缓存失效强迫重花钱；规则评估把微过期值清空为 `unknown` | 以 `question_fingerprint` 判兼容性（路由元数据变更不失效答案）；无发布日回退 `observed_at` 标注；规则支持 `allow_stale=True` 带过期标记。**回归**：改 `routing_fingerprint` 保持 `question_fingerprint` 仍命中复用。 |
| `SW-G17` | **RELAX** | `stockwiki/quick_scan_refresh.py:174-180,262` | 20 家批量刷新只要 1 家缺配置/越界即整批失败 | 分流为 `planned` 与 `skipped_entities`，有效 19 家继续执行。**回归**：5 有效 + 1 未登记实体成功规划 5 家。 |
| `SW-G18..G20` | **KEEP (3)** | `quick_scan_refresh.py:201`; `quick_scan_import.py:207-230,401-405` & `dashboard_research_binding_owner.py:148,262`; `c06_source_queries.py:38-57` & `quick_scan_query_capture.py:26-28` & `quick_scan_refresh_records.py:40-42` | ① 显式 `cost_cap_micros` 费用天花板 (a)；② 载荷哈希防篡改、防模型自授正式信任与防跨公司覆盖绑定 (b/c)；③ 文件系统路径穿越与 symlink 逃逸防护 (b) | **保留理由正当**。 |

*(已核实良性 4 处：`_narrative_wire.py` 旧上限已无引用、`public_research_view.py` 仅标 `stale`/`truncated` 不拒单、`quick_scan_rows.py` 仅 UI 截断预览、`document_signals.py` 单条滤幻觉保其余信号。)*

---

### M08 `invest-quick-scan`（`iq-si@c27da34bf` — 21 条：`10 REMOVE` / `7 RELAX` / `4 KEEP`）

> **交叉核验确认**：`iq-si` 与 `origin/master` 均确认 **0 处 `isatty()`**（3 处 `isatty()` 全部位于 `StockWiki`）；IQS 的核心阻塞是下面 10 条跨仓委托／权限／曝光审批／R7 字节门。

| ID | 裁决 | 精确位置（`file:line` & 符号） | 现行拒绝条件与被误拒业务 | 治本方案与必写回归测试 |
|---|---|---|---|---|
| `IQS-G01` | **REMOVE** | `workbench/dashboard_prepare.py:176-186,878,1114-1138`, `dashboard_configuration.py:136-138` | 4 跳串行外部 CLI（预览→装委托 TTL 900..86400s→委托确认→StockQA 准入）才准启动一次扫描 | 折叠为单步范围/题库解析＋幂等工作登记，零委托文件、零确认记录、零 TTL。**回归**：无 StockWiki 委托 CLI 时 `PrepareGateway.apply()` 一步成功。 |
| `IQS-G02` | **REMOVE** | `workbench/dashboard_execution.py:427-456,507-509,566-607,838,1071` (`_registered_permissions`, `_seal_preflight`) | 启动、续跑甚至**只读封存已付费 LLM 响应**都必查未过期委托权限 → 委托过期连**已花钱买回来的答案都拒绝落盘**！ | 删除 `_registered_permissions` 与 `confirmation_id`，永远允许已收到响应的封存与恢复，执行只受配置花费预算约束。**回归**：委托过期 24h 后仍成功封存已落盘付费响应并支持启动。 |
| `IQS-G03` | **REMOVE** | `execution/search_exposure_contract.py:22-85`, `search_exposure_binding.py:24-66`, `search_checkpoint_binding.py:21-68`, `foundation/search_receipt.py:85-97` | 强求额外“owner 批准的搜索曝光 JSON”并按 SHA 绑定策略单元 → 阻断已配置搜索源正常运行 | 删整套 `search_exposure` 审批文档链，搜索仅受标准策略中 `max_search_cost_micros`/`max_search_queries` 约束。**回归**：无 `search_exposure` JSON 绑定合法搜索回执成功。 |
| `IQS-G04` | **REMOVE** | `tools/deployment_contract.py:95-145,229-315` (`command_decision`) | 要求 G0–G6 发布门禁齐全、`release_set_id` 精确匹配、活探针限 1 请求 | 运行时派发仅查运行安全（复用活跃运行、遵循预算耗尽），移除 G0–G6 与发布集标签锁。**回归**：无 G0–G6 证据调用 `command_decision("start")` 返回 `accepted`。 |
| `IQS-G05` | **REMOVE** | `questions/routing.py:532-545,900-901` | 启用投资透镜强求闭集合 `{actor, reason, valid_until}`，过期后复跑路由直接报错 | 接受纯透镜 ID 列表与无过期时间的手动覆盖（`reason` 可选）。**回归**：无 `valid_until` 的透镜与手动覆盖解析及执行均通过。 |
| `IQS-G06` | **REMOVE** | `query/refresh_contract.py:50,91-92,396,422`, `refresh_contract_cli.py:40` | 写死 `requires_user_confirmation=True`、预览过期硬拒、8 MiB 上限与精确 4 键校验 | 取消确认强制与预览过期硬拒（改年龄元数据）、删 8 MiB 限、改必需子集校验。**回归**：12 MiB 预览 24h 后校验通过且 `requires_user_confirmation=False`。 |
| `IQS-G07` | **REMOVE** | `query_contract.py:30-31,56-57,69-70,161-162,460-464`; `query_facts_contract.py:41-42,85-86,155-156,478`; `query_research_contract.py:14-16,22,71-72,108`; `query_pool_contract.py:14-15,45,50-51,89,166`; `query_review_lead_contract.py:12,17`; `dashboard_http.py:10,136-137,158-159`; `owner_job_cli.py:33,49-50`; `dashboard_prepare.py:35,65-66,201-212,467-468,905-906,1185-1186`; `dashboard_requests.py:187,272,326`; `dashboard_job_facade.py:75-79,955-956` | 9 个文件布满 64 KiB / 512 KiB / 1 MiB / 8 MiB / 16 MiB / 1000 线索 / depth 20 / 50 条分页 / 5 页上限 | 全部合同与内部 IPC 取消固定表示字节/行数/深度拒收，改游标分页；回环 HTTP `MAX_BODY` 放宽至可配置大上限（如 128 MiB）无 depth 64 拒收。**回归**：12 MiB 档案 + 1500 线索 + 2 MiB 回环 POST 全部通过。 |
| `IQS-G08` | **REMOVE** | `workbench/dashboard_requests.py:33-55` (`ResultSnapshots.read`) | 搜索快照 15 分钟过期或配置微变即返 `409 snapshot_expired`；`offset>0` 无 token 返 `409` | 快照缺失或过期时透明重跑确定性查询并返回新 token＋`snapshot_refreshed=True`（HTTP 200）。**回归**：过期 token 与无 token 翻第 2 页均返 200。 |
| `IQS-G09` | **REMOVE** | `workbench/dashboard_job_facade.py:52-55,150-152,182-185` | `LIMITS_REF_REGISTRY` 硬编码仅 2 项；`scan_kind!="formal"` 直接 `409 draft_scan_not_exposable` | 动态从配置解析 `limits_ref`；放行 `draft` 作业并在视图与产出显式标注 `scan_kind="draft"`。**回归**：自定义 `limits_ref` + `scan_kind="draft"` 提交成功。 |
| `IQS-G10` | **REMOVE** | `query/query_contract.py:158-436`, `query_pool_contract.py:69-235`, `foundation/contract_validation.py:233-316,480-484`, `answers/standard_answers.py:238-384` | 跨层重复解码重哈希 StockWiki 观测、禁未注册扩展、且**强制要求成功答案必带外部网页搜索回执**（阻断纯本地 CWP 财报回答！） | 信任 StockWiki 投影、允许扩展透传、当 `search_enabled=False`（本地财报源）允许 `search_receipt_ref=None`。**回归**：纯本地财报答案无 `search_receipt_ref` 且带扩展字段校验通过。 |
| `IQS-G11` | **RELAX** | `workbench/dashboard_job_facade.py:848-868` (`_dispatch_action`) | `cancel` 永返 `409 cancel_unsupported`，`retry` 永返 `409 retry_forbidden`（哪怕已确认未发出！） | `cancel` 映射协作暂停/排空；`retry` 在 `not_sent`/`failed_retryable` 放行，仅 `uncertain`/`leased` 保持阻塞。**回归**：未发送即失败的作业 `retry` 与运行中批次 `cancel` 均成功转换状态。 |
| `IQS-G12` | **RELAX** | `workbench/dashboard_batches.py:39,165-213,393-415,707-855`, `dashboard_configuration.py:163` | 强绑全 scope 不可选子集、并发硬限 `1..4`、僵尸批次因 PID 消失无法放弃永锁公司 | 允许子集 scope 选择；并发按 provider 配额配置（`>=1`）；提供 `--force-abandon` 记孤儿诊断并释放公司锁。**回归**：并发 8 跑实体子集 + 强制放弃消失 PID 僵尸批次均成功。 |
| `IQS-G13` | **RELAX** | `workbench/dashboard_prepare.py:562-607,697-760,944-1017` | 无活跃挂牌即拒（阻断退市/私企）、强求预注册路由、单题缓存更新致 `preview_stale`/`cache_no_longer_reusable` | 无挂牌走实体级 scope（挂牌题标 `not_applicable`）；缺自定义路由回退默认 `common`；`apply` 自动调和新增新鲜缓存。**回归**：退市无挂牌无自定义路由主体准备并执行成功。 |
| `IQS-G14` | **RELAX** | `questions/routing.py:249-304,344-455,548-605,834-926` | 拒复跑历史路由、禁人工覆盖 `distressed`/`recovery` 误报、`--limit 10` 低于路由题数直接崩溃 | 兼容模式复跑历史路由；人工覆盖放行并标 `override_suppressed_signal=True`；预算题数不足时按优先级截取并列 `budget_truncated_questions`。**回归**：覆盖 `distressed` + `maximum=10` 截取 18 题路由均成功。 |
| `IQS-G15` | **RELAX** | `foundation/identity_contract.py:188-592`, `analysis_subject_contract.py:63-135` | 强求受信任 MIC 市场表、禁临时实体带 ADR 比率或并表范围、拒旧读者读 v2 实体 | 未知市场/缺 MIC 标 `unverified`；临时 ADR/并表标 `provisional`；v2 向下兼容投影。**回归**：无 MIC 的临时 ADR 与含临时子公司并表主体校验通过。 |
| `IQS-G16` | **RELAX** | `answers/standard_answers.py:123-204,422-455` | 拒空事实列表（如“0 起重大诉讼”）、仅许已验实体建观测、拒历史包复跑 | 允许临时实体（标 `provisional`）、允许带证据解释的空 `fact_items=[]`、允许历史包显式复跑。**回归**：临时实体 + 0 诉讼事实观测构建成功。 |
| `IQS-G17` | **RELAX** | `workbench/iqs_temporal_vendor/assess.py:198-285,452-585` | 验证回执过期或新增第二上市导致 `identity_revision` 升级即判 `blocked_context`/`refresh_required` 浪费重扫费 | 仅真主体/范围/截止冲突判阻塞，其余降级 `reuse_with_advisory` 复用已有答案。**回归**：`identity_revision 1→2` + 回执过期仍复用。 |
| `IQS-G18..G21` | **KEEP (4)** | `providers/model_policy.py:11-50` & `exchange_contract.py:169-170`; `dashboard_configuration.py:53-57` & `dashboard_execution.py:1205` & `dashboard_prepare.py:400-410` & `standard_answers.py:78-107`; `work_contract.py:254-275` & `dashboard_execution.py:503,1005,1066`; `work_contract.py:76,119-121` & `exchange_contract.py:37-58` & `dashboard_job_facade.py:316,345` & `standard_answers.py:620` | ① 配置花费/并发上限 (a)；② 禁内联密钥/路径穿越/隐藏通道净化 (b)；③ 未知在途付费防重派与排空保护 (a)；④ 未来时间防穿越、包哈希防篡改、幂等冲突与不可变观测防覆盖 (b/c) | **保留理由正当**。 |

*(已核实良性 3 处：全仓 0 `isatty`、`thin_scan.py` 无审批门且截断自动重试、`scan_result_check.py` 纯只读诊断。)*

---

### M09 `investment-dashboard`（`c7a4fafe5` — 19 条：`7 REMOVE` / `7 RELAX` / `5 KEEP`）

| ID | 裁决 | 精确位置（`file:line` & 符号） | 现行拒绝条件与被误拒业务 | 治本方案与必写回归测试 |
|---|---|---|---|---|
| `DASH-G01` | **REMOVE** | `backend/dashboard/adapters/iqs/quickscan_projection.py:203-207,220-222,283-287,300-302`, `quickscan.py:58-59`, `apps/web/src/features/quickscan/QuickScan.tsx:29-33,49-51,89-93,202` | 仅展示 `status=="formal"` 且含 `release_authority` 的结果，隐藏 `draft`/`fact`，且 IQS 输出 `aggregate_score` 即判 `incompatible` | 全部投影展示，前端以徽章区分“草稿/未复核”与“正式”并直接渲染 `aggregate_score`。**回归**：`status="draft"` 无 `release_authority` 带 `aggregate_score=7.8` 返回 200 并渲染。 |
| `DASH-G02` | **REMOVE** | `backend/dashboard/storage/views.py:30-36,42` | 限最多 100 个保存视图、单视图 64 KiB、列表硬限 `LIMIT 100` 无分页 | 删 100 条与 64 KiB 上限，加游标分页。**回归**：存 150 视图含 128 KiB 载荷全部 200 并完整分页读回。 |
| `DASH-G03` | **REMOVE** | `backend/dashboard/transport/http.py:108-109`, `adapters/cwp.py:341`, `research.py:29`, `narrative.py:56`, `quickscan_projection.py:266,344` | 多余 URL 查询参数返 400；适配器运行时用冻结 OpenAPI 闭集合重检上游响应，上游加 1 扩展字段即 502 | 忽略未知查询参数；适配器改按需投影（宽容读取），严格 schema 校验仅留契约单测。**回归**：带 `?foo=bar` 与上游扩展键返回 200。 |
| `DASH-G04` | **REMOVE** | `backend/dashboard/application/use_cases/capabilities.py:51-57` | 上游能力超 32 项或原因超 512 字符即判健康层 `incompatible` | 删项数与字符上限，原样接收。**回归**：40 项能力＋1000 字原因保持 `available`。 |
| `DASH-G05` | **REMOVE** | `adapters/m8_owner_jobs/ff_job.py:95-97`, `rf_job.py:164-165` | 适配器硬编码 `limits_ref` 单值白名单或拒空值 | 透传 `limits_ref`（含 `None`）交 FF/RF 唯一 Owner 校验。**回归**：传自定义 `limits_ref` 与 `None` 正常转发。 |
| `DASH-G06` | **REMOVE** | `adapters/cwp.py:84-90`, `narrative.py:122-168`, `canonical_documents.py:105-167`, `apps/web/src/features/forecast/forecastLineage.ts:29-44`, `CalculationOriginal.tsx:7-15` | 后端与浏览器端重复缓冲重算 SHA-256 与 NFC（拒含 CJK 兼容字的合法中文公告！），且浏览器强校 6 字段 SourceRef | 信任 Owner 已验 `content_sha256` 直接流式传输，移除后端缓冲重算与前端 NFC/SHA 拦截。**回归**：非 NFC CJK 原文与 25 MiB PDF 免重算流畅打开。 |
| `DASH-G07` | **REMOVE** | `adapters/m8_owner_jobs/ff_scheduled_refresh.py:43-56,81-82,150-152` | `local_time` 超 5 字（如 `"08:30:00"`）或 `slot_id` 超 128 字即判定时面板 `incompatible` | 删 5/64/128/256 字长限制，支持 `HH:MM` 与 `HH:MM:SS`。**回归**：`"08:30:00"` + 300 字 `slot_id` 返 200。 |
| `DASH-G08` | **RELAX** | `apps/web/src/shared/original-preview/OriginalPreview.tsx:5,17,29,85`, `PdfPreview.tsx:7-9,35`, `Documents.tsx:95`, `adapters/cwp.py:59,67-68,94-98,274-275`, `transport/http.py:507-509` | **16 MiB 预览硬上限＋拒 HTTP `Range`＋限 PDF/txt MIME＋128 MiB 流硬上限** → 几乎所有 20–80 MB 上市公司年报 PDF 无法预览！ | 在 `cwp.py` 实现 HTTP `206 Range` 流式分块读取，PDF.js 按页拉取（不整文件塞进浏览器内存）；非 PDF/txt 提供直下/外开按钮；流上限可配置（>=512 MiB）。**回归**：40 MiB PDF 走 `Range: bytes=0-65535` 返 206 并可预览。 |
| `DASH-G09` | **RELAX** | `transport/http.py:33,125,487-488` (`256 KiB`), `adapters/transport.py:76,210,397,409` (`64 KiB`/`2 MiB`), `narrative.py:25,78,181` (`16 KiB`/`1.25 MiB`), `canonical_documents.py:44,58,68`, `forecast_common.py:71,83`, `cwp.py:179` (`50`), `research.py:137` (`200行`) | 多处小请求体／输出体／节点／行数硬拒 → 阻断大 RF 输入、大年报叙述包与 >200 条 StockWiki 证据 | 放宽至可配置大安全上限（如 `MAX_BODY>=16 MiB`、`stdout>=64 MiB`，删 16K/64K/1.25M/100k节点/200行限）并用分页/文件指针承接超大载荷。**回归**：512 KiB RF 输入 + 500 声明 + 3 MiB 叙述包全 200。 |
| `DASH-G10` | **RELAX** | `use_cases/company.py:76-78,168`, `apps/web/src/features/company/Company.tsx:87-91`, `Forecast.tsx:16-17,96`, `OwnerOnboarding.tsx:208-210,237-238,282` | 强制 `listing_id` + `resolved` 才开 5 大标签页与加入名单，阻断未上市／私企且与 `cwp.py` 死锁 | 区分实体级与挂牌级标签：资料/研究/快扫/预测/加名单允许无 `listing_id` 打开，仅行情/交易所三表要求挂牌。**回归**：未上市无 `listing_id` 实体打开 3 标签并启用加名单。 |
| `DASH-G11` | **RELAX** | `Company.tsx:39,52-54`, `adapters/cwp.py:139-140,150-151`, `research.py:70-77`, `quickscan_link.py:188-193`, `application/service.py:165-170` | **`Company.tsx` 自动往子标签注入 `analysis_subject_id`，后端立刻 HTTP 503**；带 `information_as_of` 切资料/预测页同样 HTTP 503 | 不支持的窄 scope 降级返回发行人级数据（HTTP 200）＋非阻塞 `scope_note` 提示条；前端停止向发行人级接口强注 `analysis_subject_id`。**回归**：同传 `analysis_subject_id` 与 `information_as_of` 查文档与研究均返 200＋提示。 |
| `DASH-G12` | **RELAX** | `adapters/filing_fetch.py:41-42,66,114,120-127,206-221,246-250,352`, `use_cases/company.py:14,79-91` | 硬编码 `SSE/SZSE` 与日历季末（拒苹果/英伟达/阿里非日历财年）、扣留 Q3 累计、UTC 对 `UTC+8` 早间误拒、强制 `as_of` | 仅校 ISO 日期交由 FF 决定市场能力；`as_of` 缺省默认最新且带 UTC+14 容差；Q3 累计标 `"9M_cumulative"` 正常展示。**回归**：英伟达 `2025-01-26` + NASDAQ + Q3 + 北京早 1 点查当日均通过。 |
| `DASH-G13` | **RELAX** | `domain/metrics.py:46-47` (`64节点/深度12`), `expression.ts:126`, `ScreenBuilder.tsx:157,171,247,255`, `use_cases/screen.py:76-77` (`<=2000股`), `CitationLink.tsx:48-57` (`20页`) | 12 条件即超 AST 深度、**2000 股池上限截断 5300+ A 股全市场筛选**、引用翻 20 页或遇 `stale` 中止 | 支持多叉 `and`/`or`＋AST 扩至 1024 节点/64 深度；筛选池流式分块去 2000 硬限；新增按 `document_version_id` 直查引用。**回归**：15 因子筛 5500 股 + 第 25 页引用直查均 200。 |
| `DASH-G14` | **RELAX** | `adapters/narrative.py:255-262`, `adapters/cwp.py:198`, `apps/web/src/features/panorama/Overview.tsx:53-55` | 封闭 3 语言/2 来源类枚举；`state=="stale"` 带有效条目也当错误拒显 | 开放非空 BCP-47 语言与来源类；`stale` 正常显示数据＋“待刷新”徽章。**回归**：`ja`/`presentation` 与 `stale` 文档页正常渲染。 |
| `DASH-G15..G19` | **KEEP (5)** | `http.py:291-306,424`; `http.py:473-478`; `http.py:550-552` & `transport.py:85,393` & `quickscan_link.py:42-99`; `ops/m8_jobs.py:36-37` & `ScanCommand.tsx:19,87-90`; `use_cases/company.py:39-41` | ① HostGuard 防 DNS 重绑定 (b)；② 同源＋CSRF 防跨站触发付费作业 (b)；③ 静态路径穿越/argv 空字节/SSRF/开放重定向防护 (b)；④ 未知作业防重复付费派发（保留 reconcile）(a)；⑤ 跨主体身份冲突保护 (b/c) | **保留理由正当**。 |

*(已核实良性 5 处：`App.tsx` 能力探针仅提示、`company_layers` 按层错误隔离、`quickscan.py:242-260` 深链降级、`research.py:89-97` 可选链接设置降级、`metrics.py` 三值空处理。)*

---

### M10 `StockQAbyLLM`（`qa-mp@97adda57c` 双核 `origin/master@df1a38148` — 19 条：`10 REMOVE` / `5 RELAX` / `4 KEEP`）

| ID | 裁决 | 精确位置（`file:line` & 符号） | 现行拒绝条件与被误拒业务 | 治本方案与必写回归测试 |
|---|---|---|---|---|
| `SQA-G01` | **REMOVE** | `utils/quick_scan_refresh_consent.py:27,50-325`, `utils/quick_scan_delegated_consent.py:54-159` | 每次刷新强求 StockWiki `rc1_`/`rc2_` 同意（24h TTL）＋起 2 个子进程＋绝路径与策略 SHA 锁＋8 MiB 上限 | 删除整套 `rc1_`/`rc2_` 同意链与子进程，直接按请求意图＋本地 SQLite 预算账本执行。**回归**：无 `confirmation_id` 无 StockWiki CLI 直接刷新成功。 |
| `SQA-G02` | **REMOVE** | `utils/quick_scan_work_decision_authority.py:90-642`, `storage/research_delivery_authority.py:13-61`, `quick_scan_work_store.py:1780-1789,1906-1950`, `quick_scan_delivery_seal.py:129-130`, `delivery_preparation_repo.py:202` | 重试/裁决/甚至封存已付费结果都强求 `rc1_`+`wdg1_`+发布能力 JSON 并双起 StockWiki CLI | 删除工作决策外部授权链，本地状态机受租约与配置预算约束即可重试与封存。**回归**：解析失败题直接重试并封存，0 外部 CLI 调用。 |
| `SQA-G03` | **REMOVE** | `utils/quick_scan_owner_budget_permissions.py:41-168`, `quick_scan_registered_permissions_cli.py:21-68` | 报价前起 StockWiki 权限 CLI，改路径或题单版本即中止 | 删除权限子进程，直接读本仓 `llm_apis.json`＋SQLite 账本。**回归**：无 StockWiki 路径时本地报价与执行正常。 |
| `SQA-G04` | **REMOVE** | `runners/llm_runner.py:1816-1845,2348-2368` (`_spend_authorization_preflight`), `company_recovery_evidence.py:123-164` | 任何 `--require-search` 无手工 `spend_authorization.json` 直接 **exit code 2**（哪怕 `llm_apis.json` 已配好预算！） | 删除 `_spend_authorization_preflight`，直接由 `llm_apis.json` 预算＋CLI 覆写参数在 SQLite 账本执行。**回归**：空 CWD 无 `spend_authorization.json` 跑 `--require-search` exit 0。 |
| `SQA-G05` | **REMOVE** | `utils/quick_scan_refresh_admission.py:96-556`, `quick_scan_refresh_admission_journal.py:29,99-242` | 两阶段准入（4 子进程＋5 文件字节锁＋8 MiB 上限），微调提示词即失效 | 改为直接按 `(entity_id, scope, question_id, question_fingerprint, cutoff)` 创建/复用工作项。**回归**：100 题清单免预准入直接执行。 |
| `SQA-G06` | **REMOVE** | `utils/quick_scan_refresh_execution.py:169-278,441-466,1125-1277,1413-1442`, `quick_scan_owner_refresh.py:102-292,594-604,691-698`, `quick_scan_work_transport.py:140,172-218,933-1008` | **每次外发 HTTP POST 前**均起子进程重检权限/锚点/模型/token/pack_size → 阻断主备模型故障切换与并发运行 | 删除每 POST 权限守卫与生成参数锁，仅保工作项范围与本地租约/预算占位。**回归**：主模型 429 自动切备选模型＋并发改 StockWiki 锚点均成功。 |
| `SQA-G07` | **REMOVE** | `utils/quick_scan_owner_budget_continuation.py:102-161,219-368,524-705`, `continuation_v15.py:52,187,254-328`, `external_continuation.py:124-260` | 19 字段手工续跑 JSON、硬编码 `provider=="mimo"`（**直接封杀 DeepSeek/OpenAI/MiniMax 续跑！**）、硬编码历史 2 条尝试偶发状态与人工审查 | 配合 `SQA-G11` 整套删除 3 个续跑审批文件（省去 >3,500 行官僚代码）。**回归**：A 公司有未计价尝试时 B 公司直接用 DeepSeek 运行无需续跑 JSON。 |
| `SQA-G08` | **REMOVE** | `utils/quick_scan_c06_authority.py:57-240`, `company_recovery_evidence.py:71-73`, `company_model_execution.py:210-217`, `work_transport.py:208-218`, `delivery_seal.py:110-188` | 强求外部 v3 `c06_authority.json` 与发前 `subject_dispatch_receipt` 登记，缺文件阻断发包与封存 | `c06_authority` 降为可选透传上下文，缺失按本地坐标运行与导出。**回归**：`c06_authority_path=None` 独立跑完并导出。 |
| `SQA-G09` | **REMOVE** | `storage/work_record_audit.py:40-133`, `utils/quick_scan_work_store.py:168,207` | 每次打开 SQLite 全量扫描重哈希 15+ 张表全部历史行，1 行历史异常瘫痪所有公司 | 初始化仅做 O(1) schema/pragma 检查，深度全库巡检迁至独立只读 `quick_scan_ledger_doctor`，单条坏行仅隔离该项。**回归**：破坏 A 公司旧行不影响打开库扫描 B 公司。 |
| `SQA-G10` | **REMOVE** | `config/llm_config.py:305-400,437-440,591-594`, `config/quick_scan_search_policy.py:164-232,359-479,502-662`, `utils/quick_scan_result_outbox.py:153-246,360-443` | 闭集合拒扩展键、强制手工勾填 `cost_bound_verified`/`storage_rights.confirmed`/`pricing_ref` 与 1..20 条公司域名绑定 | 仅校验执行必需字段并容忍扩展键，删除全部手工法律/定价勾选与域名绑定门。**回归**：纯配 Tavily/Brave 密钥与预算＋扩展 `"notes"` 键直接准入。 |
| `SQA-G11` | **RELAX** | `storage/budget_journal.py:69-71,190-198`, `storage/uncertain_budget_repo.py:184-193,221-318`, `quick_scan_external_journal.py:306-332` | **单条未计价/未知尝试即全局锁死所有公司新请求**，且期间禁止上调 `max_cost` | 保留单条 `reserved_cost_micros` 保守占位与单条 `uncertain` 防重派，只要 `spent+reserved+attempt <= max_cost` 放行其余公司；允许追加更新预算版本并输出告警。**回归**：1 条 `$0.10` 未计价记录下 2 号任务正常执行且 `max_cost` 可调高至 `$20`。 |
| `SQA-G12` | **RELAX** | `providers/llm_client.py:122-124,143-225,1363-1368`, `providers/llm_research_client.py:221-229,284-297` | 硬编码主机与模型白名单（如 MiMo 仅 3 个 v2.6 名、DeepSeek 仅 1 元组）→ 拒新版模型与代理网关 | 由 `llm_apis.json` 声明 `protocol` 与 `capabilities`，无硬编码模型名白名单。**回归**：配 `mimo-v2.7-pro` 与自定义 HTTPS 网关成功。 |
| `SQA-G13` | **RELAX** | `external_search_provider.py:86-88,136-145,165-166`, `external_search_parsers.py:32-33,40-77,98`, `quick_scan_search_policy.py:619-636`, `quick_scan_external_journal.py:192-193,225-226,512-527,807`, `llm_client.py:1314-1326`, `llm_provider.py:63,94,119,164,548`, `llm_runner.py:2271-2272`, `observation_context.py:554-555` | 1 MB 搜索响应上限、500 字摘要/30k 总证据静默截断、`top_k<=10`、pack `<=30`、`max_output_tokens<=32768`、locale 严正则 | 放宽为可配置大安全上限（响应 32 MiB、取消 32k token/30 题硬限），持久化层完整保留证据不静默裁减，放宽 BCP-47 locale。**回归**：2.5 MB 搜索结果（50k 字符）与 65536 token 请求无损保留。 |
| `SQA-G14` | **RELAX** | `runners/llm_runner.py:2263-2343,2699-2703`, `company_run_request.py:114-115`, `refresh_execution.py:620-780`, `owner_refresh.py:701-875` | `--question-pack-size>1` 捆绑 4 个治理文件、`--max-output-tokens` 捆绑 `--require-search`、`--batch-file` 禁 `--require-search`、恢复必查外部 `.final.json` | 解耦运行特性与治理参数；支持批处理搜索；直接从 SQLite 已持久化响应行恢复已付费答案。**回归**：无治理参数运行 pack=5 + 16384 tokens 成功。 |
| `SQA-G15` | **RELAX** | `providers/llm_client.py:295-298,750-832`, `providers/llm_provider.py:650-655,816,921-926`, `quick_scan_result_outbox.py:374-406` | 模型含 `<think>`、缺 `x-request-id` 头或 `search_verified=False` 时**直接丢弃/覆写已付费 HTTP 200 答案** | 剥离 `<think>` 入 `reasoning_content` 保留正文；缺 `request_id` 置 `None` 配本地 UUID；`search_verified=False` 标 `search_status="unverified"` 保留答案体。**回归**：无头＋`<think>` 的 200 响应完整保留答案。 |
| `SQA-G16..G19` | **KEEP (4)** | `budget_journal.py:210-215` & `prepaid_quota_repo.py:107-115`; `work_transport.py:175-176,358-360,536-537` & `work_store.py:819,1346,1373,2054`; `llm_config.py:303,602` & `external_search_provider.py:202-203` & `security.py:90-132`; `external_search_provider.py:181-182` & `llm_runner.py:305-306` & `outbox.py:94-99` | ① 原子费用/请求/预付配额上限 (a)；② 单次发包许可、单条 `uncertain` 防重派与租约栅栏 (a)；③ 禁凭据入策略/MCP 会话与路径穿越 (b)；④ 缺密钥/跨公司 `scope_id`/非有限数防护 (b/c) | **保留理由正当**。 |

*(已核实良性 5 处：`config_provider.py:72-77` 仅 warning、`security.py:139-182` 0 调用死函数、`llm_integration.py` 标准 LRU、`inspect_run_items` 单项隔离、`OrderedSearchProviderCascade` 合理并发背压。)*

---

### M11 `industry-research`（`8a4fa7955` — 11 条：`3 REMOVE` / `5 RELAX` / `3 KEEP`）

| ID | 裁决 | 精确位置（`file:line` & 符号） | 现行拒绝条件与被误拒业务 | 治本方案与必写回归测试 |
|---|---|---|---|---|
| `IR-G01` | **REMOVE** | `llm/operations.py:82,141,204,207,268,271,274,324,402,405`, `llm/transport.py:64,84` | 10 处静默 `[:N]` 切片（L82 甚至把 `# 限制长度避免token超限` 拼进了提示词！L274 `company_dirs[:50]` 丢弃 183/233 家公司！）＋写死 `max_tokens=4096` 截断长 JSON | 删全部硬切片改 token 感知分块 map-reduce，传入全量公司目录，暴露 `--max-tokens`（默认 8192/16384）。**回归**：40k 文本（第 35k 字有哨兵）+ 233 家公司（第 200 家目标）完整送达。 |
| `IR-G02` | **REMOVE** | `reporting/content.py:218,268,298,350,363,379,390,413,423,446` | 10 处静默切片（`companies[:5]` 详评、`companies[:15]` 概览、`data_sources[:3]`）丢掉大量已分析证据 | 默认全量渲染；摘要视图改为可选 `--top-companies` 并标“显示 N / 共 M”。**回归**：25 公司 + 12 指标 + 6 数据源全量渲染。 |
| `IR-G03` | **REMOVE** | `quick_scan/request.py:26-44,58-75,97-150,174-199`, `quick_scan/config.py:52-72,94-96` | **`commercial_stages` 限 6 项但合法阶段有 7 个（实 bug！）**、列表重复项报错不自动去重、客户端硬限 200 实体、配置拒未知键与版本限死 `("1.2.0","1.1.0")` | 删错误 `max_items=6` 与客户端硬限（超量自动分批）；列表自动保序去重；配置容忍未知键与主版本兼容。**回归**：全 7 阶段 + 重复 ID + 配置含 `"notes"` 正常构建。 |
| `IR-G04` | **RELAX** | `quick_scan/cli.py:64-73`, `quick_scan/request.py:62-67,83-96,203-207` | CLI 默认 `--mode strict` 却无 `--direction` **开箱即崩**；市场限 `{CN,HK,US}`；`export_facts` 强求 `--label`；UTC 比较致北京早 00:00–08:00 查当日报错 | 默认 `--mode explore`（或 strict 缺省 `"both"`）；开放 ISO 市场码；`--label` 自动生成默认时间戳；日期比较带 UTC+14 容差。**回归**：默认参数、`["JP","TW"]`、无 `--label`、北京早 1:30 查当日全过。 |
| `IR-G05` | **RELAX** | `quick_scan/response.py:33-337`, `quick_scan/client.py:137-148,167-215` | 协议精确锁死 `"2.7.0"`、1 行新枚举拒整页、`capabilities()` 要求同时具备 query+export 否则拒只读 query | 主版本 `2.x` 兼容、逐行告警隔离、按本次请求操作检查能力。**回归**：`"2.8.0"` + 1 行未知枚举 + 仅 `query_facts` 能力成功返回全页。 |
| `IR-G06` | **RELAX** | `reporting/inputs.py:48-51`, `report_generator.py:22-35`, `content.py:52-105` | 缺 `companies`/`questions` 文件即崩；LLM 输出 `"8/10"`/`"N/A"` 或字符串列表即崩溃整份报告 | `questions`/`companies` 改可选（渲染缺项占位）；`_normalize_score` 兼容 `"8/10"`/`"8.5分"`/`"N/A"`；`_expect_*_list` 统一自动转换字符串/对象。**回归**：无公司文件 + `"8/10"` + `"N/A"` + 字符串数据源生成合法报告。 |
| `IR-G07` | **RELAX** | `reporting/sections.py:163-193`, `quick_scan/cli.py:191-205` | 已有快速扫描区块时，`render-section` 因 scope/cutoff 变化静默原样返回旧内容（exit 0 吞更新） | 新增 `replace_section` 默认替换既有快扫区块保留上下文。**回归**：用 2026-12-01 刷新含 2026-06-01 区块的报告成功更新。 |
| `IR-G08` | **RELAX** | `llm/deepseek_client.py:84-88` | CLI 强制 `--mode generate_questions` 传 `--data`，但 `operations.py:168` 本已支持 `None` | 改为 `--data` 可选。**回归**：不传 `--data` 调 CLI exit 0。 |
| `IR-G09..G11` | **KEEP (3)** | `quick_scan/files.py:40-46`; `observability/feedback_evidence.py:44-49`; `llm/transport.py:68-69,116-117` & `operations.py:303-304` & `feedback_owner.py:165-166,238-239` | ① 禁下游输出覆写 StockWiki `owner_root` (b)；② feedback symlink/路径穿越防护 (b)；③ 缺 `DEEPSEEK_API_KEY`/合并 0 文件/SQLite 幂等冲突 (c) | **保留理由正当**。 |

*(已核实良性 4 处：`observations.py` 不影响退出码、`client.py:386-399` 分页中途失败保 `partial`、`response.py:95-113` 跨主体错行拦截、`anti_trick_gate_spec` 非运行时。)*

---

### M12 `MeetingConverter`（`0cb9861f3` — 10 条：`1 REMOVE` / `6 RELAX` / `3 KEEP`）

| ID | 裁决 | 精确位置（`file:line` & 符号） | 现行拒绝条件与被误拒业务 | 治本方案与必写回归测试 |
|---|---|---|---|---|
| `MC-G01` | **REMOVE** | `cli/transcribe_command.py:76-77,92` | `--model` 与 `--compute-type` 写死 argparse `choices` → 拒 `large-v3-turbo`/`distil-large-v3`/本地离线模型路径/`int8_float16`/`auto` | 删除 `choices=` 交由 `faster-whisper`/CTranslate2 验证。**回归**：`--model large-v3-turbo --compute-type int8_float16` 正常透传。 |
| `MC-G02` | **RELAX** | `pipeline/batch.py:16-44`, `cli/transcribe_command.py:121-131` | 扩展名白名单拒 `.mp4`/`.mkv`/`.mov`/`.amr`/`.3gp`（Zoom/腾讯会议/手机录音）且目录 `glob` 在 Linux 漏大写 `.MP3` | 扩充全部常见音视频容器；单文件显式传参直接交 ffmpeg/whisper 探测；目录改 `.suffix.lower()` 不区分大小写扫描。**回归**：单传 `.mp4` 与目录含 `CALL.MP3`/`meeting.MOV` 全识别。 |
| `MC-G03` | **RELAX** | `engines/mimo.py:111-115`, `audio/audio_utils.py:16,21-24` | MiMo 仅收 wav/mp3，直接拒最常见的 `.m4a` 录音（尽管 MiMo 自身已依赖 ffmpeg） | 自动调 `ffmpeg` 转临时 `.mp3` 送 MiMo 并在 `finally` 清理。**回归**：`MiMoEngine.transcribe("call.m4a")` 自动转码并清理临时文件。 |
| `MC-G04` | **RELAX** | `core/config.py:58-77,104-118` | 校验强耦合全部 3 子系统（`--engine whisper --no-translate` 因占位 `deepseek_api_key` 报错）；`paragraph_max_chars>=100` 过高 | 按运行模式拆分 `validate_for(engine, translate)` 仅校验启用子系统；下限放宽至 `>=1`。**回归**：占位 DeepSeek key + `paragraph_max_chars=50` 跑 `--engine whisper --no-translate` 通过。 |
| `MC-G05` | **RELAX** | `pipeline/pipeline.py:158-165` (`transcribe_one`) | `original_file.exists()` 即整文件跳过，导致翻译失败后不带 `--force` 无法补翻译、带 `--force` 又被迫重付整场 2 小时转写费 | 原文已存在但缺译文/双语稿时，跳过 STT 直接加载原文仅跑翻译。**回归**：预置原文无译文运行 `force=False`，STT 调用 0 次即产出译文与双语稿。 |
| `MC-G06` | **RELAX** | `engines/mimo.py:117-120`, `audio/audio_utils.py:151-168,198-202` | 先跑 `ffprobe` 再查体积（缺 `ffprobe` 杀 1 MB 小音频）；静音检测非零不回退均匀切分；`-c copy` 空块不回退重编码 | 先判体积使 `ffprobe` 尽力而为；静音检测失败回退均匀切分；空块回退 `-acodec libmp3lame` 重编码。**回归**：缺 `ffprobe` 1 MB MP3 与 `silencedetect` 失败 15 MB MP3 均成功。 |
| `MC-G07` | **RELAX** | `translation/translator.py:96,104-115,131` | 硬编码 `max_tokens=4096`；第 87 段失败抛异常**丢弃前 86 段已付费译文** | `translate_max_tokens` 可配置（默认 8192）；逐段捕获保留全部已付费译文，失败段插 `[翻译失败 — 保留原文]` 占位并落盘错误摘要（保持与 `MC-G08` 长度对齐）。**回归**：5 段中第 2 段失败仍保存 1/3/4/5 段译文＋2 段原文占位。 |
| `MC-G08..G10` | **KEEP (3)** | `pipeline/output.py:38-42,64,81`; `engines/provider_exchange.py:21-24`; `engines/factory.py:47-48` & `translator.py:65-66` & `feedback/owner.py:346-347` | ① 原文/译文段数对齐防错位张冠李戴 (c)；② 收到可计费 200 头后禁盲目重试防重扣费 (a)；③ 强指定付费引擎缺密钥与 SQLite 动作幂等冲突 (c) | **保留理由正当**。 |

*(已核实良性 7 处：`transcribe_command.py:180-191` 翻译器失败降级纯转写、`factory.py:61-73` auto 回退 Whisper、`feedback/operation.py` 不阻主任务、`merge_into_paragraphs` 不丢字、`MAX_CAUSE_TYPES=8` 仅遥测、`company_manager.py` 标准 CRUD、`anti_trick_gate_spec` 非运行时。)*

---

## 四、实施编排、跨仓依赖与验收硬标准

### 4.1 实施合入方式（不再另拆第二套卡）

> 12 月 2 日调度覆盖以下整卡的串行开工说明。两批四卡与六卡均已分发，IQS 另按原队列。总控已合入 CWP-G13，这些切片可先在本仓独审，同一份 RED/GREEN 进入整卡。全量工具验收按原规范。见 [优先级与具名分工](priority-and-dispatch-20261202.md)。

全部 141 条运行时门禁去除／放松工作已**直接合入各仓对应的 `harness_lanes/p3-r01..p3-r12` 施工卡**，按三条解耦链顺序推进（均在 `P3-00` 落地后展开）：

1. **链 1 — 授权／审批链同步拆（最高业务收益，优先）**：
   - `P3-R01`（`StockQAbyLLM` 先松 `SQA-G11` 再拆 `SQA-G01..08,G10`）↔ `P3-R03`（`StockWiki` 拆 3 处 `isatty()` 与 `SW-G01..05`）↔ `P3-R06`（`IQS` 拆 4 跳委托与 `IQS-G01..06,G09`）→ `P3-R05`（`Dashboard` 拆 `DASH-G01` 与自注 `analysis_subject_id` 503）。
2. **链 2 — 资料采集与语义链同步拆**：
   - `P3-R08`（`ET` 拆 `ET-G01,G02`）→ `P3-R07`（`FF` 拆 `FF-G01..03` 并修 `provider="fmp"` 覆盖）→ `P3-R02`（`CWP` 拆 `CWP-G01..08`）+ `P3-R09`（`SID` 拆 `SID-G01..02`、修巨潮分页/北交所/标题正则）。
3. **链 3 — 预测／审计／研报／音视频 R7 与格式链并行拆**：
   - `P3-R04`（`RF` 拆 `RF-G01..07`、修 `draft`/`covers_until`/UTC+8）、`P3-R10`（`Audit` 拆 `RFA-G01..06` 尤 1 MiB 禁上调与 256 KiB 状态上限）、`P3-R11`（`IR` 清 20 处静默切片与 `commercial_stages` bug）、`P3-R12`（`MC` 放开模型/媒体/断点续译）。

### 4.2 批量整改与独立审计验收（`G8` + `IR-11` / `IR-12`）

按[总控分批规则](priority-and-dispatch-20261202.md#批量整改与统一验收)以共同根因和归属仓组批。同批共享代码、基线、独审和 CI。参数化用例或同一入口测试可覆盖多个 ID，逐条映射实际旧、新观察。交接完整性及单条事实由台账记录，每条无需单独提交或验收。

每仓交接前必须同时满足以下 5 条硬标准，由独立审查员在冻结 `HEAD` 上逐项核销并写入 `review_receipt.json`：

1. **成对 RED → GREEN 回归证据（`IR-12`）**：台账中该仓每一条 `REMOVE` / `RELAX` 门禁，均须先在旧基线上用卡内列出的真实被误拒场景复现拒绝（记录旧报错码/退出码），改后同一公开入口测试返回成功（退出码 `0` / HTTP `200`）并验证 `warnings`/`skipped` 字段真实准确。
2. **KEEP 反例防线测试**：该仓保留的每一条 `KEEP` 门禁，均有独立反例测试验证真正危险的输入仍被拦截（如路径穿越、SSRF、超配置预算、付费 `uncertain` 重派、覆盖原件、跨公司身份冲突）。
3. **零新增无理门禁红线（`IR-11`）**：独立审查员检查 `git diff <base>..<HEAD>` 中每一处新增的 `raise` / `HTTPException(4xx/5xx)` / `refused` / `blocked` / `return False`，必须能一一映射到 1.1 中的 KEEP `(a)/(b)/(c)` 铁律；否则直接 `REJECTED`。
4. **零破坏生产安全**：`config/source_catalog.yaml` 零改动且 `python scripts/config_doctor.py` 退出码 `0`；全部测试离线运行（零真实外网采集／付费调用／生产写入）。
5. **交接量化回填**：`handoff.json` 的 `gate_metrics` 新增并实填：`runtime_gates_removed`、`runtime_gates_relaxed`、`runtime_gates_kept_justified`、`new_unjustified_runtime_gates: 0`，并随交接包提交 `runtime_gate_evidence.json`（见第七节）。

---

## 五、跨仓拆链分步兼容切换契约（防并行实施仓间撞车）

涉及跨仓联动的两条主链严禁“各删各的导致另一仓测试全挂”或“借兼容老调用为由把旧门禁偷偷留活”，必须严格按以下 **三阶段切换协议** 推进：

### 5.1 链 1：`StockQA` ↔ `StockWiki` ↔ `IQS` ↔ `Dashboard`（授权／同意／Formal 链）

| 切换阶段 | 责任仓与先后顺序 | 强制行为契约（不可跳过） | 本阶段退出判据 |
|---|---|---|---|
| **Stage 1（服务端先解除强依赖并兼容旧参数）** | `P3-R01`（`StockQA`）与 `P3-R03`（`StockWiki`）可并行，但 `StockQA` **首步先改 `SQA-G11`** | ① `StockQA`：`budget_journal.py` 先解除全局锁死（按 6.1 SQL 判据）；所有 CLI/Service 入口接受**不带** `confirmation_id`/`spend_authorization`/`c06_authority`/`owner_refresh_config` 的请求并正常执行；若老版 `IQS` 仍传入上述废弃参数，**记录 1 条 deprecation 警告并静默忽略**，绝不校验或起 StockWiki 子进程。<br>② `StockWiki`：删除 3 处 `isatty()` 与默认禁用发布门；`quick_scan_refresh_owner_cli` 若尚未从 `IQS` 摘除，过渡期内可返回简化直通结果（不再要求委托/TTY），绝不阻断。 | 无 `confirmation_id`/无 TTY/无 `spend_authorization.json` 的独立调用在两仓均返回退出码 0；老调用传冗余参数亦不报错。 |
| **Stage 2（调用方停止生成与外呼审批链）** | `P3-R06`（`IQS`）→ `P3-R05`（`Dashboard`） | ① `IQS`：`PrepareGateway.apply()` 切为单步登记（按 6.6），彻底停止外呼 StockWiki 委托 CLI 与 StockQA `quick_scan_registered_permissions_cli`；`_seal_preflight()` 零权限校验永远放行已付费封存；删除 `search_exposure` JSON 要求。<br>② `Dashboard`：`quickscan_projection.py` + `QuickScan.tsx` 放行 `draft`/`fact`/`aggregate_score`；`Company.tsx` 停止向发行人接口注入 `analysis_subject_id`。 | `IQS` 与 `Dashboard` 全仓 `git grep` 确认对委托/权限 CLI 调用数为 `0`；跨仓组合测试 0 子进程审批调用。 |
| **Stage 3（彻底删除死代码与零残留清场）** | `P3-R01`（`StockQA`）与 `P3-R03`（`StockWiki`）最终收口提交 | 删除已无任何调用方的废弃审批/委托/续跑模块（`quick_scan_refresh_consent.py`、`quick_scan_delegated_consent.py`、`quick_scan_owner_budget_permissions.py`、`quick_scan_owner_budget_continuation*.py`、`quick_scan_external_continuation.py`、`quick_scan_refresh_delegation.py`、`quick_scan_work_delegation.py` 等），执行各卡零残留 `git grep` 机检。 | 两仓零残留 `git grep` 命中 `== 0`，且 `AT-01..14` 与全量离线组合测试全绿。 |

### 5.2 链 2：`ET` → `FF` → `CWP`（采集授权／Provider／重复重哈希链）

| 切换阶段 | 责任仓与先后顺序 | 强制行为契约 | 本阶段退出判据 |
|---|---|---|---|
| **Stage 1（上游先放行）** | `P3-R08`（`ET`）与 `P3-R02`（`CWP`）并行 | ① `ET`：`transcript_preflight.py` 删 `download_authorized` 必填门（若旧 `FF` 仍传则静默忽略）；`motley_fool_enabled` 默认改为 `True` 且可配置；`worker.py:45` 改子集校验。<br>② `CWP`：`transcript_tool_contract.py` / `transcript_fmp_contract.py` 放开扩展键、`+00:00` 时间戳、带时间日期、多版本数组与同域重定向。 | `ET` 无 `download_authorized` 且 `provider="motley_fool"` 跑通；`CWP` 接收宽容载荷通过。 |
| **Stage 2（中游摘除覆写与冗余子进程）** | `P3-R07`（`FF`） | `FF` 删除 `filing_request.py` 旧 `authorization` 强校验（兼容忽略旧输入）；修复 `ff_et_process.py:187` 透传调用方 `provider`（不再硬覆 `"fmp"`）并停止注入 `download_authorized`；彻底删除 `transcript_tool_transport.py` `_verified_open` 额外 `open` 子进程与第 2/3 次 SHA 重算。 | `FF` 调 `ET` 零 `download_authorized` 依赖、成功透传 `motley_fool`、调用 CWP `open` 子进程次数 `== 0`。 |

---

## 六、六大高复杂架构改造精确规格（禁止模型自由发挥）

以下 6 项改造涉及状态机、SQL 事务、HTTP 协议或跨仓语义，必须严格按本节精确契约实施：

### 6.1 `SQA-G11`：`StockQAbyLLM` 预算占位精确 SQL 与状态机契约
- **核心不变量**：
  - 删除 `src/storage/budget_journal.py:190-198` 中 `SELECT COUNT(*) ... WHERE policy_id=? AND status IN ('response_unpriced','failure_unpriced','outcome_uncertain')` 引发的全库 `budget_reconciliation_required` 全局锁死；
  - 在同一 SQLite 写事务内计算已花与保守占位：
    - `spent_micros = SUM(actual_cost_micros) WHERE status IN ('settled','settled_failed_billable')`
    - `reserved_micros = SUM(reserved_cost_micros) WHERE status IN ('reserved','in_flight','outcome_uncertain','response_unpriced','failure_unpriced')`
    - 仅当 `spent_micros + reserved_micros + max_cost_per_attempt_micros > max_cost_micros` 或 `active_or_settled_requests >= max_requests` 时抛 `BudgetAdmissionError("budget_cost_limit" | "budget_request_limit")`（KEEP `SQA-G16`）。
  - **单条防重派不变**：`QuickScanWorkStore.prepare_attempt()` 仍按 **`work_item_id` 粒度**禁止对自身处于 `outcome_uncertain` 的那一道题盲目重发（KEEP `SQA-G17`），绝不连坐其他公司或其他题目。
  - **追加更新预算策略**：`ensure_policy()` 允许 `max_cost_micros` / `max_requests` / `policy_version` 变更（记录新版本行或原子更新当前上限，严禁修改历史 attempt 的 `actual_cost_micros`/`reserved_cost_micros`），不再抛 `BudgetPolicyConflict`。

### 6.2 `DASH-G08`：`investment-dashboard` 大文件 `HTTP 206 Range` 流式预览契约
- **后端 `backend/dashboard/adapters/cwp.py` + `transport/http.py`**：
  - 响应头始终返回 `Accept-Ranges: bytes`、`Content-Length: <chunk_or_total>`、`Content-Type: <detected_mime>`；
  - 当请求带合法 `Range: bytes=<start>-<end>`（支持 `bytes=0-65535`、`bytes=65536-`、`bytes=-65536`）时，直接 `seek(start)` 分块读取（单块上限默认 `4 MiB`），返回 **`206 Partial Content`** 与 `Content-Range: bytes <start>-<end>/<total_size>`，**禁止整文件读入内存、禁止重算 SHA-256**；越界 Range 返回 `416 Range Not Satisfiable` + `Content-Range: bytes */<total_size>`；
  - 无 `Range` 头时流式迭代分块输出（仅受可配置流上限约束，默认 `>= 512 MiB`）。
- **前端 `OriginalPreview.tsx` + `PdfPreview.tsx` + `Documents.tsx`**：
  - 移除 `PREVIEW_LIMIT = 16 MiB` 隐藏按钮逻辑；PDF.js 改传 BFF 原件 URL 并配置 `{ url, disableAutoFetch: true, disableStream: false, rangeChunkSize: 65536 }` 按需拉页；非 PDF/纯文本 MIME 展示明确“下载／系统打开原件”按钮而非死胡同报错。

### 6.3 `CWP-G01 / CWP-G02`：`company-wiki` 上游非阻塞标注契约
- **唯一合法上游过滤**：仅允许丢弃**物理空内容**（`not text.strip()`、纯页眉页脚页码符号或 0 行空表）。
- **保留为非阻塞元数据字段（绝不用于 `continue`/`drop`）**：
  - 表格对象保留 `table_role`（`"segment_breakdown" | "financial_statement" | "operating_metric" | "general_table"`）与 `purpose_hint`（原 `TablePurpose.reason` 降级为信息字段，移除 `if not purpose.eligible: continue`）；
  - 叙述单元保留 `purpose_tag`、`financial_only: bool`、`independent_payload: bool`、`support_use: str`、`source_scope: str`，全部随 `EvidenceSpan` + `locator` 完整发射，供 `revenue-forecast` / `invest-*` 按需排序与筛选。

### 6.4 `RF-G08..G11` + `IR-G04` + `DASH-G12`：Draft/Formal 校验分层与全生态时区截止规范
- **RF 两层校验器硬分离**：
  - `validate_structural_math(doc)`（`draft` 与 `formal` 均强制执行）：有限数（无 `NaN/Inf`）、非负收入、公式 DAG 无环、输入哈希绑定、严格未来泄露拦截（`source_published_date > as_of_date` 且超 24h 时区容差）；
  - `validate_formal_completeness(doc)`（收集非致命缺口列表 `limitations: list[dict]`，含 `code`、`field`、`detail`）：
    - 在 `mode="draft"` 下：**绝不抛 `ForecastInputError`**，全部缺口写入 `result["draft_limitations"]` 并标 `formal_output_mode="draft"`；
    - 在 `mode="formal"` 下：单年历史（`len==1`）、跳年历史、`covers_until < forecast_year`、缺失非适用沟通类别、无日期外部资料、缺失部分研究维度一律写入 `coverage_gaps` / `limitations` 并折减置信度分，不再中断计算。
- **全生态统一时区截止比较规则（`RF` / `IR` / `Dashboard` 同步落实）**：
  - 比较纯日期 `YYYY-MM-DD`（如 `information_cutoff`、`as_of`、`accessed_date`）与 `now_utc` 时，合法上限为 **`(now_utc + timedelta(hours=14)).date()`**（覆盖全球最东 `UTC+14` 至 `UTC+8` 北京早间 00:00–08:00），彻底消除跨时区当日误拒；同源多时间戳（`accessed_date` vs `read_at`）按 `abs((dt_a - dt_b).total_seconds()) <= 86400` 校验，废除朴素 `.date()` 字符串等值比较。

### 6.5 `SW-G06`：`StockWiki` OS 内核锁与无上限记录存储契约
- 删除 `quick_scan_refresh_records.py` 中崩溃即永久死锁的 `O_CREAT|O_EXCL` 文件锁；改用与 `rf_audit/core/file_lock.py` 同构的 OS 内核锁（Windows `msvcrt.locking` / POSIX `fcntl.flock`，锁等待超时 `>= 2.0s`，进程 SIGKILL/断电时由内核瞬间释放）；
- 取消 `512` 条与 `64 MiB` 拒写天花板（改写入 SQLite 表或按月子目录分片归档，读接口游标分页）。

### 6.6 `IQS-G01 / IQS-G02`：`invest-quick-scan` 单步准备与已付费响应永不阻断封存契约
- `PrepareGateway.apply()` 精确 3 步：① 解析主体／范围／题库（无挂牌回退实体级，无自定义路由回退 `common`）；② 生成确定性 `bundle_sha256`；③ 幂等写入工作项登记（**0 次**外呼 StockWiki 委托 CLI、**0 次**外呼 `quick_scan_registered_permissions_cli`、**0** TTL 过期字段）；
- **不可破坏业务不变量**：任何已落盘的付费 LLM 响应，`_seal_preflight()` 与恢复入口**无条件允许封存与冷读**（仅做载荷完整性校验与不覆盖已有不同观测），严禁因任何 TTL、委托或权限状态拒绝保存已花钱买回的结果。

---

## 七、旧门禁测试处置铁律、4 阶段分步检查点与 `runtime_gate_evidence.json` 机检协议

### 7.1 旧门禁测试处置铁律（解决与 `AT-12 v2` / `IR-06` 的冲突）

实施过程中会遇到大量旧单元测试专门断言“旧门禁必须拒绝”（如 `test_rejects_non_tty`、`test_rejects_over_1mb`、`test_motley_fool_disabled`）。必须严格遵守以下三条铁律：
1. **禁止静默删测试**（违背 `AT-12 v2` `min_ci_executed_cases` 与 `IR-06`）；
2. **禁止新增隐藏开关保旧门禁**（如加 `legacy_strict=True` 让旧测试继续绿，违背 `IR-11`）；
3. **唯一合法做法 — 原地反转或等价替换并登记映射表**：
   - 保留原模块的单条门禁旧测试：原地改写为**正向放行＋`warnings`/`status` 断言测试**，测试名或 docstring 显式标明对应 Gate ID（如 `SW-G01`）；
   - 整文件删除的废弃审批模块（如 `quick_scan_refresh_delegation.py`）的旧单测：删除废弃单测文件时，必须补充**不少于原用例数**的端到端正向回归测试（验证无该审批模块时真实公开入口正常完成），确保 `ci_executed_cases >= 原基线`，并在 `handoff.md` 附完整 `旧测试 → 新测试（Gate ID）` 核销表供独立审查员逐行核对。

### 7.2 每仓 4 阶段分步施工与审查检查点（Step 1 → Step 4，严禁跳步）

| 阶段 | 实施者必须动作 | 阶段退出硬门槛（不通过不得进入下一步） |
|---|---|---|
| **Step 1<br>RED 冻结** | 在未改源码的 `base_sha` 上，新建 `tests/contract/test_runtime_gate_relaxation.py`，为本仓台账**每一条** `REMOVE`/`RELAX` 编写真实公开入口误拒用例、为**每一条** `KEEP` 编写危险输入反例；运行并冻结结果至本卡 `review/` 目录 `red_freeze.json`。 | 100% `REMOVE`/`RELAX` 用例在 `base_sha` 确实失败/被拒且记录精确旧错误码；100% `KEEP` 反例用例在 `base_sha` 已经通过（绿）。 |
| **Step 2<br>架构改造与零残留自检** | 按本规范第二节＋第六节做根因级架构改造（同步落实该卡 `P3-Rxx` 其余 Phase 1/2 质量项）；完成后立即跑本卡指定的**零残留 `git grep`** 并自审 `git diff` 全部新增拒绝分支。 | 本卡全部 `REMOVE` 零残留 `git grep` 命中数 `== 0`；`git diff` 中每一处新增 `raise`/`HTTPException`/`blocked`/`refused` 均可映射到 KEEP `(a)/(b)/(c)`（`IR-11` 零违例）。 |
| **Step 3<br>GREEN 回归与证据生成** | 原地反转/替换旧门禁测试；跑通 `test_runtime_gate_relaxation.py`、全套 `P3-00` 门禁（`verify-manifest`、`ruff`、`compileall`、`mypy`、`scan --strict --no-slack`、`ci-contract`、32 向量脱敏、`R01–R05` 轮转、双平台 `coverage`、`B-04`）；产出 `runtime_gate_evidence.json`、`handoff.md`、`handoff.json`。 | `test_runtime_gate_relaxation.py` 100% GREEN；`ci_executed_cases >= baseline`；`runtime_gate_evidence.json` 覆盖本仓 100% 台账 Gate ID（`removed + relaxed + kept == 台账总数`）。 |
| **Step 4<br>独立审查员冷复跑** | 独立审查员在冻结 `HEAD` 上**不复用作者日志**，亲手复跑：① 零残留 `git grep`；② `pytest -q tests/contract/test_runtime_gate_relaxation.py`；③ 逐行审查 `git diff` 核验 `IR-01` ~ `IR-12`（重点核 `IR-11` 无新增无理门禁、`IR-12` 非只调大数字敷衍、旧测试映射表真实无缩水）；④ 跑 `anti_trick_gate_spec review --revision <HEAD> --root . --gate-evidence <path> <receipt>`。 | 全部复跑退出码 `0`；`review_receipt.json` `verdict == "ACCEPTED"` 且经 `review` CLI 验签退出码 `0`。 |

### 7.3 `runtime_gate_evidence.json` 精确机检 Schema（`s6-runtime-gate-evidence/1`）

由 `P3-00` 在 `anti_trick_gate_spec` 中提供纯标准库校核（集成进 `review --gate-evidence <file>`）：

```json
{
  "schema": "s6-runtime-gate-evidence/1",
  "card_id": "P3-R01",
  "repo": "StockQAbyLLM",
  "base_sha": "<40-char base commit>",
  "source_sha": "<40-char HEAD commit>",
  "counts": {
    "removed": 10,
    "relaxed": 5,
    "kept": 4,
    "new_unjustified_runtime_gates": 0
  },
  "zero_residual_checks": [
    {"pattern": "_spend_authorization_preflight|refresh_consent_deployment_required", "scope": "src/", "matches": 0}
  ],
  "gates": [
    {
      "gate_id": "SQA-G04",
      "verdict": "REMOVE",
      "red_observed_error": "exit_code=2 spend_authorization_missing",
      "green_test_nodeid": "tests/contract/test_runtime_gate_relaxation.py::test_sqa_g04_require_search_without_spend_auth_json",
      "legacy_tests_mapped": ["tests/unit/test_spend_preflight.py::test_blocks_missing_spend_auth -> inverted"],
      "status": "PASS"
    },
    {
      "gate_id": "SQA-G16",
      "verdict": "KEEP",
      "keep_category": "a_financial_budget",
      "keep_justification": "Atomic SQLite spend/request hard ceiling prevents irreversible LLM overrun",
      "negative_test_nodeid": "tests/contract/test_runtime_gate_relaxation.py::test_sqa_g16_keeps_atomic_cost_ceiling",
      "status": "PASS"
    }
  ]
}
```

- **机检硬断言**：① `source_sha == --revision`；② `counts.new_unjustified_runtime_gates == 0`；③ 所有 `zero_residual_checks[].matches == 0`；④ `gates` 中每条 `REMOVE`/`RELAX` 均具非空 `red_observed_error` 与 `green_test_nodeid` 且 `status == "PASS"`；⑤ 每条 `KEEP` 均具 `keep_category in {"a_financial_budget", "b_security_integrity", "c_physical_invariant"}`、非空 `keep_justification` 与 `negative_test_nodeid`；⑥ `counts` 与 `gates` 实际条数严格一致。
