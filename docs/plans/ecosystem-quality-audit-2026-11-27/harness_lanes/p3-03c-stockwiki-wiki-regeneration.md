# P3-03C StockWiki 安装版 Wiki 重生成

## 工区与基线

- 工作目录 `C:/Temp/s6a/sw-wr`，只在这个短路径工区施工。
- 仓库 StockWiki，分支 `codex/s6-p3-stockwiki-wiki-regeneration`，基线 `12d2a5bd14cd49093f6482129fb21bc7435bc0b8`。StockWiki 当前无 Git 远端，交付本地提交与树 SHA。
- Phase 3 上位要求见 [总计划](../task_plan.md)。P3-03 的 C06、评估、观察和备份由其它工作线负责。

## 第一步

读 `stockwiki/remediation.py`、`runs/regenerate_wiki.py`、`tests/test_regenerate_wiki.py`、`tests/test_remediation.py`，以及 `pyproject.toml` 中的打包范围。用已有本地缓存夹具，从不含检出的临时公司资料目录运行真正的已安装 StockWiki 重生成或健康修复入口，增加红测并保存原异常。历史实现向 `sys.path` 加资料目录的 `runs` 后按裸模块名加载。单独安装的 wheel 未包含该脚本，客户工作区也可以有同名文件。空目录的 `--help` 覆盖不了这条实际业务路径。

## 接口和写入范围

- 保留 `remediate_findings(paths, findings, *, dry_run, enrichment_budget, policy)` 和现有成功、失败、分组运行语义。重生成只读缓存并写该 `WorkspacePaths` 中的派生 wiki，保留 `incremental` 和默认全量行为。包内重生成 owner 公开一个接受 `WorkspacePaths` 的入口。旧 `python runs/regenerate_wiki.py` 依旧可接受现有 `--root` 与 `--incremental`，收敛为明确调用同一 owner 的兼容入口。若有新增安装命令，把入口清单更新在本卡内。
- 可写 `stockwiki/remediation.py`、`runs/regenerate_wiki.py`、新增的同职责包内实现、`pyproject.toml` 的对应单个入口、相应原生测试及 `docs/plans/s6-p3-03c-wiki-regeneration/`。先确认 `runs/` 内该脚本以外的路径由谁调用，视作只读。
- 评估、观察、存储、备份、C06、其它仓、主工作区和真实原件均只读。避免模块搜索路径补丁、动态从资料目录执行 Python、重复生产实现和测试注入绕行。Windows Git、Python、CLI 使用已验证无窗宿主 `C:/Temp/s6a/p3-win-private-tree-v2.ps1`，测试中的子进程也要隐藏。使用合成输入和本地缓存，零 API 调用。

## 测试与独审

1. TDD 在原先有业务能力的最小缓存夹具上复现。加入工作区自带同名 `runs/regenerate_wiki.py` 的哨兵，验明调用固定包 owner。用真实入口触发一个重生成 handler，让多个发现合为一次，验证 dry-run 零写。
2. 在临时目录构建并安装 wheel。从检出之外运行真正处理业务的入口，校验关键生成页面或哈希、缓存完整、旧文档兼容和增量复跑幂等。老 checkout 文件命令也跑一次同组数据，比较约定的输出。只能替换外部 IO，不能替换产品再生成 owner。
3. 运行本仓定向重生成、修复、架构与安装测试。由独立 agent 查最终源码树、调用边界、旧入口、真实产物、干净 wheel 和零外部请求。发现问题直接修复，按同版复验并再次独审。
4. 提交实现及独审收据。交付 `docs/plans/s6-p3-03c-wiki-regeneration/handoff.md` 和同名 JSON，包含 `base_sha`、`source_sha`、`source_tree`、`handoff_sha`（只能记录在交付消息或后续记录，文件不能自引用）、`changed_paths`、`commands`、`test_results`、`independent_review`、`cleanup`、`known_followups`。说明测试临时路径已清理以及工作树剩余路径。总控核验并负责最后并线。
