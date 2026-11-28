# CompanyWiki 公开入口启动故障覆盖

核验基线为 `de541e784aab7eec217bb9b35742b617541ad633`。生产入口建立 run/attempt 后才装配业务依赖。启动缺包与执行期间业务失败都写入本仓日志和原生诊断，不改变业务读写或费用。机器输出保持既有协议。普通命令使用现有脱敏终端格式。

## 实际入口

| 对外路径或调用方式 | 所属实现 | 合同或使用证据 |
|---|---|---|
| 11 项已发布 console scripts、对应 `python -m` 以及 RF 的旧 narrative-read 别名 | `src/company_wiki/app/cli.py`，已有轻量入口保持原位 | `pyproject.toml` 的 `project.scripts` 与模块路由对照 |
| `source_catalog.public_canonical_browser_cli`、`public_document_browser_cli`、`source_stream_cli` | `canonical_browser_command.py`、`document_browser_command.py`、`source_stream_command.py` | Dashboard 后端 `backend/dashboard/adapters/cwp.py` 和 `cwp_stream.py`，主仓模块合同 |
| `source_catalog.local_prepare_cli`、`official_source_cli`、`processed_document_cli` | `local_prepare_command.py`、`official_source_command.py`、`processed_document_command.py` | 本仓局部准备、官方来源与处理资料端口 |
| `source_catalog.public_legacy_source_link_cli`、`public_legacy_source_recovery_cli`、`public_source_readiness_cli`、`public_source_citation_cli` | `legacy_source_link_command.py`、`legacy_source_recovery_command.py`、`source_readiness_command.py`、`source_citation_command.py` | MB11 和 Dashboard F2 公开入口 |
| `source_catalog.financial_statements.cli`、`source_catalog.incremental_cli`、`source_catalog.t3_workspace_cli` | 财务报表 `command.py`、应用装配后的 `incremental_command.py`、`t3_workspace_command.py` | 离线财务重放、定时阅读及 CWP 所属的 T3 来源沙箱 |
| `automation.cli` 的 AUTO 公开入口 | `src/company_wiki/automation/cli.py` | 原公开入口已在日志 scope 中装配存储，使用相同缺依赖注入验证帮助可用 |

[MB11 入口所有权](../../mb11-cwp-2026-11-11/ownership.md) · [来源引文实际采用](../../dashboard-owner-gates-2026-11-20/f2-acceptance.md) · [局部准备合同](../../../implementation/main-legacy-local-reconcile/INTERFACE.md) · [官方来源合同](../../../implementation/pool-w03-official-flow/INTERFACE.md)

## 复现

在全新进程调用公开 `-m` 和注册安装方式。先用 `--help` 正控，再只在隔离 `PYTHONPATH` 放入缺失 YAML 的合成模块。旧基线的 13 个扩展入口在 owner 初始化前退出，原始 traceback 会显示合成凭据。AUTO 对照仍可打开帮助。复验从原 run/attempt 冷读一个失败，核对异常类型、脱敏后的原生消息、实际退出和正常 stdout。针对原件流与浏览分别保留现有协议测试。T3 由应用注入原四项子命令，原沙箱身份、状态与参数仍由所属 workspace 处理。定时阅读从同一应用根组合目录与摘要端口。

```powershell
python -m pytest tests/unit/test_owner_runtime_feedback.py tests/unit/test_runtime_trace_occurrence.py
python -m pytest tests/contract/test_layer_public_boundaries.py tests/contract/test_source_stream_cli.py
```

执行程序无法生成进程、解释器在 Python 入口之前故障、强停发生在应用尚无机会写入时，由既有监督进程或任务宿主报告。只剩无法核实的历史侧车指针时陈述实际缺口，不能把其他尝试当作原失败。不从启动回执推断已发生下载或付费。

## 原生错误日志的反向恢复

F4 有独立可读观测包时按原身份采用。观测目录被普通文件占用时，按本仓 `runtime_errors.log` 的原生产记录回读，包含有无事件时间线两种情况。原 run、attempt、step 与调用别名用于定位同一故障。返回诊断不创建时间线、补投、业务执行或费用事实。对不存在或不可读的历史做查询时，查询本身不追加新故障或轮转被查询文件。直接编译错误、读取原历史不可证实与已捕获的业务错误保留各自含义。

定向回归见 `tests/unit/test_runtime_error_log_recovery.py`。回放来自公开 source-read 进程的真实文件缺失，阻塞可选输出路径，并在独立冷读进程核对诊断、错误退出、异号隔离和原文件字节。另用真实 logger 记录调用别名与业务尝试不一致的事件，验证只剩本地错误日志仍可回查。


## 发布前兼容复验

保留原 console scripts 注册的 module:main 和历史 -m 命令。薄入口统一进入 `app/cli.py` 的运行边界。应用用一份声明式、带类型的目标表装配所属模块公开端口。启动失败仍在应用完成业务对象装配前留下原始异常和退出，调用参数不能指定新的加载目标。静态测试核对目标文字值、所属路径和公开导出，拦截函数体中分散的业务导入。此处沿用原静态基线与判定规则。

投资组合原件改由原组合布局 owner 按已配置根选取，真实路径可迁移。二进制读回命令保留原包注册、stderr 收据、stdout 字节及错误原因。回归测试通过公开入口验证，在真正读取配置与启动叙述任务的 owner 符号处注入失败。Windows 子进程明确继承测试指定的 stdin/stdout/stderr，并使用无窗口模式。
