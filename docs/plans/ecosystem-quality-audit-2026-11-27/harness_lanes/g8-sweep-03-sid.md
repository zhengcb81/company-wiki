# 整仓清零施工卡 · StockInfoDLSimple（SID 剩余 3 条门禁一次性清零 → 8/8）

> 全局执行、分级审查与回执复用统一遵循 [S6 总控规则（SSOT）](../priority-and-dispatch-20261202.md#模块提交与批次发布)，本卡不重复粘贴总规。

## 派工（1 仓 = 1 卡 = 1 PR）

- **模块与正式分支 / 基线**：`StockInfoDLSimple` / `v2-clean-rewrite` / `640bb1f15`（`SID-G02..G05, G07` 已并线，本卡清完即达 **8/8 G8 整仓清零**）
- **独立工区与分支**：`C:/Temp/s6a/sweep-sid`（分支 `codex/g8-sweep-sid`）
- **本卡清零 Gate ID 清单（1 `REMOVE` + 2 `RELAX`，全单仓改造）**：
  - **`REMOVE`（免独立审查 Agent）**：
    1. **`SID-G01`** — `src/stockinfo_dl/adapters/company_wiki_adapter.py` & `cninfo_http.py`：`discover` 删除重复元数据过滤；`fetch` 取消二次/三次打开文件重读 `%PDF-` 与重算 SHA，改在 `CninfoHttpTransport` 下载流拷贝时单遍流式计算 `(byte_size, sha256)` + `%PDF-` 魔数校验并透传给下游。**回归**：spy 校验下载与适配仅做单次流式 SHA/魔数检查且仍拒绝 WAF HTML 冒充 PDF（保 `SID-G12`）。
  - **`RELAX`（最多 1 轮 P0/P1 独审）**：
    2. **`SID-G06`** — `src/stockinfo_dl/adapters/cninfo_api.py:470-520` (`resolve_org_id`)：补全北交所代码前缀映射（`8`/`43`/`83`/`87`/`92` → `bj`），且 `resolve_org_id` 不再只按年报类别查（改查全类别 / 股票检索接口），避免北交所与上市未满 1 年新股必败 `org_id_unresolved`。**回归**：离线桩验证北交所 `920001` 与仅有一季报的新股解析 `orgId` 均成功。
    3. **`SID-G08`** — `src/stockinfo_dl/domain/disclosure_contract.py`、`ports/acquisition_budget.py`、`cli/adapter_input.py`：允许非定期公告使用 `latest_as_of`；日期输入自动归一化 `YYYYMMDD` → `YYYY-MM-DD`；`ProviderAcquisitionBudget.from_payload` 改必需子集校验容忍扩展字段。**回归**：`kind="prospectus", as_of_date="20260430"` + 含扩展键的预算载荷均通过。
- **保留防线（`KEEP`，不可破坏）**：`SID-G09..G13`（巨潮主机白名单 SSRF、暂存目录穿越防护、响应字节与超时预算、单一 Owner 防 WAF HTML 冒充 PDF、股票代码防串公司与必填目标参数）。
- **范围防火墙**：只改上述 3 条门禁与对应测试；严禁顺手改动 `P3-R09` 静态扫描/mypy 杂项。

## 实施与验证

1. 同一分支连续改完 3 条，**免切旧版录 RED**，直接写新版正向与 `KEEP` 反例回归（离线零外网、统一 UTF-8）。
2. 开发快检：`python .github/scripts/ci_scope.py test --base v2-clean-rewrite` + `ruff check` + 本卡修改测试文件；如触及 CWP 适配契约，加跑 `tests/e2e/test_g4_latest_cli_offline.py`（固定 `G4_CWP_REPO=C:/Users/郑曾波/Projects/company-wiki`、`G4_CWP_COMMIT=bfec0b550`）。
3. 分级审查：对 `SID-G06/G08` 做 **最多 1 轮 P0/P1 独审**（P2/P3 不打回）。
4. 合并前双平台全量（1 次）：**仅在定向和 1 轮独审收口后**，把最终冻结提交推到 `codex/release/g8-sweep-sid` 触发 1 次 [`ci.yml`](https://github.com/zhengcb81/StockInfoDownloader/blob/v2-clean-rewrite/.github/workflows/ci.yml)（Python 3.12 Windows + Ubuntu + wheel 全绿），PR 正文贴 Gate 表即合入 `v2-clean-rewrite`，**合完不另开文档 PR**。

## PR 即回执

| Gate ID | 裁决 | 改造要点与反例 | 回归测试节点 |
|---|---|---|---|
| `SID-G01` | `REMOVE` | 单次流式 SHA+魔数，删重复过滤与重读 | `<pytest 节点>` |
| `SID-G06` | `RELAX` | 补北交所前缀 + 全类别/检索解析 `orgId` | `<pytest 节点>` |
| `SID-G08` | `RELAX` | 非定期 `latest_as_of` + `YYYYMMDD` + 预算子集校验 | `<pytest 节点>` |
