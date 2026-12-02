# StockWiki 施工卡 · SW-G12 的来源品质标记兼容

**交付目标**　StockWiki 读到 CWP 新增的品质标记时，公开读取和投影都能逐字保留标记，调用者仍能重放原文。用户可将此卡直接交给一个独立 harness。该卡只交付 SW-G12 中的 `quality_flags` 子项。

| 项目 | 约定 |
| --- | --- |
| 工作目录 | `C:/Temp/s6a/sw-r03`，由总控从 StockWiki 本地 `master` 建好 |
| 分支与基线 | `codex/s6-p3-r03-stockwiki-remediation`，发卡基线 `d6596099567ddc228cfe5be961ef4da6651560ae` |
| 实现与测试写入范围 | `stockwiki/_source_reader_v2_wire.py`、`tests/test_source_export_v2_reader.py` |
| 本卡 PWF 与交接 | 本仓 `docs/plans/s6-g8-quality-flags/`。计划、运行结论、独审和最终交接均放在此目录 |
| 对外接口 | `stockwiki.source_reader_v2.load_bundle(raw)`、`project_source_identity(bundle, source_id, locator=...)`、`replay_text_locator(...)` |
| 发布 | StockWiki 当前无 Git 远端。交付本地分支和精确提交号，由总控合成进入本地 `master` |

总控在发卡前只读核对了 74 个本地工作树。两个拟写文件的工作树内容和暂存内容均与各自 HEAD 一致，尚未并入 `master` 的提交也未修改它们。正在运行的研究项目使用主工区。授权与付费握手、引用清单的扩展字段和跨层重算哈希仍归各自后续工作；本卡以这两个文件为实现边界。

## A　复现和固定期望

1. 在指定工作树确认分支、HEAD 和两个目标文件的状态。核对本卡基线是当前分支的祖先。如果发现另一个任务正在写这两个文件，将实际分支、文件和差异交给总控协调。
2. 先读 `tests/test_source_export_v2_reader.py` 的真实 producer golden、`_mutated_bundle`、`test_unknown_quality_flag_is_refused` 及原文重放用例。只读 `tests/fixtures/source_v2/source_export_bundle.json`，文件 SHA-256 为 `50127fc93f77e38f391917e5b152037c5375e385eedd0284419555348e16d793`。在内存中复制第一个 span，增加 `ocr_table_reconstructed` 和一个由测试生成的全新标记。沿现有测试 helper 重新生成该副本的外层 bundle digest 和 export ID。
3. 将原先期待拒绝新字符串的用例改成期望公开成功，先运行得到红例。总控从公共门面实测，当前原始 golden 成功，新字符串报 `invalid_quality_flag`，标记为数值或同一个字符串重复时都报 `invalid_span_record`。保留这些负例。

## B　实施与验收

标记名由来源系统演进。接收端负责校验列表结构与字符串的形状，按原序保留每一个标记。用通用逻辑移除对已知名字集合的依赖；对第二个陌生标记重做验证。外层来源身份、原文、定位、既有解析状态和报告的核实状态继续遵循当前公开协议。

在 `C:/Temp/s6a/sw-r03` 中执行以下测试选择。Windows 由宿主当前的无窗入口运行 Git 和 Python，现有可用入口为 `C:/Temp/s6a/p3-win-private-tree-v2.ps1`。使用独占临时根并在结束时清理测试生成物。

```text
python -B -m pytest -p no:cacheprovider -q tests/test_source_export_v2_reader.py
```

- 正例要验证公开 `SpanView.quality_flags` 的顺序和内容，以及带同一 `locator` 的 `project_source_identity` 返回的 `quality_flags`。检查原输出中的 `source_id`、`locator`、`parse_status`、`verification_status` 及实字节重放的原文片段。新标记仅传递来源品质信息。
- 数值成员、重复成员、原文与定位不符、外层摘要被篡改应保持原有错误。原始 golden 文件的散列与开工时相同。
- 测试和正式提交应覆盖同一业务源码。报告实际通过、失败、跳过或环境阻塞和测试根清理情况。把产品和测试形成正常本地提交。

## C　独审与交接

请在交接前另启一名没有参与实现的审查 agent。提供这张卡、冻结的产品提交、真实 golden 路径和复验命令。要求它从公开门面自行选择另一段新字符串，复核正负行为、两处输出、原文字节重放、范围与清理，并审查是否将来源标记误当成研究判断。修复其发现的所有实际问题，并由独审在最后一版复验。

在本仓 `docs/plans/s6-g8-quality-flags/handoff.md` 写明基线、分支、冻结产品/测试 SHA、独审所验 SHA、运行命令与结果、实际写入文件、原始 golden SHA、清理结果，以及剩余 SW-G12 事项。若独审与交接另有纯文档提交，同时列出最终交接 SHA 和可读取的审查收据。将工作目录、两个提交号和交接文件路径报告给总控，即可交接。

