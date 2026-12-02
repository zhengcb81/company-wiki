# IQS-G05 · 用已注册的透镜 ID 选择研究问题

## 接手范围

工作目录为 `C:/Temp/s6a/iq-r06`，分支为 `codex/s6-p3-r06-iqs-remediation`，起点为 IQS 的 `origin/master@d94ce2da7491e49076b7028d796cc27f5b8067bf`。先在该目录核对 HEAD、分支和局部改动，读 [G05 台账](../p3-runtime-gate-relaxation.md) 与 [P3-R06 整卡](p3-r06-iqs-remediation.md)。本卡只负责 `enabled_lenses`。同一 G05 的通用手动覆盖和 G14 的风险判断、题目优先级仍由 IQS 整卡负责人接续。

这项能力服务于扩展题库。基线默认题库有 48 个模块，其中没有投资透镜。用现有 `tests/test_routing.py` 中的已注册透镜离线夹具。生产改动限 `scripts/iqs_scan/questions/routing.py`，回归放进新文件 `tests/test_registered_lens_selection.py`。复用当前公开路由协议和已发布的题包格式。IQS 工作台、StockWiki/StockQA 调用、付费执行与已发布归档由原 owner 维护。PR #16 涉及工作台 owner，本卡无共同写入文件。

## 先复现，再修改

1. 在一次性短目录中，参照 `RoutingTests.test_new_lens_requires_registered_policy_and_explicit_nontransferable_authorization` 构建题库，添加一项注册的 `user_lens` 并发布到该临时根。保留正常业务分类事实和一致的 as-of。要运行真实文件命令，可在隔离根放置冻结源码中的 `scripts/question_sets.py`、`scripts/iqs_scan/` 和 `schemas/`，与该测试题库同根，反馈目录也指向本次临时根。
2. 从该目录调用 `python -B scripts/question_sets.py resolve-route --input <identity-and-facts.json> --module-package-id <pkg> --user-policy <policy.json> --now-utc <UTC> --output <fresh.json>`。每组使用不同输出。基线实际观察为：`{"enabled_lenses":["fixture_lens"]}` 退出 1，报列表没有 `items`；完整旧字典退出 0 且选中；空策略退出 0 且无透镜；未注册 ID 的旧字典退出 2。记录标准输出、错误、退出码及结果中的 `profile_context.investment_lenses`。
3. 让请求中明示的已注册 ID 列表能够选择透镜。使用现有协议中“用户要求的策略选择”的语义，决策应能由原有 schema 及 foundation 校验。总控已实测，该协议可表示 `basis=policy`、`reason_code=user_requested`、无手动审批对象。当前阻断在路由的创建和快照解释两处。不要伪造操作员、到期日、来源证据或分类事实来填表。旧格式明示选择及已冻结历史决策仍能按本身记录读回，历史内容与 ID 保持一致。
4. 新列表应在缺少 actor/reason/valid_until 时完成真实路由。重复 ID 不应生成两条决定。未知 ID、把非透镜模块当透镜、在单一透镜条目夹带另一个 module_id 等真实坏输入仍应给出具体原因。没有明示选择时，事实或模型返回中提到同名透镜也不能自动选上。用至少两个不同的临时注册 ID 证明实现能泛化，并核对原有客观分类、重大风险覆盖与问题集合。
5. 在本仓跑 `python -B -m pytest -q tests/test_registered_lens_selection.py tests/test_routing.py`。从项目外的临时根再经 `resolve-route` 生成决定，按原 `decision_id` 走公开 `validate_route_for_execution` 或 `compose-route`，确认后续能读到选中的透镜。该过程只用离线题库。关闭冷读后检查原包和快照未被改写，移除本次临时目录。Windows 启动 Git、Python 与子进程测试时沿用 `C:/Temp/s6a/p3-win-private-tree-v2.ps1` 无窗运行器。

## 独审和交接

请另一位 agent 从冻结源码独立复验裸列表、完整旧字典、空策略、非法类型和跨模块冒用，检查通用手动风险覆盖、冻结文件、包契约、付费或调度入口的范围。修完其发现，由独审人对最终源码复验。将简报、机器可读回执和可复现的样本生成方法放在本仓 `docs/plans/s6-p3-06-iqs/review/p3-r06/iqs-g05-lens/`，入口为 `handoff.md`。记录旧、新源码 SHA、实际命令及退出码、冷读结果、清理结果、审查人员/结论、候选分支和 PR。owner 提交并推送候选，ROOT 负责接收并线。交接状态写明“G05 的 enabled_lenses 子项”，供整卡复用证据。
