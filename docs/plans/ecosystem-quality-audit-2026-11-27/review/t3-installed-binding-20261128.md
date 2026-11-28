# S6 P0-07 T3 安装态与正式绑定核对

2026-11-28 UTC。CWP 的源码候选已独审与 CI，发布为 `c070ea8f10a9a764165f47c5b87999a4bcae998d`。FF 使用已发布 `7159e68063a754ab2d1519ea7187f32334c1512a`。本次复验不启动下载，不创建、修改或重跑正式调度任务。

## 已验证的安装态

- 从已发布 Git 对象导出 CWP `pyproject.toml` 和 `src/`。离线运行 `pip wheel --no-index --no-deps --no-build-isolation`，用于本次验收的 wheel SHA-256 为 `b8f2fd540c77f38098f98a0af4336d6a64bd033857ead4516cea32000bcc77af`。
- 新建隔离 venv，在其 site-packages 用 pip 安装确切 wheel。真实 FF 副本由其已发布 Git 对象导出，使用已有 `WorkspaceClient`。检查 CWP 导入位置为 venv site-packages，`PYTHONPATH` 为空。
- 通过 FF 的公开连接对象显式配置 `commands.t3_workspace`，目标是 CWP 包内 `pythonw -B -m company_wiki.source_catalog.t3_workspace_cli`。隔离根中准备三市场的最小身份快照和可记录意外调用的 provider 配置。
- 以本次测试 run 打开 `cn_annual`、`hk_annual`、`us_annual`、`corrupt_original`。每案先验证所属目录，再关闭两次。目录均回收，原身份快照、采集配置及其本地指纹未改，真实 provider 派发、下载和付款均为 0。
- 从新进程运行原 FF 回执脚本的 `get --run-id`。无回执时返回原 `missing` 及退出码 2，未创建回执目录。隔离工作数据托管在 `TemporaryDirectory` 并已清除。

第二次使用当前宿主实际登记的 FF 采集配置和 CWP 三份身份快照重新执行四案 open 与两次 close。隔离工作目录全部回收，四个生产输入文件哈希前后一致，没有采集派发。用实际历史选择器 get --latest 查询 RF 原指向的 FF 回执目录，仍返回 missing、退出码 2，并确认目录未创建。测试绑定属于隔离环境。

## 正式宿主的真实缺口

实际 FF 定时任务当前使用其 scheduled deployment 的独立 `company_wiki.json`。连接有 catalog、query、open、local_prepare、transcript_import，缺 `t3_workspace`。四份 FF 技能的 T3 入口仍为旧实现，无已发布的 `ff_t3_native.py` 或 `ff_t3_workspace.py`。实际 CWP 来源服务使用 `sr-cwp-4154161d`，该目录无 T3 入口。默认 Python/CWP venv 内当前包是 editable 安装，不能作源码独立安装证明。

RF 已存作业的 FF 回执路径仍没有原 FF 回执，保留历史 `missing`。RF 本身的 run ID 不等于 FF owner run ID。正式复验应通过既有选择器查原回执，并保留存量执行记录。

## 接续顺序

1. FF 所属部署配置使用独立且明确的 T3 子配置。CWP 所属部署版提供经过上述验收的 wheel 与自己的工作区、已登记采集配置和身份根。避免改变其它现用服务。
2. 用实际专用连接运行 `open/close`，二次关闭已关闭范围。已关闭 tombstone 可以保留，活跃工作区和请求、下载、费用增量均为零。然后以已有历史选择器执行 `get`。
3. 记录实际解释器、发布 SHA、配置来源和正式验收的 run ID。已有离线结果与此实际启用的宿主证据各自保留。
