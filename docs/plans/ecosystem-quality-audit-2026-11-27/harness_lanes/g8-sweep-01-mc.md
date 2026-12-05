# 整仓清零施工卡 · MeetingConverter（MC 剩余 3 条门禁一次性清零 → 7/7）

> 全局执行、分级审查与回执复用统一遵循 [S6 总控规则（SSOT）](../priority-and-dispatch-20261202.md#模块提交与批次发布)，本卡不重复粘贴总规。

## 派工（1 仓 = 1 卡 = 1 PR）

- **模块与正式分支 / 基线**：`MeetingConverter` / `master` / `f860035b6`（`MC-G01..G04` 已并线，本卡清完即达 **7/7 G8 整仓清零**）
- **独立工区与分支**：`C:/Temp/s6a/sweep-mc`（分支 `codex/g8-sweep-mc`）
- **本卡清零 Gate ID 清单（全部 3 条为单仓 `RELAX`，零跨仓依赖）**：
  1. **`MC-G05`（RELAX · 断点续译免重付 STT）** — `src/meeting_converter/pipeline/pipeline.py:158-165` (`transcribe_one`)：
     - 现行问题：`if not force and original_file.exists():` 直接跳过整文件，导致翻译失败后不带 `--force` 无法补翻译、带 `--force` 又重跑整场转写。
     - 治本改造：原文已存在但缺译文/双语稿且需要翻译时，跳过 STT 直接加载已有原文仅跑翻译。
     - 回归：预置原文无译文、运行 `force=False`，断言 STT 调用次数 `== 0` 且产出译文与双语稿。
  2. **`MC-G06`（RELAX · `ffprobe`/静音检测/空块健壮回退）** — `src/meeting_converter/engines/mimo.py`、`src/meeting_converter/audio/audio_utils.py`：
     - 现行问题：先跑 `ffprobe` 再查体积（缺 `ffprobe` 误杀小音频）；`silencedetect` 非零不回退均匀切分；`-c copy` 产出空块不回退重编码。
     - 治本改造：先判体积使 `ffprobe` 尽力而为；静音检测失败回退均匀切分；空块回退 `-acodec libmp3lame` 重编码。
     - 回归：模拟缺 `ffprobe` 的 1 MB MP3 与 `silencedetect` 失败的大音频均成功完成。
  3. **`MC-G07`（RELAX · 单段翻译失败保留全部已付费段落）** — `src/meeting_converter/translation/translator.py:96,104-131`：
     - 现行问题：硬编码 `max_tokens=4096`；`translate_paragraphs` 中任意一段抛异常即中断并丢弃此前已付费译文。
     - 治本改造：`translate_max_tokens` 可配置（默认 8192）；逐段捕获异常，失败段插 `[翻译失败 — 保留原文]` 占位并记录错误摘要，**严格保持译文段数与原文段数一致（守住 `MC-G08`）**。
     - 回归：5 段中第 2 段失败，断言仍产出完整 5 段（1/3/4/5 为译文，2 为占位），且与原文段数对齐。
- **保留防线（`KEEP`，不可破坏）**：`MC-G08`（原文/译文段数对齐）、`MC-G09`（收到可计费 200 头后禁盲目重试防重扣费）、`MC-G10`（强指定付费引擎缺密钥与 SQLite 幂等冲突）。
- **范围防火墙**：只改上述 3 条门禁与对应测试；严禁顺手夹带架构重构、局部导入清理或日志模块重写（留待 `P3-R12`）。

## 实施与验证

1. 同一分支连续改完 3 条，**免切旧版录 RED**，直接写新版正向与 `KEEP` 反例回归（离线零外网、零付费、统一 UTF-8）。
2. 开发快检：`python .github/scripts/ci_scope.py test --base master` + `ruff check` + 本卡修改测试文件。
3. 分级审查：3 条均为单仓 `RELAX`，完成改写后做 **最多 1 轮**独立审查，**仅允许因 P0/P1 阻断**（触犯 `MC-G08..G10`、功能失败或静默丢数据；P2/P3 不打回）。
4. 合并前双平台全量（1 次）：在最终冻结分支跑 1 次 [`ci.yml`](https://github.com/zhengcb81/MeetingConverter/blob/master/.github/workflows/ci.yml) `workflow_dispatch`（Python 3.13 Windows + Ubuntu 全绿），PR 正文贴下表即可合入，**合完不另开文档 PR**。

## PR 即回执

| Gate ID | 裁决 | 改造要点与反例 | 回归测试节点 |
|---|---|---|---|
| `MC-G05` | `RELAX` | 已有原文缺译文时免 STT 续译 | `<pytest 节点>` |
| `MC-G06` | `RELAX` | 体积优先+静音/空块回退 | `<pytest 节点>` |
| `MC-G07` | `RELAX` | 可配 max_tokens+逐段容错保段数对齐 | `<pytest 节点>` |
