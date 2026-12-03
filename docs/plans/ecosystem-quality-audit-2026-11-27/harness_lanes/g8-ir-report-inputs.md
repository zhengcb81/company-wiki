# 行业研究 · 可选材料缺失时仍能交付有依据的报告
工作目录 `C:/Temp/s6a/g8-ir-inputs`，分支 `codex/s6-g8-ir-inputs`，从正式 `main@8d61ea38` 开工。负责 IR-G06、IR-G08。

## 第一步与边界

基于 `tests/fixtures/report_generator/` 建立隔离输入。分别移去可选公司清单、问题集，让现有输入出现“8/10”“8.5分”“N/A”和一条普通文字来源。走用户实际使用的生成报告入口；再走生成问题的实际 CLI 并省略可选 `--data`。只写本仓 `src/industry_research/reporting/`、相应公开 CLI 和生成问题的输入协调、测试与 S6 PWF。快扫区块替换 IR-G07 与此前已交付的报告发布改动另有范围。

## 实施与接口

读取 owner 区分可选缺失、已提供但损坏、研究所需主框架缺失；渲染保留已有章节、依据和完整输入。统一解释有明确分母的分数和有意义的文字，保留原意；“N/A”不能变为 0，未知对象不能变为已验证数字。可局部报告的问题指出来源字段。生成问题沿用原 operations 层支持的无数据路径，无需模型密钥就能以可计数本地模型替身验收。

## 验证与交接

用 `tests/test_report_generator.py`、`tests/test_s6_render_complete_report.py`、`tests/test_deepseek_boundary.py` 加公开入口测试。完整夹具仍出同口径报告；缺可选文件仍有报告；坏主框架不会覆盖上一次有效报告。检查多条来源、分数和正常输入的中文字符，费用为零。交付前独立 agent 从读者角度对照原值、缺项说明和两条 CLI，修复问题后复测。把真实命令、源码 SHA、输出路径和独审记录写本仓 S6 PWF，普通推送 PR 至 `main`，把验收入口交 ROOT。
