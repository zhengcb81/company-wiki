# CWP-G13 采集预算与只读查询

2026-12-02。基线为 `8e089a81e3fe7a83aec2d505ddd944af7ea9cce1`。本记录对应[门禁清理清单](../../p3-runtime-gate-relaxation.md)的 CWP-G13。

## 入口行为

| 调用 | 取得的结果 |
| --- | --- |
| `ensure --mode exact`，未指定下载 | 从已有目录读取。即使带着旧 `--binding-file` 或未配置下载器也可成功。标准错误给出一次范围提示，标准输出保留原 JSON。 |
| `ensure --mode latest_as_of`，未指定下载 | 在真实配置的适配器上做有界的元数据发现。待取文档返回 gap，供应商故障标为不可用。提供旧下载绑定会给出提示。 |
| `ensure --allow-download` 或 `close-gap` | 复用同一预算进行发现和取件。旧绑定可收窄 provider、accession 和字节。再次运行可复用已验原件。 |

三个 `--max-download-*` 字段可分别传入。可在采集配置的 `request_limits` 设置 `max_response_bytes`、`max_seconds`、`max_cost_usd`。同一项两处都有时取较小值。都省略时，分别沿用有界发现的 16 MiB、采集配置的 `timeout_seconds` 和零美元。零美元是费用上限，实际费用与未知费用仍由适配器的用量回执区分。适配器单次超时继续生效。原有明确范围和已出资调用保持有效。

## 复验

在隔离的目录、原件和子进程适配器上运行真实 CLI。基线 7 项中 5 项失败，分别为只传时间、字节、费用、完全省略三项和只读绑定。完整旧调用与模拟供应商不可用两项通过。修改后，同一批 7 项全部通过。

- `tests/contract/test_source_version_reader_cli.py` 覆盖适配器实际收到的三项限额、成功发现、不可用、旧范围、原件哈希、零下载、暂存目录无遗留。
- `tests/unit/test_dayu_sdk_config.py` 覆盖更小的请求或配置上限、无效数字和不能兑现预算的适配器。
- `tests/contract/test_single_intent_latest_acquisition.py`、`test_acquisition_failure_return_paths.py` 与 `tests/integration/test_acquisition_failure_cli_e2e.py` 覆盖真实取件、旧的明示调用、费用归属、失败用量、再次运行复用同一原件。离线收费夹具每次返回 0.01 美元，操作的配置预算是 0.02 美元，首次发现和取件各一步，重跑零次。

Windows 离线组合 93/93 通过，后补的只读精确来源 SHA、完整与单项限额两种导入及复用 3/3 通过。Ruff 通过，mypy 核对 617 个源码文件通过。测试共用同一生产实现，未访问外部供应商或生产原件。测试目录 `C:/Temp/s6a/c13-proof-1202` 的 JUnit 记录如下。

| 阶段 | JUnit | SHA-256 |
| --- | --- | --- |
| 基线出现五项误拒 | `baseline.xml` | `d7bb77e10f9493716fd352b1b7020c919f5eb669c073f431735bd772437df29e` |
| 同组全绿 | `green-first.xml` | `b2cd1065868e96fe1604a2ae9993b461348383f7a24e93ae06aca71fbf86aaec` |
| 七个测试文件 | `accept.xml` | `157ae9b4e5ee836221be126012e828a5d3e61986d2d5e42635225454ed3ab3e0` |
| 最终补充复验 | `extra.xml` | `b3f1371e407b3b6f87eb514ec497f57c8c725019e081da7619232e6122e33245` |

独立审查和精确版本的远端 CI 由总控在候选发布后验收。
