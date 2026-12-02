# SID-G07 · 公告标题与财报期次

## 交给一个 harness 的范围

所属模块 StockInfoDLSimple。在 `C:/Temp/s6a/sid-r09` 使用 `codex/s6-p3-r09-sid-remediation`。已按发布分支 `v2-clean-rewrite` 的 `f7b5493121ebd5cd0bb730b21800bc6894b81f65` 建好工作树。第一步在这个目录读本卡、[门禁台账](../p3-runtime-gate-relaxation.md) 的 `SID-G07` 和[所属整卡](p3-r09-sid-remediation.md)，核对当前提交和未提交路径。这个 harness 独占这一项，整卡其余工作由总控排队。

`src/stockinfo_dl/domain/report_metadata.py` 是归属期判断的唯一实现。需要传递公告类别或日期时，可改本仓调用该函数的记录适配处及其定向测试。保持原有 `report_metadata(title)` 和五元组兼容。 其他 owner 负责巨潮分页、交易所发现、下载、FF 和 CWP 的身份或额度协议。

## 从旧版到公开入口

1. 先从公开 `sid-cwp-adapter` 的 discover 入口送入本地巨潮响应夹具，再核对归一化元数据。旧版分别会漏认 `2024一季报` 的所属年、`2024年中报` 的 H1 或 `2024Q3报告` 的期次。不要只测正则。
2. 在 `tests/unit/test_s6_report_period_titles.py` 固定旧版的可复现差异，再改本仓实际入口与实现。覆盖 `2025中期报告`、带修订标记、全角空格、历史年和相同代码的跨年公告。显式报告年优先于发布日期。只有标题缺年且权威类别、公告日期足以唯一确定归属时才回退，同时保留依据。对季度不明、跨年无法确定或仅在正文引用年份的公告，保留未知。不得猜公司或报告年。
3. 在各自临时根执行 `python -B -m pytest -q tests/unit/test_s6_report_period_titles.py tests/unit/test_cninfo_api_fixture_contract.py`。再从源码目录以外运行安装包的公开入口一次。旧回归若断言了本卡的误拒，改为断言新的正确行为，交接时指出对应测试。
4. 验收观察量为：同一组公告在公开结果中出现正确的种类、年份、FY/H1/Q1–Q4 与修订标记，含一个应当维持未知的反例。 复验处理完自己的临时根。Windows 本机复用 `C:/Temp/s6a/p3-win-private-tree-v2.ps1` 运行 Git、Python 与测试子进程。公开入口的本地替身不访问外部网络。

## 独审与交接

功能候选可独立完成。由另一位 agent 从冻结的源码提交自己复跑关键正反例和公开入口，审查所有变更、范围和漏测事项。修复其发现、重验后再交接。将结果放入本仓 `docs/plans/s6-p3-09-sid/review/p3-r09/sid-g07/handoff.md`，随附或链接原始 RED/GREEN 记录和独审回执。写明门禁 ID、旧版 SHA、源码 SHA、证据提交、命令与退出码、预期与实际、独审是否通过、分支及 PR、是否已入主线。在本仓 PWF 回填相同链接。

由本仓 harness 提交并推候选，ROOT 签收并协调合并。P3-R09 的全仓计数与统一工具验收由整卡 owner 汇总，引用此份证据。若新发布线已经修好同一问题，用旧版本复现与主线同用例、源码和审查证据交付，避免复制实现。
