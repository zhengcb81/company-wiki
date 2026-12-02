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

总控复验在提交 `f71c60bd86dea467837cb185c7db3f81d0da151f` 上发现 Windows 删除 `catalog.sqlite3` 时发生共享冲突。真实原因是种子夹具打开了 `SourceCatalog` 的缓存 reader，却让垃圾回收决定关闭时间。新增的独立负例保留对象引用，用 SQLite 排他切换日志模式并销毁两轮临时目录。旧代码同时出现 `database is locked` 和 `WinError 32`，固定后夹具在取出行数据时显式关闭所属连接。Windows 普通插件与默认临时目录 9/9 通过，退出日志确认自动删除成功。完整 reader CLI 20/20 通过。两次操作之间均可独占数据库，保留原先的数据和来源约束。

| 夹具复验 | JUnit | SHA-256 |
| --- | --- | --- |
| 旧夹具重现文件占用 | `close-red.xml` | `ac78e7bd06d0ad2ceff85eca8c519eed8536b1d793344ba481c87dec2ee88a09` |
| 普通运行和临时目录自动清理 | `close-green.xml` | `475e8291201027ca962f5bc373a0322c065d2353d5631caf02414fdd9f8762e1` |
| 整个 reader CLI | `closed-module.xml` | `cdc01132c4e0dbd2ffba35916a3906416d3102d5bc6561f118fe0f9c72bd78b3` |

总控独审 `a0eb9036009d72c6bdb587355f99b706c7532c80`，11/11 通过，Windows 默认临时目录完成自动清理。

## CI 公开调用与采样复验

正式矩阵在 Windows、Linux 同时暴露原 FF 组合测试将“省略限额”误写成“不得发现”。原夹具每次动作固定上报 0.01 美元，还未读入它真正收到的费用上限。实际配置的 CNINFO、SEC 与 HKEX 原文来源为免费公共披露端点。其他收费适配器在发起收费动作前负责比较它收到的剩余额度。CWP 只能据实记录适配器事后上报的费用，不能撤回已发生的费用。

- 使用正式 CI 固定的 FF `82c749464b494cf8dc9ec9e694c433adb02717e5` 调用公开 CLI。新测试在独立目录记录报价、收费动作及原件。三个市场免费发现和取件，原件可读且能复用；收费对照先以零额度询价，未取件或收费，然后给 0.01 美元，取得同一 accession 一次，重复调用未产生新报价、费用或下载。Windows 三市场和收费对照共 4 项通过，旧夹具的关键两项真实失败。
- 另用原先无条件上报 0.01 的故障适配器和完全缺少收据的适配器，检查 CWP 的公开错误仍分别记为 0.01 和未知，且均在发现后停止。Windows 两个 CLI 反例及所属用量套件 36/36 通过。CN 正式 SID 入口及离线 HTTP 运行另有 3/3 通过。组合测试使用本地 HTTP 或适配器夹具，无供应商收费。
- Ubuntu 压测的真实失败为进程在枚举与读取 `/proc/PID/status` 之间退出，导致采样线程损失此前有效峰值。E6、E7 共享一个采样实现，保留存活进程和已观测峰值；真实权限错误仍冒出。旧版四个竞争对照均失败。新实现的 Windows 五项通过，原生 Ubuntu 六项通过（含实际 worker benchmark）。
- 本批 JUnit 运行标记为 `ff-price-red`、`ff-price-green`、`fee-owner-g`、`sid-official`、`rss-red`、`rss-windows`、`rss-linux`。双平台正式组合与总控独审另按此批提交跟踪。
