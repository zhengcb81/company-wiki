# ET · 采集意图与来源选择
工作目录 `C:/Temp/s6a/g8-et-intent`，分支 `codex/s6-g8-et-intent`，从 ET 正式 `main@569528fa` 开工。负责 ET-G01、ET-G02。

## 第一步与边界

从 `tests/test_retrieval_cli_e2e.py` 的原语言电话会请求出发，对同一来源分别通过正式工具预检、发现和采集入口。只更改本仓 `src/earnings_transcripts/` 的请求规范化、配置、相关调用者及本仓测试、PWF。FF 的请求构造和 CWP 入库由总控做组合验收。已交付的 ET-G05 是历史正文提取，两者可独立推进。

## 实施与接口

基线 `contracts/transcript_preflight.py` 既要求 `download_authorized` 存在，又按布尔值拒绝，`transcript_provider_settings.py` 默认关闭免费来源。以公开命令表达操作意图，在同一处解析 provider 设置。省略旧字段及历史 true/false 均应可处理。显式指定的免费源从预检、能力描述、发现到执行都选中同一源。允许用户显式关闭它。沿用配置密钥归属、真实请求和费用预算。只读本地操作不能因去掉布尔值而联网。保持现有返回字段和原文语言。

## 验证与交接

用临时目录和本地可计数传输替身跑真实 CLI，记录默认免费源成功、显式关闭、付费源缺设置、显式零请求额度以及命中本地原件。分别核对采用的 provider、实际请求数、重复读取和失败原因。把旧版失败与新结果放在同一对照里。运行本仓 `test_retrieval_cli_e2e.py`、`test_provider_cost_capability.py` 和改动所及的协议用例。交付前由另一独立 agent 从 CLI 复核代码、路由与未覆盖入口，修完发现后复验。在本仓 S6 PWF 记分支、源码 SHA、命令、结果和余项，推送普通 PR 至 `main`，把 PR、独审记录和 FF 可复用的离线请求样例交给 ROOT。
