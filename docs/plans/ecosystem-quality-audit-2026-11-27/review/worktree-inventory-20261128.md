# P0-12 工作区只读盘点

2026-11-28 UTC 从本机实际 Git 工作区读取。状态条数使用 Git 的普通未跟踪模式，一个目录可汇总多项。登记数包含主工作区。任何数字都只代表本次读取的状态。此次没有改分支、清理文件或切换实际运行服务。

| 仓库 | Git 工作区登记 | 主目录状态条数 | 暂存条数 |
|---|---:|---:|---:|
| company-wiki | 39 | 344 | 7 |
| filing-fetch | 35 | 63 | 36 |
| earnings-transcripts 内层仓 | 7 | 5 | 0 |
| revenue-forecast | 33 | 16 | 0 |
| revenue-forecast-audit | 8 | 3 | 0 |
| StockWiki | 37 | 36 | 0 |
| MeetingConverter | 7 | 6 | 0 |
| industry-research | 10 | 5 | 0 |
| StockQAbyLLM | 13 | 13 | 0 |
| invest-quick-scan | 24 | 1598 | 0 |
| investment-dashboard | 42 | 45 | 0 |

上述 11 个 Git 仓合计 255 条工作区登记。只有 IQS 出现一条 Git 可清理元记录，其记载路径仍存在，且登记 HEAD 不是已发布 IQS 主线的祖先，因此保留。主目录含暂存或并行工作，继续保留。各仓发布分支与验证 SHA 以 PWF 发布表为准，主目录 checkout 不能推断正式运行版本。StockWiki 盘点后以快进方式并入只读收据切片并逐文件校验原有 11 个修改。

StockInfoDLSimple 本机主要目录没有自身 Git 元数据。已核对公开仓的 v2-clean-rewrite 发布线和实际测试隔离仓，旧 StockInfoDownloader 的主线保持原样。工作区处置前还要按所属仓查独有提交和当前使用情形。本文件记录先完成的只读摸底。
