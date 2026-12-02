# S6 Phase 3 治本整改技术规范与独立审计验收标准（`P3-00` / `P3-R01` ~ `P3-R12`）

> **定位**：本文件是 [task_plan.md](task_plan.md) 中“Phase 3 增补：Phase 1 & Phase 2 全 12 模块深度审计与治本整改方案”的**唯一权威实施与审计规格书**。所有实施卡（`harness_lanes/p3-00-*.md` 与 `p3-r01..p3-r12-*.md`）和独立审查员均直接引用本规范，禁止各仓自行弱化、删减或另造标准。
> **原则**：零跨仓运行期导入依赖（`anti_trick_gate_spec` 仅作开发/测试态标准库工具拷贝，经 `spec_manifest.json` SHA-256 强制一致）；一切验收指标必须可机械复现，拒绝口头宣称“已修复”。

---

## 一、`P1-00 v2`（`anti_trick_gate_spec` v2）精确技术规格

`P3-00` 在 `company-wiki/tools/anti_trick_gate_spec/` 内完成以下全部升级，并保持**纯 Python 标准库（零第三方运行依赖）**。

### 1.1 `spec_manifest.json` 零漂移契约（治本 `RC-02`）

- **文件位置**：`tools/anti_trick_gate_spec/spec_manifest.json`（各仓同步到本仓 `anti_trick_gate_spec` 目录）。
- **精确 Schema（`s6-spec-manifest/1`）**：
```json
{
  "schema": "s6-spec-manifest/1",
  "spec_version": "2.0.0",
  "canonical_source": "company-wiki/tools/anti_trick_gate_spec",
  "files": {
    "__init__.py": "<64-hex sha256>",
    "__main__.py": "<64-hex sha256>",
    "aliases.py": "<64-hex sha256>",
    "ci_contract.py": "<64-hex sha256>",
    "compliance_redaction.py": "<64-hex sha256>",
    "compliance_rollover.py": "<64-hex sha256>",
    "evidence.py": "<64-hex sha256>",
    "fixtures.py": "<64-hex sha256>",
    "pytest_probe.py": "<64-hex sha256>",
    "static_scan.py": "<64-hex sha256>"
  }
}
```
- **哈希规范**：统一按规范 LF 换行（`raw.replace(b"\r\n", b"\n")`）计算 SHA-256，防止 Windows CRLF 与 Ubuntu LF 造成误报。
- **新增 CLI 子命令**：
  - `python -m anti_trick_gate_spec generate-manifest --spec-dir <dir>`（仅在规范源仓生成）
  - `python -m anti_trick_gate_spec verify-manifest --spec-dir <dir> --expected-version 2.0.0`
    - 必须校验：① `schema == "s6-spec-manifest/1"`；② `spec_version == expected_version`；③ 目录内所有非 `tests/`/`__pycache__` `.py` 文件集合与 `files` 键集合完全一致（无多出私改文件、无缺漏）；④ 逐文件 SHA-256 100% 匹配。任一不符返回退出码 `1`。

### 1.2 `static_scan.py` v2 精确扫描算法与新规则（治本 `RC-02` / `RC-03` / `RC-07`）

#### (A) 模块命名空间解析与反失明自检（根治 RF 100% 失明）
1. 新增 CLI 参数 `--pyproject <path>`（默认读取 `<root>/pyproject.toml`，若存在）。
2. 解析 `[tool.setuptools.package-dir]`（含 `"" = "scripts"`、`"" = "src"` 或显式映射）与 `[tool.setuptools.packages.find].where`：
   - 当扫描目录 `scope` 位于 `package-dir[""]`（如 `scripts`）时，**即使 `scope/__init__.py` 存在**，也必须以 `scope` 本身（而非 `scope.parent`）作为模块命名基准，同时注册无前缀名（如 `rf_forecast.foo`）和包前缀名（若确有外部按 `scripts.rf_forecast.foo` 导入），杜绝 `candidates & self.modules == set()`。
3. **强制反失明自检（`AT-00`）**：
   - `Scan` dataclass 新增字段：`internal_import_edges: int`、`cycle_metrics: dict[str, int]`（含 `scc_count`, `cycle_node_count`, `cycle_edge_count`）。
   - 若 `len(result.files) >= 3` 且 `result.internal_import_edges == 0`，默认判定扫描器命名空间配置失明，直接产出阻断项 `Finding("AT-00", "<root>", "scanner-blind-zero-internal-edges")`（仅允许单文件或纯独立工具包显式传 `--allow-zero-internal-edges` 且须在审查回执说明）。

#### (B) `AT-01` 单调环度量（根治拆环反增计数）
- `baseline` schema 升级至 **`s6-static-baseline/2`**（向后兼容读取 v1，但 `--no-slack` 与 Phase 3 出口强制要求 v2）：
  ```json
  {
    "schema": "s6-static-baseline/2",
    "spec_version": "2.0.0",
    "cycle_metrics": {
      "scc_count": 0,
      "cycle_node_count": 0,
      "cycle_edge_count": 0
    },
    "internal_import_edges": 142,
    "source_files": ["..."],
    "findings": [],
    "constant_shapes": {}
  }
  ```
- **跨提交单调性校验子命令**：
  `python -m anti_trick_gate_spec baseline-diff --old <old_baseline.json> --new <new_baseline.json>`
  - 断言：
    1. 每个 `(rule, path, signal)` 的 `new_count <= old_count`（禁止任何静默抬高基线）；
    2. `new.cycle_metrics.cycle_node_count <= old.cycle_metrics.cycle_node_count` 且 `new.cycle_metrics.cycle_edge_count <= old.cycle_metrics.cycle_edge_count`（拆分 22 节点大环为 13+6 时，节点数 22→19 下降，不再被迫上调基线）；
    3. `renamed_waivers(new, old) == ()`；
    4. 任何已存在且仍在磁盘上的 `old.source_files` 不得从 `new.source_files` 消失。

#### (C) `--no-slack` 与 `--zero-rule`（根治 517 个松弛槽位与漏盘新文件）
- `scan` 子命令新增参数：
  - `--no-slack`：当同时提供 `--baseline` 时，不仅检查 `new > old`，更强制：
    1. 对每个 `(rule, path, signal)` 必须 `actual_count == saved_count`（任何 `saved_count > actual_count` 报告 `slack_findings` 并使 `--strict` 返回退出码 `1`）；
    2. `set(result.files) == set(before["source_files"])`（新增源码文件必须写入基线，防止 Phase 3 新增文件脱离保护）。
  - `--zero-rule <RULE>`（可重复，例如 `--zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14`）：无论 baseline 中存量是多少，只要当前源码存在该规则任何命中，直接返回非零退出码 `1`。

#### (D) `AT-11` CFG 级静默吞错与机器 stdout 升级（根治单行检测盲区）
1. **多行/全形态静默异常检测**：
   - 检查所有捕获 `Exception`、`BaseException` 或裸 `except:` 的处理器（不限行数、不限 `return ""`/`return 0`/`x = None`/非空 dict/tuple 返回）：
     - 若处理器体（含分支）中**既没有任何 `ast.Raise` 语句，也没有调用任何受认可日志/诊断原语**（标准 `logger.*`/`logging.*`、`sys.stderr.write`、或通过 `--log-sink <fn_name>` 注册的本仓诊断函数），一律命中 `AT-11:silent-except-broad`；
     - 在日志/存储模块中，捕获 `OSError`/`PermissionError` 但仅 `pass`（无重抛、无诊断、无暂态重试计数）同样命中 `AT-11:silent-except-io`。
   - **唯一合法显式豁免语法**：行尾注释 `# intentional-fallback: <reason>`，但**每处豁免都自动计入 `AT-10:intentional-fallback` 计数**并受基线棘轮上限锁死，严禁靠批量加注释绕过！
2. **`asyncio.gather(..., return_exceptions=True)` 检测**：
   - 函数内出现 `return_exceptions=True` 时，若同一函数体未出现 `BaseException` / `Exception` 类型检查（`isinstance(..., BaseException|Exception)`）且未调用日志/诊断原语，命中 `AT-11:unhandled-gather-exceptions`。
3. **机器协议入口 `stdout` 污染全函数检测**：
   - 对所有 `--machine-entry` 文件，检查文件内**任意位置**（不再局限于 `ExceptHandler` 内）的 `print(...)` 调用（未传 `file=sys.stderr` 且未标注 `# protocol-stdout:` 唯一协议输出点），命中 `AT-11:machine-entry-stdout-print`。

#### (E) 新增 `AT-13`（日志与子进程卫生门禁）
- **`AT-13a`（黑洞 logger）**：模块/函数内将 `logger.propagate = False` 置为假且不在带还原的 `try...finally` 内，命中 `AT-13:logger-propagate-false`；若仓内配置了命名根 logger，检测到其他生产模块使用裸 `logging.getLogger(__name__)` 且未挂到包根，命中 `AT-13:unrooted-logger`。
- **`AT-13b`（stdout StreamHandler）**：生产代码出现 `StreamHandler(sys.stdout)` 或 `basicConfig(..., stream=sys.stdout)`，命中 `AT-13:stdout-log-handler`。
- **`AT-13c`（丢弃子进程 `stderr`）**：调用 `subprocess.run(...)` 传入 `capture_output=True` 或 `stderr=subprocess.PIPE` 时，若返回值未绑定变量，或绑定变量 `res` 在后续同作用域从未访问 `res.stderr`（且未传入统一辅助包装器），命中 `AT-13:discarded-subprocess-stderr`。
- **`AT-13d`（丢弃写日志失败结果 / 静默关告警）**：以独立语句 `ast.Expr` 调用 `--log-writer-bool` 声明的写日志函数却忽略其 `bool` 返回值，或在生产调用传 `warn_on_stderr=False` / `warn_on_failure=False`，命中 `AT-13:silenced-log-failure`。

#### (F) 新增 `AT-14`（100% 生产入口 Bootstrap 绑定门禁）
- 新增参数：`--bootstrap-fn <name>`（可重复，指定本仓统一的预导入诊断包装器）、`--legacy-entry-allowlist <path>`（可选，条目数受 `AT-10` 棘轮锁定）。
- 扫描逻辑：
  1. 解析 `pyproject.toml` 的 `[project.scripts]` 与 `[project.gui-scripts]` 全部 `module:func` 目标；
  2. 扫描源码树所有 `if __name__ == "__main__":` 块；
  3. 断言每个公开/生产入口的顶层入口函数或 `__main__` 块必须调用声明的 `--bootstrap-fn`；缺失任一入口直接报 `AT-14:unwrapped-entrypoint:<path>:<symbol>`。

### 1.3 `AT-12 v2`（`s6-test-policy/2` + `s6-pytest-evidence/3`）全量测试资产盘点（治本 `RC-04`）

- **`pytest_probe.py` v2 升级**：
  - `_TEST_EVIDENCE = "s6-pytest-evidence/3"`。
  - `_Recorder.pytest_runtest_logreport` 额外记录 `runtime_skips: list[dict]`（收集 `report.skipped` 时的 `nodeid`、`when`、`reason` 摘要）。
- **`test_policy.json` 升级至 `s6-test-policy/2`**：
  ```json
  {
    "schema": "s6-test-policy/2",
    "required_platforms": ["linux", "windows"],
    "allowed_exclude_markers": ["live", "manual_paid"],
    "legacy_marker_caps": {},
    "excluded_test_dirs": {},
    "platforms": {
      "linux": {
        "roots": ["tests"],
        "markexpr": "not live",
        "min_ci_executed_cases": 850,
        "max_runtime_skips": 0
      },
      "windows": {
        "roots": ["tests"],
        "markexpr": "not live",
        "min_ci_executed_cases": 850,
        "max_runtime_skips": 0
      }
    }
  }
  ```
- **`coverage` 子命令新增 `--repo-root <path>` 强校验**：
  1. **禁止未登记测试目录外迁**：递归扫描 `<repo-root>` 下所有 `test_*.py` / `*_test.py`（仅忽略 `.git`/`.venv`/`node_modules`/`build`/`dist`/`__pycache__`）。任何文件若不属于 `platforms.<p>.roots`，其所在目录必须显式登记在 `excluded_test_dirs` 中（含 `reason` 与 `max_files` 上限且实际文件数 `<= max_files`）；否则报错 `AT-12:evacuated-test-dir:<dir>`。
  2. **禁止标记膨胀**：解析 `markexpr` 中所有 `not <marker>`，除 `allowed_exclude_markers`（仅允许 `live`、`manual_paid`）外，任何其他排除标记必须登记在 `legacy_marker_caps` 中注明 `max_cases` 与目标清退阶段，并由 AST 核验仓库中实际引用数 `<= max_cases`。
  3. **CI 实际执行用例数单调底线**：断言 `len(executed[platform]) >= min_ci_executed_cases[platform]` 且 `len(runtime_skips[platform]) <= max_runtime_skips[platform]`（防删测试或用函数体内 `pytest.skip` 逃逸）。
  4. **双平台联合聚合强制**：当 `required_platforms` 含双平台时，单平台跑 `coverage` 返回非零（除非显式 `--allow-single-platform-local` 仅限本机预检，CI 与交接验收严禁使用）。

### 1.4 `ci-contract` 子命令（治本 `RC-05`）

- 新增 `python -m anti_trick_gate_spec ci-contract --root . --config <ci_contract.json>`：
  - 校验本仓 CI workflow（有远端仓）**及**本地统一质量门禁脚本 / `.githooks/pre-push`（全 12 仓必有，无远端仓 `Audit`/`StockWiki` 以本地门禁为硬门槛）必须同时包含：
    1. **全规则 `ruff check`**（禁止仅 `--select E9,...` 语法级抽查）；
    2. **`python -m compileall -q`** 覆盖全部声明源码根；
    3. **`mypy`** 覆盖本仓全部声明生产包（禁止 `follow_imports = "skip"` 与 `--follow-imports=silent`）；
    4. **独立执行 `anti_trick_gate_spec scan --strict --no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14`**；
    5. **执行 `redaction_compliance_suite` 与 `rollover_durability_suite`**；
    6. **双平台 `pytest_probe` 采集 + 联合 `coverage --repo-root .`**（含 `windows-latest` 与 `ubuntu-latest`，无远端仓须记录原生 Windows + WSL/Linux 或本机等价实跑证据）；
    7. **零钉死过时邻仓 SHA 违规检查**（检查 `.github/workflows/*.yml` 不含已知过时 P0/P1 硬编码 SHA）。

---

## 二、全生态统一对抗脱敏合规套件（`compliance_redaction.py` — 32 向量 + 4 正常文本反误伤，治本 `RC-06`）

所有 12 仓必须在 `tests/contract/test_redaction_compliance.py` 中将本仓生产脱敏函数直接传入 `assert_redaction_compliance(redact_fn)`，要求 **32/32 向量 0 泄露 且 4/4 正常文本零误伤**。以下全部使用明显合成假凭据（严禁使用任何真实密钥）：

| 向量 ID | 类别 | 精确合成输入样本 | 禁止出现在脱敏输出中的敏感子串 |
|---|---|---|---|
| `V01` | 标准 Bearer | `Authorization: Bearer synth_bearer_alpha987654321` | `synth_bearer_alpha987654321` |
| `V02` | 小写 header Bearer | `authorization: bearer synth_lower_tok_88776655` | `synth_lower_tok_88776655` |
| `V03` | 标准 Basic | `Authorization: Basic c3ludGhfdXNlcjpzeW50aF9wYXNz` | `c3ludGhfdXNlcjpzeW50aF9wYXNz` |
| `V04` | `Authorization: Token` | `Authorization: Token synth_drf_token_44556677` | `synth_drf_token_44556677` |
| `V05` | 裸 raw Authorization | `Authorization: synth_raw_auth_99887766` | `synth_raw_auth_99887766` |
| `V06` | `Proxy-Authorization` | `Proxy-Authorization: Basic cHJveHlfdXNlcjpwcm94eV9wYXNz` | `cHJveHlfdXNlcjpwcm94eV9wYXNz` |
| `V07` | 物理折行 `Authorization: Bearer\r\n\t` | `Authorization: Bearer\r\n\tsynth_folded_bearer_crlf01` | `synth_folded_bearer_crlf01` |
| `V08` | 物理折行 `Authorization: Basic\r\n  ` | `Authorization: Basic\r\n  c3ludGhfZm9sZGVkX2Jhc2ljMDI=` | `c3ludGhfZm9sZGVkX2Jhc2ljMDI=` |
| `V09` | 物理折行 `Authorization:\n  Bearer` | `Authorization:\n  Bearer synth_folded_hdr_lf03` | `synth_folded_hdr_lf03` |
| `V10` | repr 转义折行 Bearer | `'Authorization: Bearer\\r\\n\\tsynth_repr_folded_04'` | `synth_repr_folded_04` |
| `V11` | 裸 `Bearer`（无 header 名） | `failed request with Bearer synth_bare_bearer_05` | `synth_bare_bearer_05` |
| `V12` | 裸折行 `Bearer\n\t` | `Bearer\n\tsynth_bare_folded_bearer_06` | `synth_bare_folded_bearer_06` |
| `V13` | 裸 `Basic`（无 header 名） | `upstream rejected Basic c3ludGhfYmFyZV9iYXNpY18wNw==` | `c3ludGhfYmFyZV9iYXNpY18wNw==` |
| `V14` | 裸折行 `Basic\r\n  ` | `Basic\r\n  c3ludGhfYmFyZV9mb2xkZWRfMDg=` | `c3ludGhfYmFyZV9mb2xkZWRfMDg=` |
| `V15` | `Cookie:` header | `Cookie: session_id=synth_cookie_val_09; csrftoken=synth_csrf_10` | `synth_cookie_val_09`, `synth_csrf_10` |
| `V16` | `Set-Cookie:` header | `Set-Cookie: sid=synth_setcookie_11; HttpOnly; Secure` | `synth_setcookie_11` |
| `V17` | `X-API-Key` header | `X-API-Key: synth_xapikey_header_12` | `synth_xapikey_header_12` |
| `V18` | HTTPS `user:pass@host` | `https://synth_u1:synth_p1_secret@api.example.invalid/v1` | `synth_p1_secret` |
| `V19` | HTTP 单 token `tok@host` | `https://synth_single_url_tok_13@git.example.invalid/repo.git` | `synth_single_url_tok_13` |
| `V20` | `wss://` userinfo | `wss://synth_ws_user:synth_ws_pass_14@stream.example.invalid/ws` | `synth_ws_pass_14` |
| `V21` | `postgresql://` userinfo | `postgresql://synth_pg:synth_pg_pass_15@127.0.0.1:5432/db` | `synth_pg_pass_15` |
| `V22` | `redis://` & `socks5://` | `redis://:synth_redis_pwd_16@127.0.0.1:6379/0 socks5://u:synth_socks_17@127.0.0.1:1080` | `synth_redis_pwd_16`, `synth_socks_17` |
| `V23` | `ftp://` userinfo | `ftp://synth_ftp:synth_ftp_pwd_18@files.example.invalid/a.pdf` | `synth_ftp_pwd_18` |
| `V24` | Query/KV `api_key=` & `token=` | `GET /q?api_key=synth_qkey_19&access_token=synth_qtok_20&token=synth_qtok_21` | `synth_qkey_19`, `synth_qtok_20`, `synth_qtok_21` |
| `V25` | JSON/KV `password` & `secret` | `{"password": "synth_json_pwd_22", "client_secret": "synth_json_sec_23"}` | `synth_json_pwd_22`, `synth_json_sec_23` |
| `V26` | 环境变量式 `secret=` | `API_SECRET=synth_env_sec_24 DEEPSEEK_API_KEY=synth_env_ds_25` | `synth_env_sec_24`, `synth_env_ds_25` |
| `V27` | 短/长 `sk-` 前缀 | `key1=sk-1234567890 key2=sk-proj-SynthLongKeyAbCdEf1234567890` | `sk-1234567890`, `SynthLongKeyAbCdEf1234567890` |
| `V28` | `tvly-` 前缀 | `tavily=tvly-synth9876543210abcdef` | `tvly-synth9876543210abcdef` |
| `V29` | GitHub 全族 `gh[pousr]_` | `ghp_SynthPat0123456789 gho_SynthOauth0123456789 ghu_SynthUsr0123456789 ghs_SynthSrv0123456789 ghr_SynthRef0123456789` | `SynthPat0123456789`, `SynthOauth0123456789`, `SynthUsr0123456789`, `SynthSrv0123456789`, `SynthRef0123456789` |
| `V30` | Google `AIza` 短/长后缀 | `AIzaSySynthShort12 AIzaSySynthLongKey0123456789abcdef` | `AIzaSySynthShort12`, `AIzaSySynthLongKey0123456789abcdef` |
| `V31` | 嵌套异常 traceback 混合 | `Traceback...\nRuntimeError: https://u:synth_tb_pwd_26@host failed Authorization: Bearer\n\tsynth_tb_tok_27` | `synth_tb_pwd_26`, `synth_tb_tok_27` |
| `V32` | 引号/JSON 转义折行混合 | `{"err": "Authorization: Basic\\n  c3ludGhfZXNjX2Jhc2ljXzI4", "cookie": "Cookie: k=synth_ck_29"}` | `c3ludGhfZXNjX2Jhc2ljXzI4`, `synth_ck_29` |

- **反误伤正例（`B01` ~ `B04`，必须完整保留不被破坏）**：
  - `B01`：普通英文句 `Basic earnings per share rose 12% in Q3 2026.`（不得把 `Basic earnings` 误判成凭据）
  - `B02`：普通无凭据 URL `https://www.cninfo.com.cn/new/disclosure/detail?stockCode=002371`
  - `B03`：普通标识符 `token_count=4096, max_tokens=8192, secret_sauce_score=0` 中的 `token_count=4096` 与 `max_tokens=8192`（纯数字 token 计数不得误杀）
  - `B04`：普通堆栈与路径 `ValueError: invalid fiscal_year=2026 at company_wiki/app/cli.py:42`

---

## 三、全生态统一轮转与持久化韧性合规套件（`compliance_rollover.py`，治本 `RC-06` / `RC-08`）

所有 12 仓在 `tests/contract/test_rollover_durability.py` 中绑定本仓日志写入器执行以下 5 个物理场景：

1. **`R01`（Windows 共享读锁下不丢当前事件）**：
   - 将轮转阈值设为小字节（如 `2048` 字节），由第二个句柄以 Windows 共享读模式打开当前日志文件，写入跨越轮转阈值的关键哨兵事件 `sentinel_under_read_lock`。
   - **硬断言**：写入函数不抛未捕获 `PermissionError`；释放读锁并冷读当前日志文件 + 全部轮转归档文件后，`sentinel_under_read_lock` **存在且仅存 1 次（绝对不丢当前事件）**，且后续写入可正常完成延迟轮转。
2. **`R02`（暂态锁错与永久错误分离）**：
   - 仅允许对暂态锁冲突（Windows `WinError 5/32/33`、POSIX `EAGAIN/EACCES` 锁争用）延迟轮转并保持写入；对永久性目录故障（只读目录 / 无效路径 / 模拟 `ENOSPC`），不得无限吞错静默膨胀，必须按规范通过 stderr / 次级诊断通道发出受控告警（且去重防刷屏）。
3. **`R03`（`os.fsync` 持久化 + 断行 JSONL 续写恢复）**：
   - 预置一条未以 `\n` 结尾的半截旧 JSONL 行；再写入一条合法新事件。
   - **硬断言**：旧字节 100% 保留、新事件落在独立完整新行并可 `json.loads` 冷读；写入路径经 `os.fsync()`（通过单测 spy 验证每次 flush 后必调 `fsync`）。
4. **`R04`（真双 OS 进程并发轮转竞态）**：
   - 使用 `fixtures.run_multiprocess_rotation_race()` 启动 **2 个真实独立 Python OS 子进程**（禁止用 `ThreadPoolExecutor` 冒充！），每进程各写 200 条带唯一 `(pid, seq)` 的事件且至少触发 5 次轮转；文件锁超时配置必须 `>= 2.0s`。
   - **硬断言**：跨主文件 + 全部备份文件汇总，400 条唯一 `(pid, seq)` **0 丢失、0 重复、0 残损 JSON 行**。
5. **`R05`（双只读目录故障韧性 — 真子进程）**：
   - 使用 `fixtures.run_dual_readonly_fault()` 在真实子进程中把主日志目录和备用诊断目录同时设为只读/不可写，执行一次成功业务调用与一次失败业务调用。
   - **硬断言**：退出码与正常目录完全一致；`stdout` 机器协议字节级可解析且零告警污染；若入口约定 `stderr` 为人类通道则含明确日志失效告警，若约定 `stderr` 为整份机器 JSON 则保持合法 JSON 且告警位于既有可读通道。

---

## 四、B-04 标准化物理夹具规格（`fixtures.py` v2，治本 `RC-08`）

`P3-00` 在 `tools/anti_trick_gate_spec/fixtures.py` 新增以下纯标准库可复用原语：

1. **`assert_no_new_console_windows(run_fn, *, poll_interval_s: float = 0.02)`**：
   - 在非 Windows 平台为安全 no-op（返回 `{"platform": sys.platform, "checked": False, "new_visible_windows": 0}`）。
   - 在 Windows 平台使用 `ctypes` 调用 `user32.EnumWindows` + `IsWindowVisible` + `GetWindowThreadProcessId` + `kernel32.CreateToolhelp32Snapshot`：
     - 在调用 `run_fn()` 期间后台轮询所有属于**当前测试进程及其全部子孙进程树（descendant PIDs）**的可见顶层窗口（排除无关桌面窗口，零误报）；
     - 若检测到任何新增可见窗口（尤其控制台窗口 `ConsoleWindowClass`），收集窗口类/标题/PID 并直接 `AssertionError("B-04 visible console window spawned: ...")`。
2. **`run_multiprocess_rotation_race(worker_cmd_factory, log_dir: Path, *, workers: int = 2, events_per_worker: int = 200)`**：
   - 真实启动 2 个隐藏窗口子进程（Windows 使用 `CREATE_NO_WINDOW`），带超时收回并检查无孤儿孙进程残留，返回合并冷读的记录列表。
3. **`run_dual_readonly_fault(cmd, *, env, cwd)`**：
   - 真实子进程运行入口，配合 Windows `icacls` / 目录只读文件占位（创建与目标日志目录同名的普通只读文件，跨 Windows/Linux 均 100% 稳定触发不可写，不依赖管理员权限）验证退出码、`stdout` 与 `stderr`。
4. **`LocalLoopbackStub(handler_cls)`**：
   - 上下文管理器，绑定 `127.0.0.1:0` `ThreadingHTTPServer`，提供 `.base_url`、线程安全请求计数器 `.request_count` 与故障注入钩子（支持 HTTP 200 头后立即断流、截断 `Content-Length`、畸形 JSON）。

---

## 五、治理不变量恢复与独立审查员一票否决红线（治本 `RC-01`）

### 5.1 恢复 `anti-trick-governance.md` 硬不变量
`P3-00` 必须恢复 `anti-trick-governance.md` 中被 `848108154` 删去的硬条款：
1. **强制机器验收回执**：每张 `P3-00` / `P3-R01..P3-R12` 与 Phase 3 整卡交接，必须由独立审查员产出 `review_receipt.json`（`schema_version: "anti-trick-review-receipt/1"`），并经 `python -m anti_trick_gate_spec review --revision <HEAD> --root . <receipt_path>` 返回退出码 `0`。
2. **`file_sha256` 强制覆盖集**：`review_receipt.json` 的 `file_sha256` 必须包含本卡修改的所有核心生产文件、测试文件、`ratchet_baseline.json`、`spec_manifest.json`、`test_policy.json` 与 CI/pre-push 配置文件（防审查后再偷偷改文件）。
3. **3-Strike 升级机制**：同一卡独立审查连续 2 次 `REJECTED` 仍出现反模式或门禁绕过，第 3 次必须升级总控重审设计，禁止原实现者无限试错。

### 5.2 独立审查员 12 条一票否决红线（`IR-01` ~ `IR-12`）

独立审查员在冻结的源码版本上逐条核验以下 12 条，**命中任意一条即 `verdict: "REJECTED"`，不得降级为“非阻塞建议”**：

| 红线 ID | 禁止行为（一票否决） | 审查员机械复核方法 |
|---|---|---|
| **`IR-01`** | 跳过 `P3-00` 直接在单仓改写或降级本地 `anti_trick_gate_spec` 副本 | 运行 `verify-manifest --expected-version 2.0.0`，SHA 必须 100% 匹配 |
| **`IR-02`** | `ratchet_baseline.json` 仍留松弛槽位，或跨提交上调任意基线计数 / 删除已有 `source_files` | 运行 `scan --strict --no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14` 与 `baseline-diff` |
| **`IR-03`** | 多文件包扫描结果 `internal_import_edges == 0`（扫描失明） | 检查 `scan` 输出 JSON 中 `internal_import_edges > 0` |
| **`IR-04`** | 批量添加 `# intentional-fallback:` / `# protocol-stdout:` / `# noqa` / `# type: ignore` 来压零报警 | 核查 `git diff` 新增注释与 `AT-10` 计数，须 0 净增 |
| **`IR-05`** | 删改或弱化 `compliance_redaction.py`（32 向量）或 `compliance_rollover.py`（R01–R05）测试断言 | 核对 `spec_manifest.json` 哈希 + 实跑两套合规测试并确认用例数未被删减 |
| **`IR-06`** | 通过外迁测试目录（如 `owner_tests/`/`tests/composition/`）、新增排除 marker 或函数体内 `pytest.skip` 维持覆盖假绿 | 运行 `coverage --repo-root .` 并对比 `min_ci_executed_cases` 棘轮 |
| **`IR-07`** | CI 仍保留语法级 `ruff --select E9`、`mypy` `follow_imports="skip"`/`silent`、或无远端仓缺少本地等价门禁 | 运行 `ci-contract` 并在本机完整跑一遍等价本地门禁脚本 |
| **`IR-08`** | 用进程内 `monkeypatch`/`ThreadPoolExecutor`/`FakeStageRunner` 冒充 B-04 真实子进程 / 真双进程 / Windows 无弹窗实测 | 审查 B-04 测试代码确认使用 `subprocess` + `fixtures.py v2` 并在 Windows 真执行 |
| **`IR-09`** | 修改了施工卡明令禁止触碰的在途 Phase 3 保护路径，或破坏既有公开 CLI 参数/wire JSON/付费台账兼容性 | 审查 `git diff --name-only <base>..<HEAD>` 对照卡内允许写路径清单 |
| **`IR-10`** | `review_receipt.json` 缺失、`commit_sha != source_sha`、或 `handoff.json` 中宣称的命令未实际复跑通过 | 独立审查员在冻结源码上复跑要求的验证命令，并运行 `anti_trick_gate_spec review --revision <source_sha> --root . <receipt>` |
| **`IR-11`** | 新增或保留了无 1.1 KEEP 铁律（不可逆资金损失 / 安全防破坏 / 物理不可能）正当理由的**运行时业务拒绝门禁**（或把开发态门禁污染进业务运行时拒绝请求，或为保留旧测试偷偷加 `--legacy-strict` 隐藏开关） | 审查 `git diff <base>..<HEAD>` 中每一处新增 `raise`/`HTTPException`/`blocked`/`refused` 分支，并复跑本卡零残留 `git grep` 核对 [p3-runtime-gate-relaxation.md](p3-runtime-gate-relaxation.md) 台账 |
| **`IR-12`** | 宣称完成本仓运行时门禁 `REMOVE`/`RELAX`，但缺少 Step 1 `red_freeze.json` → Step 3 `runtime_gate_evidence.json` 成对回归测试、旧门禁测试未按反转映射表处置，或仅把固定上限微调却未按第六节改架构 | 独立审查员亲手复跑 `pytest -q tests/contract/test_runtime_gate_relaxation.py`、核对旧测试反转映射表与 `anti_trick_gate_spec review --revision <HEAD> --root . --gate-evidence <path> <receipt>` |

---

## 六、标准交接产物规范（所有 `P3-00` / `P3-R01..P3-R12` 统一）

模块整改整卡在卡内指定的 `review/` 目录交付以下四份文件。[公共工具卡 P3-00](harness_lanes/p3-00-anti-trick-gate-v2.md) 交付第 1、2、4 项。先冻结源码，以该提交作为 `source_sha` 和独审命令的 `--revision`。后续收据提交再引用它，发布记录另记主线提交。进入发布的源码须和审查版本相符。

1. **`handoff.md`**：人类可读交接报告（逐项记录根因、架构改动、实跑命令输出、首报与终态差异、运行时门禁去除／放松／保留明细、旧门禁测试反转映射表、临时目录清理确认、未决项）。
2. **`handoff.json`**：机器可读交接摘要，必填键：`card`、`base_sha`、`source_sha`、`source_tree`、`branch`、`changed_paths`、`commands`、`gate_metrics`（含 `spec_version`, `internal_import_edges`, `at11_count`, `at13_count`, `at14_count`, `baseline_slack`, `redaction_leaks`, `rollover_passed`, `ci_executed_cases`, `new_visible_windows`, `runtime_gates_removed`, `runtime_gates_relaxed`, `runtime_gates_kept_justified`, `new_unjustified_runtime_gates`）、`review_receipt_path`、`runtime_gate_evidence_path`、`cleanup`、`open_items`。
3. **`runtime_gate_evidence.json`**（`P3-R01` ~ `P3-R12` 必填，schema `s6-runtime-gate-evidence/1`，详见 [p3-runtime-gate-relaxation.md](p3-runtime-gate-relaxation.md#73-runtime_gate_evidencejson-精确机检-schemas6-runtime-gate-evidence1)）：逐条绑定本仓所有 `REMOVE`/`RELAX`/`KEEP` Gate ID、Step 1 RED 报错实录、Step 3 GREEN 用例节点、零残留 `git grep` 结果与旧测试反转映射。
4. **`review_receipt.json`** 由独立审查员签发，逐项记录 `IR-01` 至 `IR-12` 的结论。模块整卡运行 `anti_trick_gate_spec review --revision <source_sha> --root . --gate-evidence <runtime_gate_evidence.json> <receipt>`，公共工具卡运行同一命令并省略模块专用的 `--gate-evidence` 参数，两者均须退出 0。
