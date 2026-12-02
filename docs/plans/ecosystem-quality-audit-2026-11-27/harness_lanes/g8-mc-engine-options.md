# MC-G01 · 转录模型与计算类型透传

## 交给一个 harness 的范围

所属模块 MeetingConverter。在 `C:/Temp/s6a/mc-r12` 使用 `codex/s6-p3-r12-mc-remediation`。已按发布分支 `master` 的 `0cb9861f37478845b1023af8f16fd4583d1908e1` 建好工作树。第一步在这个目录读本卡、[门禁台账](../p3-runtime-gate-relaxation.md) 的 `MC-G01` 和[所属整卡](p3-r12-mc-remediation.md)，核对当前提交和未提交路径。这个 harness 独占这一项，整卡其余工作由总控排队。

`src/meeting_converter/cli/transcribe_command.py` 的模型、计算类型选项及 Whisper 配置传递。只在确有第二处同类白名单时联动本仓 `engines/whisper.py`，由实际引擎负责能力判定。 其他 owner 负责通用 CLI 日志改造、音频扩展名、转码策略、已付费分段恢复和公共检查工具。

## 从旧版到公开入口

1. 通过 `meeting-converter` 的真实参数解析和转写调用路径，将 `--model large-v3-turbo --compute-type int8_float16` 传给离线记录参数的引擎。用临时音频，记录旧版退出码、stderr 及引擎调用数。
2. 在 `tests/test_s6_transcribe_backend_options.py` 固定旧版的可复现差异，再改本仓实际入口与实现。验证新模型名、本地模型目录、`auto`、原默认值及 CLI 对已配置默认值的优先级。注入引擎确实不支持的值时，应能看见原生诊断，不能假装转写成功。使用本仓既有引擎替身记录最终入参，隔离模型缓存，零模型下载、零转录或翻译费用。
3. 在各自临时根执行 `python -B -m pytest -q tests/test_s6_transcribe_backend_options.py tests/test_transcribe_integration.py`。再从源码目录以外运行安装包的公开入口一次。旧回归若断言了本卡的误拒，改为断言新的正确行为，交接时指出对应测试。
4. 验收观察量为：一组新参数和一组旧参数到达相同引擎所有者，失败反例可从相应诊断读回。 复验处理完自己的临时根。Windows 本机复用 `C:/Temp/s6a/p3-win-private-tree-v2.ps1` 运行 Git、Python 与测试子进程。公开入口的本地替身不访问外部网络。

## 独审与交接

功能候选可独立完成。由另一位 agent 从冻结的源码提交自己复跑关键正反例和公开入口，审查所有变更、范围和漏测事项。修复其发现、重验后再交接。将结果放入本仓 `docs/plans/s6-p3-12-mc/review/p3-r12/mc-g01/handoff.md`，随附或链接原始 RED/GREEN 记录和独审回执。写明门禁 ID、旧版 SHA、源码 SHA、证据提交、命令与退出码、预期与实际、独审是否通过、分支及 PR、是否已入主线。在本仓 PWF 回填相同链接。

由本仓 harness 提交并推候选，ROOT 签收并协调合并。P3-R12 的全仓计数与统一工具验收由整卡 owner 汇总，引用此份证据。若新发布线已经修好同一问题，用旧版本复现与主线同用例、源码和审查证据交付，避免复制实现。
