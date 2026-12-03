# CWP G08 调查

原件去重以实际 SHA 为主。CanonicalSourceWriter 在同一个 SourceRef 下校验一组原始资料身份和期次。直接给同一物理文件反复写不同选择范围会触发真正的 canonical_scope_conflict。原始来源代表字节，电话会视图代表数组中的一个真实记录。现有官方 JSON 投影展示了父原文与独立派生对象的概念；这里无需让 FMP 进入官方 JSON 专用路由和解析。

ET 当前用请求范围、记录实际观测时间和原规范正文 SHA 生成稳定记录键。位置只对特定原始响应有效。CWP 新阶段独立验过相同规范，保留原字节，不能以选中正文哈希替换父原始 SHA。Python 3.10 不接原生尾随 Z 的旧解析已复现，并按 ET 协议先规范为 +00:00。发表时间未知时保持未知。

## ET HTML 的两个正文范围

ET 的 Motley /2 金样返回 630 字节 HTML。原件 SHA-256 为 `bb520a5de64462699ac193224fc741ab4f6eb7c0b487d29dc6628862b4842426`。ET 对正文区域及段间换行计算了 543 字节与 `97b5b19f0b9967c0ab40c9dd2b68854a0e229db30c7505af3948028b03a0f2ca`。CWP 从原件对可定位文本计算了 570 字节与 `3cb8c5bb506bc9d025153d16e33d63b3ca36073395d72e776d9f5b9a4c9b8eb0`。这份原件在旧的 /3 入口因两种计算范围不同而退回。

`transcript-acquisition-audit/2` 中 `provider_canonical_content_*` 保存供应方报告，`provider_content_verification` 表示核验依据。FMP 对实际 JSON 原记录的字段散列和字节数完成验证后可记 `verified_json_field`。HTML 和文本的供应方摘要与原件重放结果完全一致时可记 `verified_source_material`，其余保留 `provider_reported`。`derived_text_sha256` 和 `derived_text_bytes` 始终来自 CWP 实际计算的可定位正文。旧收据保留原状。本次真实输入和跨进程回归在 `tests/fixtures/transcript_import/et_motley_import_request_v2.json` 及 `tests/contract/test_transcript_import_cli_e2e.py`。
