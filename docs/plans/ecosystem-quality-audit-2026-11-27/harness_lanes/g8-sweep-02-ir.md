# 整仓清零施工卡 · industry-research（IR 剩余 5 条门禁一次性清零 → 8/8）

> 全局执行、分级审查与回执复用统一遵循 [S6 总控规则（SSOT）](../priority-and-dispatch-20261202.md#模块提交与批次发布)，本卡不重复粘贴总规。

## 派工（1 仓 = 1 卡 = 1 PR）

- **模块与正式分支 / 基线**：`industry-research` / `main` / `8a4f9de74`（`IR-G02, G06, G08` 已并线，本卡清完即达 **8/8 G8 整仓清零**）
- **独立工区与分支**：`C:/Temp/s6a/sweep-ir`（分支 `codex/g8-sweep-ir`）
- **本卡清零 Gate ID 清单（2 `REMOVE` + 3 `RELAX`，全部单仓零跨仓写依赖）**：
  - **`REMOVE`（免独立审查 Agent）**：
    1. **`IR-G01`** — `src/industry_research/llm/operations.py`（10 处 `[:N]` 切片含 `company_dirs[:50]`）、`src/industry_research/llm/transport.py:64,84`（`max_tokens=4096`）：删除硬切片与拼进提示词的截断注释，改为 token 感知分块或全量传入（233 家公司目录全传），暴露可配置 `max_tokens`（默认 8192/16384）。**回归**：40k 长文本（尾部含哨兵）+ 233 家公司目录（第 200 家为目标）完整送达。
    2. **`IR-G03`** — `src/industry_research/quick_scan/request.py`、`config.py`：修复 `commercial_stages` 错限 `max_items=6`（合法阶段有 7 个的实 bug），列表重复项自动保序去重，取消客户端 200 实体硬限（超量自动分批），配置容忍未知键与主版本兼容。**回归**：全 7 阶段 + 重复 ID + 配置含 `"notes"` 正常构建。
  - **`RELAX`（最多 1 轮 P0/P1 独审）**：
    3. **`IR-G04`** — `src/industry_research/quick_scan/cli.py`、`request.py`：默认 `--mode` 不再开箱即崩（默认 `explore` 或 `strict` 缺省 `"both"`）；开放 ISO 市场码（支持 `JP`/`TW` 等）；`export_facts` 缺 `--label` 时自动生成默认时间戳；日期比较带 UTC+14 容差解决北京早 00:00–08:00 查当日误拒。**回归**：默认参数、`["JP","TW"]`、无 `--label`、UTC+8 早 1:30 查当日全过。
    4. **`IR-G05`** — `src/industry_research/quick_scan/response.py`、`client.py`：协议版本改主版本 `2.x` 兼容（不锁死 `"2.7.0"`）；单行未知枚举逐行告警隔离不拖死整页；`capabilities()` 按本次实际操作检查能力（只读 query 不要求同时具备 export）。**回归**：`"2.8.0"` + 1 行未知枚举 + 仅 `query_facts` 能力正常返回全页。
    5. **`IR-G07`** — `src/industry_research/reporting/sections.py`、`quick_scan/cli.py`：`render-section` 遇已有快扫区块且 scope/cutoff 变化时默认替换更新而非静默返回旧内容。**回归**：用 2026-12-01 刷新含 2026-06-01 区块的报告成功更新。
- **保留防线（`KEEP`，不可破坏）**：`IR-G09`（禁下游输出覆写 StockWiki `owner_root`）、`IR-G10`（feedback symlink/路径穿越防护）、`IR-G11`（缺 `DEEPSEEK_API_KEY`/0 文件合并/SQLite 幂等冲突）。
- **范围防火墙**：只改上述 5 条门禁与对应测试，严禁顺手夹带 `logging` 体系重构或 `P3-R11` 杂项。

## 实施与验证

1. 同一分支连续改完 5 条，**免切旧版录 RED**，直接写新版正向与 `KEEP` 反例回归（离线零付费、统一 UTF-8；`ir-quick-scan` 同义 DTO 对比固定 `generated_at`）。
2. 开发快检：`python .github/scripts/ci_scope.py test --base main` + `ruff check` + 本卡修改测试文件。
3. 分级审查：纯 `REMOVE`（`IR-G01/G03`）免独审；对 `IR-G04/G05/G07` 做 **最多 1 轮 P0/P1 独审**（P2/P3 不打回）。
4. 合并前双平台全量（1 次）：在最终冻结分支手动触发 1 次 [`owner-contracts.yml`](https://github.com/zhengcb81/industry-research/blob/main/.github/workflows/owner-contracts.yml)（Python 3.12 Windows + Ubuntu 全绿），PR 正文贴 Gate 表即合入，**合完不另开文档 PR**。

## PR 即回执

| Gate ID | 裁决 | 改造要点与反例 | 回归测试节点 |
|---|---|---|---|
| `IR-G01` | `REMOVE` | 删 10 处硬切片与 4096 写死上限 | `<pytest 节点>` |
| `IR-G03` | `REMOVE` | 修 `commercial_stages` 7>6 bug/去重/宽容配置 | `<pytest 节点>` |
| `IR-G04` | `RELAX` | 默认 mode 不崩/开放市场/自动 label/UTC+14 | `<pytest 节点>` |
| `IR-G05` | `RELAX` | `2.x` 主版本兼容/逐行隔离/按需能力 | `<pytest 节点>` |
| `IR-G07` | `RELAX` | `render-section` 默认替换更新旧区块 | `<pytest 节点>` |
