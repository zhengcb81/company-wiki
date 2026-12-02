# SQA-G13 子项 · 外部检索的语言标签

## 一个 harness 的任务

StockQA 在冻结检索计划时只允许形如 `en-US` 的语言和地区组合。`en` 没有地区，`zh-Hant-TW` 包含文字体系，`es-419` 表示拉丁美洲，合法检索请求会在发给检索商之前被拒。让计划能如实保存这些语言偏好，各检索商适配器按自己的接口表达它们。[门禁台账 SQA-G13](../p3-runtime-gate-relaxation.md) · [StockQA 所属整卡 P3-R01](p3-r01-stockqa-remediation.md)

**工作目录** `C:/Temp/s6a/qa-r01`，**分支** `codex/s6-p3-r01-stockqa-remediation`，所属仓库 `StockQAbyLLM`，发布线 `master`。ROOT 准备这个工区。业务基线为 `36828c48141fd5cbdcad2577e04be3de6c882ed5`，随后 `4b53ea2f257fe32aeb6d99aea643f4f3c7e7b4f3` 只更新安装卡的四份文档。第一步在指定目录核对分支、实际 HEAD 和未提交路径，读本仓 `docs/plans/s6-p3-01-stockqa/task_plan.md`。若起点又快进，比较下述业务文件后记录真实基线。此切片可立即实施，整仓工具升级另行排程。

**写入范围** 为 `src/config/quick_scan_external_values.py` 中的计划语言值、`src/config/quick_scan_search_policy_v1_{1,2,3}.schema.json` 中的 `locale`、`src/providers/external_search_provider.py` 的语言参数读取和 Brave 请求构造，以及本卡独立测试和本仓交接目录。需要抽取共用纯语言标签值时，放在本仓无 I/O 的下层，配置与 provider 消费同一语义。SQA-G13 的摘要条数、响应大小、token、pack、其他 G13 子项继续 OPEN。费用、已付授权、重试、去重、安装和其他仓库仍由原 owner 处理。

## 从公开入口固定 RED

1. 使用 `tests/unit/test_quick_scan_external_context.py` 的 `_journal_plan()` 合成夹具，除了 `locale` 所有字段保持相同。通过 `src.config.quick_scan_external_values.validate_external_plan()` 调用旧实现。ROOT 已在主线实测 `en-US` 原样返回，`en`、`zh-Hant-TW`、`es-419`、`de-CH-1901` 全部得到 `ValueError("invalid external plan locale")`。以真实结果建立 `tests/unit/test_s6_external_search_locale.py`，保留至少一个有脚本和一个无双字母地区的正例。
2. 从真实 `load_search_policy()` → `execution_query_plans()` 再到 `QuickScanWorkStore.begin_external_search()`、`ExternalSearchProvider.fetch()`，复用现有合成策略、临时 SQLite 与 `tests/unit/test_external_search_provider.py` 的 HTTP 测试边界。三个版本 schema 对含 `execution_plan.locale` 的原输入都应放行。让 Brave 和一个本来就不发送地区参数的 provider 各走一次；记录实际发出的请求参数并读回账本里的原计划。禁止访问真实供应商，临时目录结束后恢复。

## 代码和验收

- 在计划边界一次处理标签语义。支持语言、文字体系、地区及合理变体，避免公司、市场和示例标签白名单。原计划保留调用者的标签，保证既有 `en-US` / `zh-CN` 的冻结记录、缓存身份和已有请求行为。验证实际配置、运行和历史读取路径，无需迁移既有账本。[RFC 5646 第 2 节](https://www.rfc-editor.org/rfc/rfc5646.html#section-2)
- 在 Brave 请求构造处解释供应商字段。`country` 接受供应商能表达的国家或全球范围，`search_lang` 表示内容语言；数字地区不能充当国家码。对无法准确表达的细分保留原标签，采用明确且可复验的退化行为，例如回退为支持的内容语言，或全球范围，不能悄悄改成不相关国家或第一种语言。其他适配器沿用现有协议。供应商确实返回错误时保留原诊断及原尝试。避免为语言偏好另起一次联网能力探测。[Brave 官方参数](https://api-dashboard.search.brave.com/api-reference/web/search/get)
- 负例要证明带 CR/LF、控制字符或空值不能进入请求；不同于原冻结意图的语言不能偷换已登记作业。断言这些情形 HTTP 调用数为零。合法需求走一次离线 HTTP 边界，检查 `en-US` 旧行为，并用 `zh-Hant-TW` 和 `es-419` 或 `en` 检查新行为。保证 `zh-CN` 已有 Brave 请求语义仍可复现。
- 用 `python -B -m pytest -q tests/unit/test_s6_external_search_locale.py tests/unit/test_external_search_provider.py tests/unit/test_quick_scan_external_context.py` 运行本次验收。Windows 复用 `C:/Temp/s6a/p3-win-private-tree-v2.ps1` 启动 Git、Python 和测试。记录基线与修改版的调用、退出码、参数和结果，证据中只用合成凭据。既有测试若编码了原先的误拒，改成对新语义的正反断言并在交接说明位置。

## 独审和交接

功能提交冻结后，由另一位 agent 读完整 diff，在同一源码 SHA 自己跑正例、负例与公开入口。检查三份 schema、计划、供应商实际请求和已保存记录是否一致，核对 HTTP 次数以及临时目录是否恢复。作者修复发现，独审员复验最终版本后才交接。

在本仓 `docs/plans/s6-p3-01-stockqa/review/p3-r01/sqa-g13-locale/handoff.md` 记录子项 ID、父项其余 OPEN、原基线、最终源码和证据提交、复现命令与退出码、RED/GREEN 证据、独审结论和版本、分支及 PR。在所属 PWF 链接此报告。由 harness 提交、推送候选，ROOT 接收并协调并线。重新开工如发现同一改动已发布，沿用旧版 RED，在最新源码复跑并提交接收证据。
